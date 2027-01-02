import os
import unittest
from pathlib import Path

from flask import render_template

from anibase.web import create_app


@unittest.skipUnless(os.environ.get("ANIBASE_BROWSER_TESTS") == "1", "Opt-in browser test")
class SubscriptionRecoveryBrowserTests(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import expect, sync_playwright

        self.expect = expect
        playwright = self.enterContext(sync_playwright())
        launch = {}
        if executable := os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH"):
            launch["executable_path"] = executable
        elif channel := os.environ.get("PLAYWRIGHT_CHANNEL"):
            launch["channel"] = channel
        browser = playwright.chromium.launch(**launch)
        self.addCleanup(browser.close)
        self.page = browser.new_page()
        self.page.clock.install()

    def load_surface(self, *, settings=False):
        template, script = ("_settings_subscriptions.html", "settings-subscriptions.js") if settings else (
            "_anime_subscription.html", "subscriptions.js")
        with create_app().test_request_context():
            html = render_template(template, subscription_title="Fixture Show", subscription_detail="fixture",
                                   action_token="host-token")
        self.page.set_content(html)
        self.page.evaluate("""() => {
            window.operations = [];
            window.phase = 'active';
            window.stalled = null;
            window.statusFails = false;
            // Use the browser test clock for the request deadline.
            AbortSignal.timeout = milliseconds => {
                const controller = new AbortController();
                setTimeout(() => controller.abort(new DOMException('Timed out', 'TimeoutError')), milliseconds);
                return controller.signal;
            };
            window.fetch = async (url, request) => {
                const action = url.split('/').pop();
                operations.push(action);
                if (action === 'status' && statusFails) throw new Error('Connection reset');
                if (action === stalled) {
                    await new Promise((_, reject) => {
                        request.signal?.addEventListener('abort', () => reject(request.signal.reason), {once: true});
                    });
                }
                const row = {title: 'Fixture Show', season: 2, state: phase, subscription: 'signed-row'};
                const data = action === 'list' ? {
                    setup_state: 'configured', subscriptions: phase === 'inactive' ? [] : [row],
                } : action === 'lookup' ? {saved: true} : row;
                return {ok: true, json: async () => ({ok: true, ...data})};
            };
        }""")
        self.script = Path(__file__).resolve().parents[1] / "static/js" / script

    def start_detail(self, phase):
        self.load_surface()
        self.page.evaluate("value => { window.phase = value; }", phase)
        self.page.add_script_tag(path=str(self.script))
        self.page.locator("[data-subscription-open]").click()
        return self.page.locator("dialog")

    def test_status_and_stale_retries_never_reverse_the_clicked_action(self):
        scenarios = [
            ("active", "Check Status", "needs_attention", "Retry Subscribe"),
            ("active", "Check Status", "removing", "Retry Unsubscribe"),
            ("active", "Check Status", "idle", "Subscribe"),
            ("removing", "Retry Unsubscribe", "inactive", "Resubscribe"),
            ("removing", "Retry Unsubscribe", "adding", "Retry Subscribe"),
            ("adding", "Retry Subscribe", "removing", "Retry Unsubscribe"),
        ]
        for before, action, after, next_action in scenarios:
            with self.subTest(before=before, after=after):
                dialog = self.start_detail(before)
                button = dialog.get_by_role("button", name=action, exact=True)
                self.expect(button).to_be_enabled()
                self.page.evaluate("value => { window.phase = value; window.operations = []; }", after)
                button.click()
                self.expect(dialog.get_by_role("button", name=next_action, exact=True)).to_be_enabled()
                self.assertEqual(self.page.evaluate("operations"), ["status"])

    def test_detail_subscribe_timeout_requires_a_read_before_retry(self):
        dialog = self.start_detail("needs_attention")
        retry = dialog.get_by_role("button", name="Retry Subscribe")
        self.expect(retry).to_be_enabled()
        self.page.evaluate("window.stalled = 'subscribe'; window.operations = []")
        retry.click()
        self.expect(dialog).to_have_attribute("aria-busy", "true")
        self.page.clock.fast_forward(28000)
        self.expect(dialog.get_by_role("alert")).to_contain_text("Could not confirm the change")
        check = dialog.get_by_role("button", name="Check Status", exact=True)
        self.expect(check).to_be_enabled()
        self.page.clock.fast_forward(20000)
        self.assertEqual(self.page.evaluate("operations"), ["status", "subscribe"])
        self.page.evaluate("window.stalled = null; window.phase = 'active'")
        check.click()
        self.expect(check).to_be_enabled()
        self.assertEqual(self.page.evaluate("operations"), ["status", "subscribe", "status"])

    def test_check_status_after_initial_read_failure_does_not_start_subscribing(self):
        self.load_surface()
        self.page.evaluate("window.statusFails = true; window.phase = 'idle'")
        self.page.add_script_tag(path=str(self.script))
        self.page.locator("[data-subscription-open]").click()
        dialog = self.page.locator("dialog")
        check = dialog.get_by_role("button", name="Check Status", exact=True)
        self.expect(check).to_be_enabled()
        self.page.evaluate("window.statusFails = false; window.operations = []")
        check.click()
        self.expect(dialog.get_by_role("button", name="Subscribe", exact=True)).to_be_enabled()
        self.assertEqual(self.page.evaluate("operations"), ["status"])

    def test_detail_unsubscribe_timeout_reopens_with_status_only(self):
        dialog = self.start_detail("removing")
        retry = dialog.get_by_role("button", name="Retry Unsubscribe")
        self.expect(retry).to_be_enabled()
        self.page.evaluate("window.stalled = 'unsubscribe'; window.operations = []")
        retry.click()
        self.expect(dialog).to_have_attribute("aria-busy", "true")
        dialog.get_by_role("button", name="Close").click()
        self.page.locator("[data-subscription-open]").click()
        self.page.evaluate("window.stalled = null; window.phase = 'inactive'")
        self.page.clock.fast_forward(28000)
        self.expect(dialog.get_by_role("button", name="Resubscribe")).to_be_enabled()
        self.assertEqual(self.page.evaluate("operations"), ["status", "unsubscribe", "status"])

    def test_settings_timeout_blocks_another_unsubscribe_until_status_is_read(self):
        self.load_surface(settings=True)
        self.page.add_script_tag(path=str(self.script))
        row = self.page.locator("[data-subscriptions-list] li")
        stop = row.get_by_role("button", name="Unsubscribe from Fixture Show, Season 2")
        self.expect(stop).to_be_enabled()
        self.page.evaluate("window.stalled = 'unsubscribe'; window.operations = []")
        stop.click()
        dialog = self.page.locator("dialog")
        dialog.get_by_role("button", name="Unsubscribe", exact=True).click()
        self.expect(dialog.get_by_role("button", name="Unsubscribing…")).to_be_disabled()
        self.page.clock.fast_forward(28000)
        self.expect(dialog).to_be_hidden()
        self.expect(self.page.get_by_role("alert")).to_contain_text("Could not confirm the unsubscribe")
        self.expect(stop).to_be_disabled()
        self.page.evaluate("window.stalled = null; window.phase = 'inactive'")
        self.page.get_by_role("button", name="Refresh List").click()
        self.expect(row).to_have_count(0)
        self.assertEqual(self.page.evaluate("operations"), ["unsubscribe", "status", "list"])

    def test_settings_setup_timeout_requires_check_again(self):
        self.page.set_content("""
            <form id="completeDownloadsForm" data-enable-url="/enable" data-status-url="/status">
                <p id="completeDownloadsStatus"><svg id="completeDownloadsWarning" hidden></svg>
                    <span id="completeDownloadsMessage"></span></p>
                <select name="library_path"><option>Choose a folder</option><option>Library</option></select>
                <button type="submit" id="completeDownloadsEnable" disabled>Enable Automatic Downloads</button>
                <button type="button" id="completeDownloadsPause" hidden>Pause</button>
                <button type="button" id="completeDownloadsRefresh" hidden>Check Again</button>
            </form>
        """)
        self.page.add_init_script("""(() => {
            window.operations = [];
            AbortSignal.timeout = ms => {
                const controller = new AbortController();
                setTimeout(() => controller.abort(new DOMException('Timed out', 'TimeoutError')), ms);
                return controller.signal;
            };
            window.AniBaseRssSources = {init() {}, update() {}, payload() { return {}; }};
            window.fetch = async (url, request) => {
                if (url === '/status' || url === '/enable') operations.push(url);
                return {ok: true, json: async () => {
                    if (url === '/enable') {
                        await new Promise((_, reject) => request.signal?.addEventListener(
                            'abort', () => reject(request.signal.reason), {once: true}));
                    }
                    return {ok: true, setup: {state: 'idle', enabled: false}};
                }};
            };
        })()""")
        html = self.page.locator("form").evaluate("form => form.outerHTML")
        script = (Path(__file__).resolve().parents[1] / "static/js/settings.js").read_text()
        self.page.route("http://fixture.test/", lambda route: route.fulfill(
            content_type="text/html", body=f"<html><body>{html}<script>{script}</script></body></html>",
        ))
        self.page.goto("http://fixture.test/")
        enable = self.page.get_by_role("button", name="Enable Automatic Downloads")
        self.expect(enable).to_be_enabled()
        enable.click()
        self.page.clock.fast_forward(28000)
        self.expect(self.page.get_by_role("alert")).to_contain_text("Could not confirm the change")
        self.expect(enable).to_be_disabled()
        self.page.get_by_role("button", name="Check Again").click()
        self.expect(enable).to_be_enabled()
        self.assertEqual(self.page.evaluate("operations"), ["/status", "/enable", "/status"])
