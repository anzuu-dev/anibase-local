import os
import unittest
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import requests
from flask import url_for
from werkzeug.serving import make_server

from anibase import constants, db, scanner, watch
from anibase.desktop import subscriptions
from anibase.settings import get_action_token
from anibase.web import create_app
from tests.test_data_sync_b3 import _IsolatedScannerBase


@unittest.skipUnless(os.environ.get("ANIBASE_BROWSER_TESTS") == "1", "Opt-in browser test")
class HomeResumeBrowserTests(_IsolatedScannerBase):
    anime = "Featured Show [42001]"
    episode = "Season 01/01.mkv"
    other_anime = "Other Show"

    def setUp(self):
        super().setUp()
        from playwright.sync_api import expect, sync_playwright

        self.expect = expect
        self.addCleanup(scanner.clear_media_path_cache)
        self.enterContext(patch("anibase.web.helpers.is_setup_complete", return_value=True))
        self.enterContext(patch("anibase.web.routes_pages._schedule_metadata_refresh"))
        self.enterContext(patch.object(
            requests.sessions.Session, "request", side_effect=requests.ConnectionError("Offline browser test"),
        ))
        self.enterContext(patch.object(subscriptions, "get_user_data_dir", return_value=self.root))

        self.app = create_app()
        self.client = self.app.test_client()
        self.headers = {"X-Action-Token": get_action_token()}
        server = make_server("127.0.0.1", 0, self.app, threaded=True)
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/"

        pw = self.enterContext(sync_playwright())
        launch = {}
        if executable := os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH"):
            launch["executable_path"] = executable
        elif channel := os.environ.get("PLAYWRIGHT_CHANNEL"):
            launch["channel"] = channel
        browser = pw.chromium.launch(**launch)
        self.addCleanup(browser.close)
        self.page = browser.new_page(reduced_motion="reduce")
        self.page.route("**/*", self.route_asset)
        self.cards = self.page.locator("#continueGrid .home-resume-card")
        self.hero = self.page.locator(".home-spotlight-slide.active .home-primary-action:visible")

    def route_asset(self, route):
        if route.request.resource_type == "image" or not route.request.url.startswith(self.url):
            route.abort()
        else:
            route.continue_()

    def seed(self, *, indexed=False, shadow=False, other=False, older_episode=False):
        root = self.library_b if indexed else self.library_a
        self.make_anime(root, f"{self.anime}/Season 01", "01.mkv")
        if older_episode:
            self.make_anime(root, f"{self.anime}/Season 01", "02.mkv")
        if shadow:
            self.make_anime(self.library_a, f"{self.anime}/Season 01", "01.mkv")
            Path(self.library_a, self.anime, self.episode).write_bytes(b"Different video in another root")
        if indexed:
            profile = Path(self.root, "complete")
            profile.mkdir()
            subscriptions._save(profile, [{
                "keys": ["anilist:41"], "path": str(Path(root, self.anime)), "title": self.anime,
                "phase": "active", "tvdb_id": 42001, "series_id": 8, "season": 1,
            }])
            constants.ANIME_PATHS = [self.library_a, self.library_b]
        if other:
            self.make_anime(self.library_a, self.other_anime, "01.mkv")
            watch.update_watch_history(self.other_anime, "01.mkv", 1, last_seconds=15, duration=80)
        watch.update_watch_history(self.anime, self.episode, 1, last_seconds=25, duration=80)
        banner = Path(constants.BANNER_CACHE, f"{self.anime}.jpg")
        banner.parent.mkdir(parents=True, exist_ok=True)
        banner.touch()

        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        if not indexed:
            return None
        if older_episode:
            self.save_indexed_progress(root, "Season 01/02.mkv")
        return self.save_indexed_progress(root, self.episode)

    def save_indexed_progress(self, root, episode):
        with db.db_connection() as conn:
            file_id = conn.execute(
                "SELECT id FROM library_files WHERE root = ? AND relative_path = ? AND available = 1",
                (root, f"{self.anime}/{episode}"),
            ).fetchone()[0]
        response = self.client.post(
            f"/library/file/{file_id}/progress", headers=self.headers,
            json={"seconds": 40, "duration": 80},
        )
        self.assertEqual(response.status_code, 200, response.data)
        return file_id

    def remove(self, history_key, payload, *, success=True):
        button = self.cards.locator(f'.home-resume-remove[data-history-key="{history_key}"]')
        self.page.evaluate("window.homeRemoveTestMarker = true")
        with self.page.expect_response("**/api/watch-history/remove") as sent:
            button.click()
        self.assertEqual(sent.value.request.post_data_json, payload)
        self.assertEqual(sent.value.ok, success)
        if success:
            self.assertEqual(sent.value.json(), {"ok": True, "removed": True})
            self.expect(button).to_have_count(0)
        else:
            self.expect(button).to_be_enabled()
        self.assertTrue(self.page.evaluate("window.homeRemoveTestMarker"))

    def expect_hero(self, label, href):
        self.expect(self.hero).to_have_text(label, timeout=2500)
        self.expect(self.hero).to_have_attribute("href", href, timeout=2500)

    def expect_hero_before_and_after_reload(self, label, href):
        self.expect_hero(label, href)
        self.page.reload()
        self.expect_hero(label, href)

    def detail_url(self):
        with self.app.test_request_context():
            return url_for("anime_detail", anime_name=self.anime)

    def test_only_indexed_card_goes_to_details_after_remove(self):
        file_id = self.seed(indexed=True)
        self.page.goto(self.url)
        self.expect(self.cards).to_have_count(1)
        self.assertEqual(parse_qs(urlsplit(self.hero.get_attribute("href")).query), {"file_id": [file_id]})
        self.remove(file_id, {"file_id": file_id})
        self.expect_hero_before_and_after_reload("View Details", self.detail_url())

    def test_legacy_only_card_goes_to_details_after_remove(self):
        self.seed()
        for theme in ("dark-blue", "dark-green", "dark-orange", "dark-rose"):
            with self.subTest(theme=theme), patch("anibase.web.helpers.get_current_theme", return_value=theme):
                watch.update_watch_history(self.anime, self.episode, 1, last_seconds=25, duration=80)
                self.page.goto(self.url)
                self.expect(self.page.locator("html")).to_have_attribute("data-theme", theme)
                self.expect(self.hero).to_have_text("Resume")
                self.expect(self.hero.locator(".home-play-icon")).to_have_count(2)
                self.assertEqual(urlsplit(self.hero.get_attribute("href")).query, "")
                display = self.hero.evaluate("link => getComputedStyle(link).display")
                self.remove(self.anime, {"history_key": self.anime})
                self.expect(self.hero.locator(".home-play-icon")).to_have_count(0)
                self.expect(self.hero).to_have_css("display", display)
                self.expect_hero_before_and_after_reload("View Details", self.detail_url())

    def test_same_title_in_other_root_becomes_the_resume_target(self):
        file_id = self.seed(indexed=True, shadow=True)
        self.page.goto(self.url)
        self.expect(self.cards).to_have_count(2)
        legacy_href = self.cards.filter(has=self.page.locator(
            ".home-resume-remove:not([data-file-id])",
        )).locator(".home-resume-link").get_attribute("href")
        self.assertEqual(urlsplit(legacy_href).query, "")
        self.remove(file_id, {"file_id": file_id})
        self.expect_hero_before_and_after_reload("Resume", legacy_href)

    def test_removing_other_title_leaves_resume_unchanged(self):
        self.seed(other=True)
        self.page.goto(self.url)
        self.expect(self.cards).to_have_count(2)
        href = self.hero.get_attribute("href")
        self.remove(self.other_anime, {"history_key": self.other_anime})
        self.expect_hero_before_and_after_reload("Resume", href)

    def test_failed_remove_keeps_card_and_resume(self):
        file_id = self.seed(indexed=True)
        self.page.goto(self.url)
        href = self.hero.get_attribute("href")
        self.page.route("**/api/watch-history/remove", lambda route: route.fulfill(
            status=503, json={"ok": False, "message": "Could not update Continue Watching. Try again."},
        ))
        self.remove(file_id, {"file_id": file_id}, success=False)
        self.expect(self.cards).to_have_count(1)
        self.expect(self.page.locator("#homeStatusText")).to_have_text("Could not update Continue Watching. Try again.")
        self.expect_hero_before_and_after_reload("Resume", href)

    def test_failed_home_refresh_uses_the_remaining_cards(self):
        file_id = self.seed(indexed=True, shadow=True)
        self.page.goto(self.url)
        self.expect(self.cards).to_have_count(2)
        legacy_href = self.cards.filter(has=self.page.locator(
            ".home-resume-remove:not([data-file-id])",
        )).locator(".home-resume-link").get_attribute("href")
        self.page.route(self.url, lambda route: route.fulfill(status=503, body="Unavailable"))
        self.remove(file_id, {"file_id": file_id})
        self.page.unroute(self.url)
        self.expect_hero_before_and_after_reload("Resume", legacy_href)

    def test_next_indexed_episode_becomes_resume_target(self):
        file_id = self.seed(indexed=True, older_episode=True)
        self.page.goto(self.url)
        self.expect(self.cards).to_have_count(1)
        self.remove(file_id, {"file_id": file_id})
        self.expect(self.hero).to_have_text("Resume")
        href = self.hero.get_attribute("href")
        self.assertTrue(urlsplit(href).path.endswith("/Season%2001/02.mkv"), href)
        self.page.reload()
        self.expect_hero("Resume", href)

    def test_late_home_response_does_not_restore_a_removed_resume_target(self):
        file_id = self.seed(indexed=True, shadow=True)
        self.page.goto(self.url)
        self.expect(self.cards).to_have_count(2)
        self.page.evaluate('''() => {
            const fetchPage = window.fetch.bind(window);
            window.fetch = async (url, options) => {
                const response = await fetchPage(url, options);
                if (url === window.location.href && !window.releaseFirstHomeResponse) {
                    await new Promise(resolve => {
                        window.releaseFirstHomeResponse = resolve;
                        document.documentElement.dataset.firstHomeResponseHeld = 'true';
                    });
                }
                return response;
            };
        }''')
        self.cards.locator(f'.home-resume-remove[data-file-id="{file_id}"]').click()
        self.expect(self.page.locator("html")).to_have_attribute("data-first-home-response-held", "true")
        self.remove(self.anime, {"history_key": self.anime})
        self.expect_hero("View Details", self.detail_url())
        self.page.evaluate("window.releaseFirstHomeResponse()")
        self.expect(self.cards).to_have_count(0)
        self.expect_hero_before_and_after_reload("View Details", self.detail_url())
