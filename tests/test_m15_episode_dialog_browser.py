import json
import os
import unittest
from pathlib import Path

from flask import render_template

from anibase.web import create_app


ROOT = Path(__file__).resolve().parents[1]
THEMES = ("dark-blue", "dark-green", "dark-orange", "dark-rose")
PREVIEWS = json.loads((ROOT / "tests/fixtures/m15_episode_previews.json").read_text(encoding="utf-8"))
RSS = PREVIEWS["rss_window_ui_simulation"]
EPISODE_11, EPISODE_12 = [row["episode_id"] for row in RSS["episodes"]]


@unittest.skipUnless(os.environ.get("ANIBASE_BROWSER_TESTS") == "1", "Opt-in browser test")
class EpisodeDialogBrowserTests(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import expect, sync_playwright

        self.expect = expect
        playwright_context = sync_playwright()
        playwright = playwright_context.__enter__()
        self.addCleanup(playwright_context.__exit__, None, None, None)
        executable = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH")
        self.browser = playwright.chromium.launch(**({"executable_path": executable} if executable else {}))
        self.addCleanup(self.browser.close)
        with create_app().test_request_context():
            self.html = render_template("_anime_subscription.html", subscription_title="Example Show",
                                        subscription_detail="fixture-detail", action_token="fixture-token")

    def open_dialog(self, *, theme="dark-blue", width=390, mode="direct", source="archives", recovered=False):
        page = self.browser.new_page(viewport={"width": width, "height": 844}, reduced_motion="reduce")
        self.addCleanup(page.close)
        page.set_content(f'<html data-theme="{theme}"><body>{self.html}</body></html>')
        for stylesheet in ("core.css", "subscriptions.css"):
            page.add_style_tag(path=str(ROOT / "static/css" / stylesheet))
        page.evaluate("""({fixtures, mode, source, recovered}) => {
            const preview = structuredClone(fixtures.rss_window_ui_simulation);
            if (source === 'archives') {
                preview.source_scope = 'archives';
                preview.episodes[1].selectable = true;
                delete preview.episodes[1].reason;
            }
            if (source === 'unknown') Object.assign(preview, fixtures.unavailable);
            else preview.episodes.unshift(...Array.from({length: 10}, (_, index) => ({
                episode_id: 'owned-' + (index + 1), number: index + 1, state: 'owned', selectable: false,
            })));
            window.requests = [];
            window.loseResponse = false;
            window.advance = false;
            window.previewOverride = null;
            window.statusOverride = null;
            let accepted = recovered ? [preview.episodes.find(row => row.number === 11).episode_id] : null;
            let state = mode === 'active' ? 'active' : 'idle';
            window.fetch = async (url, init) => {
                const action = url.split('/subscriptions/').pop();
                const body = JSON.parse(init.body);
                const key = init.headers['Idempotency-Key'];
                requests.push({action, body, key});
                let data;
                if (action === 'status') data = {state, season: 1};
                else if (action === 'lookup') data = mode === 'direct'
                    ? {resolved: [42001, 1], candidates: [{tvdb_id: 42001, choice: 'signed-choice'}]}
                    : {saved: {preview: 'signed-saved-preview', state}};
                else if (action === 'episodes') data = previewOverride || preview;
                else if (action === 'subscribe') {
                    state = 'active';
                    data = {state, season: 1};
                }
                else if (action === 'episode-downloads') {
                    accepted = body.episode_ids;
                    if (loseResponse) throw new Error('lost after acceptance');
                    data = {batch_id: 'batch', episodes: preview.episodes
                        .filter(row => accepted.includes(row.episode_id))
                        .map(row => ({...row, selectable: false, state: 'requested'}))};
                } else if (action === 'episode-downloads/status') {
                    data = {batch_id: accepted && !body.context ? 'batch' : null, subscription: {state: 'active'}, episodes: preview.episodes
                        .filter(row => accepted?.includes(row.episode_id)).map(row => advance
                            ? row.number === 11 ? {...row, state: 'ready', play_url: '/player/fixture/11?file_id=verified'}
                                : {...row, state: 'failed', reason: 'no_matching_release', retryable: true}
                            : {...row, state: 'downloading', progress_percent: 42})};
                    if (statusOverride) data = statusOverride;
                } else if (action === 'episode-downloads/retry') {
                    data = {batch_id: 'batch', episodes: [{episode_id: body.episode_ids[0], number: 12, state: 'searching'}]};
                } else throw new Error('Unexpected fixture request: ' + action);
                return {ok: true, status: action === 'episode-downloads' ? 202 : 200,
                    json: async () => ({ok: true, ...data})};
            };
        }""", {"fixtures": PREVIEWS, "mode": mode, "source": source, "recovered": recovered})
        page.add_script_tag(path=str(ROOT / "static/js/subscriptions.js"))
        page.locator("[data-subscription-open]").click()
        if mode == "active":
            page.get_by_role("button", name="Download Missing Episodes").click()
        self.expect(page.get_by_role("heading", name="Missing Episodes")).to_be_visible()
        return page

    def test_selecting_only_episode_12_sends_one_id_in_all_four_themes(self):
        for theme, width in ((theme, width) for theme in THEMES for width in (320, 1440)):
            with self.subTest(theme=theme, width=width):
                page = self.open_dialog(theme=theme, width=width)
                all_box = page.get_by_role("checkbox", name="Select All")
                episode_12 = page.get_by_role("checkbox", name="Episode 12")
                self.expect(page.get_by_role("checkbox", name="Episode 1", exact=True)).to_have_count(0)
                self.expect(page.get_by_role("checkbox", name="Episode 11")).not_to_be_checked()
                self.expect(episode_12).not_to_be_checked()
                all_box.focus()
                page.keyboard.press("Tab")
                self.expect(page.get_by_role("checkbox", name="Episode 11")).to_be_focused()
                page.keyboard.press("Tab")
                self.expect(episode_12).to_be_focused()
                page.keyboard.press("Space")
                self.expect(episode_12).to_be_checked()
                self.assertTrue(all_box.evaluate("el => el.indeterminate"))
                self.assertEqual(page.locator("html").get_attribute("data-theme"), theme)
                self.assertTrue(page.locator("dialog").evaluate("el => el.scrollWidth <= el.clientWidth"))
                page.get_by_role("button", name="Subscribe & Download (1)").click()
                self.expect(page.get_by_text("Request Saved", exact=True)).to_be_visible()
                request = page.evaluate("requests.find(r => r.action === 'episode-downloads')")
                self.assertEqual(request["body"]["episode_ids"], [EPISODE_12])
                self.assertTrue(request["key"])
                page.keyboard.press("Escape")
                self.expect(page.locator("[data-subscription-open]")).to_be_focused()

    def test_active_rss_window_limits_select_all_and_uses_saved_preview(self):
        page = self.open_dialog(mode="active", source="rss_window")
        self.expect(page.get_by_text("Outside the current feed")).to_be_visible()
        self.expect(page.get_by_role("checkbox", name="Episode 12")).to_have_count(0)
        page.get_by_role("checkbox", name="Select All").check()
        self.expect(page.get_by_role("checkbox", name="Episode 11")).to_be_checked()
        page.get_by_role("button", name="Download Selected (1)").click()
        self.expect(page.get_by_text("Request Saved", exact=True)).to_be_visible()
        self.assertEqual(page.evaluate("requests.find(r => r.action === 'episodes').body"),
                         {"detail": "fixture-detail", "preview": "signed-saved-preview"})
        self.assertEqual(page.evaluate("requests.find(r => r.action === 'episode-downloads').body.episode_ids"),
                         [EPISODE_11])
        self.assertFalse(page.evaluate("requests.some(r => r.action === 'subscribe')"))

    def test_saved_choice_and_unavailable_preview_keep_ordinary_subscribe(self):
        page = self.open_dialog(mode="saved", source="unknown")
        self.expect(page.get_by_text("Could not verify missing episodes.")).to_be_visible()
        self.expect(page.get_by_role("checkbox", name="Select All")).to_be_hidden()
        page.get_by_role("dialog").get_by_role("button", name="Subscribe", exact=True).click()
        self.expect(page.locator("[data-subscription-label]")).to_have_text("Subscribed")
        self.assertEqual(page.evaluate("requests.find(r => r.action === 'subscribe').body"),
                         {"detail": "fixture-detail"})

    def test_active_dialog_recovers_prior_progress_and_can_select_only_episode_12(self):
        page = self.open_dialog(mode="active", recovered=True)
        self.expect(page.get_by_role("progressbar", name="Episode 11 download progress")).to_have_attribute("value", "42")
        self.expect(page.get_by_role("checkbox", name="Episode 11")).to_have_count(0)
        page.get_by_role("checkbox", name="Episode 12").check()
        page.get_by_role("button", name="Download Selected (1)").click()
        self.expect(page.get_by_text("Request Saved", exact=True)).to_be_visible()
        self.assertEqual(page.evaluate("requests.find(r => r.action === 'episode-downloads').body.episode_ids"),
                         [EPISODE_12])

    def test_play_is_removed_when_file_disappears_or_storage_goes_offline_in_all_themes(self):
        for theme in THEMES:
            for new_state in ("ready", "missing", "storage_unavailable"):
                with self.subTest(theme=theme, state=new_state):
                    page = self.open_dialog(theme=theme, mode="active", recovered=True)
                    page.evaluate("window.advance = true")
                    page.get_by_role("button", name="Check Status", exact=True).click()
                    play = page.get_by_role("link", name="Play Episode 11")
                    self.expect(play).to_be_visible()
                    page.evaluate("""row => {
                        window.statusOverride = {episodes: [row]};
                    }""", {"episode_id": EPISODE_11, "number": 11, "state": new_state, "retryable": False})
                    page.get_by_role("button", name="Check Status", exact=True).click()
                    self.expect(play).to_have_count(0)
                    if new_state == "ready":
                        self.expect(page.get_by_text("File Could Not Be Verified", exact=True)).to_be_visible()
                    elif new_state == "missing":
                        self.expect(page.get_by_role("button", name="Check Again")).to_be_visible()
                        page.evaluate("""id => {
                            window.statusOverride = {episodes: [{
                                episode_id: id, number: 11, state: 'ready',
                                play_url: '/player/fixture/11?file_id=stale',
                            }]};
                        }""", EPISODE_11)
                        page.get_by_role("button", name="Check Again").click()
                        self.expect(page.get_by_role("checkbox", name="Episode 11")).to_be_enabled()
                        self.expect(play).to_have_count(0)
                    else:
                        self.expect(page.get_by_text("Reconnect the library folder, then select Check Again.")).to_be_visible()
                        self.expect(page.get_by_role("button", name="Check Again")).to_be_visible()
                        self.expect(page.get_by_role("checkbox", name="Episode 11")).to_have_count(0)

    def test_unconfigured_archive_and_unchecked_rss_have_distinct_labels(self):
        for theme in THEMES:
            with self.subTest(theme=theme):
                page = self.open_dialog(theme=theme, mode="active", source="rss_window")
                self.expect(page.get_by_text("Outside the current feed", exact=True)).to_be_visible()
                preview = json.loads(json.dumps(RSS))
                preview["source_status"] = "partial"
                preview["source_cursor"] = "signed-cursor"
                preview["episodes"][1]["reason"] = "source_not_checked"
                page.evaluate("data => { window.previewOverride = data; }", preview)
                page.get_by_role("button", name="Check Status", exact=True).click()
                self.expect(page.get_by_text("Source Not Checked", exact=True)).to_be_visible()
                self.expect(page.get_by_text("Outside the current feed", exact=True)).to_have_count(0)
                self.expect(page.get_by_role("checkbox", name="Select All")).to_be_hidden()
                self.expect(page.get_by_role("checkbox", name="Episode 11")).to_be_visible()
                unavailable = json.loads(json.dumps(preview))
                unavailable["batch_id"] = "batch"
                unavailable["source_status"] = "unavailable"
                unavailable["episodes"][0].update(selectable=False, reason="search_unavailable")
                page.evaluate("data => { window.previewOverride = data; }", unavailable)
                page.get_by_role("button", name="Check More Episodes", exact=True).click()
                self.expect(page.get_by_text("Search Unavailable", exact=True)).to_be_visible()
                self.expect(page.get_by_text("Source Not Checked", exact=True)).to_be_visible()
                self.expect(page.get_by_text("Outside the current feed", exact=True)).to_have_count(0)
                self.assertEqual(page.evaluate("requests.filter(row => row.action === 'episodes').length"), 3)
                page.evaluate("data => { window.previewOverride = data; }", PREVIEWS["phase_b"])
                page.get_by_role("button", name="Check Again", exact=True).click()
                self.expect(page.get_by_text("Archive search is not configured.", exact=True)).to_be_visible()
                self.expect(page.get_by_role("link", name="Open Automatic Downloads Settings")).to_have_attribute(
                    "href", "/settings#settings-automatic-downloads")
                self.expect(page.get_by_role("link", name="Play Episode 11")).to_have_count(0)
                self.expect(page.get_by_role("checkbox", name="Episode 12")).to_have_count(0)
                self.assertEqual(page.evaluate("requests.filter(row => row.action === 'episodes').at(-1).body.source_cursor"),
                                 "signed-cursor")

    def test_timeout_progress_and_partial_retry_preserve_play(self):
        for theme in THEMES:
            with self.subTest(theme=theme):
                page = self.open_dialog(mode="active", theme=theme, width=390)
                page.get_by_role("checkbox", name="Select All").check()
                page.evaluate("window.loseResponse = true")
                page.get_by_role("button", name="Download Selected (2)").click()
                self.expect(page.get_by_role("alert")).to_contain_text("Could not confirm")
                self.expect(page.get_by_role("button", name="Download Selected (2)")).to_be_hidden()
                page.get_by_role("button", name="Check Status", exact=True).click()
                self.expect(page.get_by_role("progressbar", name="Episode 11 download progress")).to_have_attribute("value", "42")
                request = page.evaluate("requests.find(r => r.action === 'episode-downloads')")
                status = page.evaluate("requests.find(r => r.action === 'episode-downloads/status' && r.body.idempotency_key)")
                self.assertEqual(status["body"]["idempotency_key"], request["key"])
                page.evaluate("window.advance = true")
                page.get_by_role("button", name="Check Status", exact=True).click()
                play = page.get_by_role("link", name="Play Episode 11")
                self.expect(play).to_have_attribute("href", "/player/fixture/11?file_id=verified")
                retry = page.get_by_role("button", name="Retry Episode 12")
                retry.focus()
                page.keyboard.press("Enter")
                self.expect(page.get_by_text("Searching", exact=True)).to_be_visible()
                self.expect(play).to_be_visible()
                self.assertEqual(page.evaluate("requests.find(r => r.action === 'episode-downloads/retry').body.episode_ids"),
                                 [EPISODE_12])
                self.assertEqual(page.evaluate("requests.filter(r => r.action === 'episode-downloads').length"), 1)

    def test_retry_uses_the_preview_that_found_the_episode_on_a_later_rss_page(self):
        page = self.open_dialog(mode="active", source="rss_window")
        first = json.loads(json.dumps(RSS))
        first.update(context="first-page-context", source_status="partial", source_cursor="signed-cursor")
        first["episodes"][1]["reason"] = "source_not_checked"
        page.evaluate("data => { window.previewOverride = data; }", first)
        page.get_by_role("button", name="Check Status", exact=True).click()
        self.expect(page.get_by_text("Source Not Checked", exact=True)).to_be_visible()

        later = {**first, "context": "later-page-context", "source_status": "checked"}
        del later["source_cursor"]
        later["episodes"] = [first["episodes"][0], {
            "episode_id": EPISODE_12, "number": 12, "state": "missing", "selectable": True,
        }]
        page.evaluate("data => { window.previewOverride = data; }", later)
        page.get_by_role("button", name="Check More Episodes").click()
        page.get_by_role("checkbox", name="Episode 12").check()
        page.get_by_role("button", name="Download Selected (1)").click()
        page.evaluate("window.advance = true; window.previewOverride = null;")
        page.get_by_role("button", name="Check Status", exact=True).click()
        page.get_by_role("button", name="Retry Episode 12").click()
        self.expect(page.get_by_text("Searching", exact=True)).to_be_visible()
        self.assertEqual(page.evaluate("requests.find(r => r.action === 'episode-downloads/retry').body"),
                         {"context": "later-page-context", "episode_ids": [EPISODE_12]})
        self.assertEqual(page.evaluate("requests.filter(r => r.action === 'episodes').length"), 3)
