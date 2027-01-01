"""Review matches through host forms using a temporary library and watch store."""

from pathlib import Path

from anibase import db, library_watch, scanner, watch
from anibase.web import create_app
from tests.test_data_sync_b3 import _IsolatedScannerBase


class LibraryReviewTests(_IsolatedScannerBase):
    route = "/library/sources/review"

    def setUp(self):
        super().setUp()
        from unittest.mock import patch
        self.enterContext(patch("anibase.web.helpers.is_setup_complete", return_value=True))
        self.enterContext(patch("anibase.settings.get_action_token", return_value="fixture"))
        self.client = create_app().test_client()
        self.auth = {"X-Action-Token": "fixture"}

    def scan(self):
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])

    def file_id(self, relative):
        with db.db_connection() as conn:
            return conn.execute("SELECT id FROM library_files WHERE relative_path = ? AND available = 1",
                                (relative,)).fetchone()[0]

    def match(self, file_id):
        with db.db_connection() as conn:
            return conn.execute("""
                SELECT s.id, s.title, f.label
                FROM library_files f LEFT JOIN library_sources l ON l.id = f.source_id
                LEFT JOIN library_series s ON s.id = l.series_id WHERE f.id = ?
            """, (file_id,)).fetchone()

    def submit(self, **fields):
        return self.client.post(self.route, headers=self.auth, data=fields)

    def test_assign_split_reset_and_keep_decision_after_file_rename(self):
        for episode in ("A - 01.mkv", "B - 01.mkv", "01.mkv"):
            self.make_anime(self.library_a, "Mixed", episode)
        self.scan()
        unknown = self.file_id("Mixed/01.mkv")
        anime_a = self.file_id("Mixed/A - 01.mkv")
        series_a, _, _ = self.match(anime_a)
        self.assertIn(b'Mixed/01.mkv', self.client.get(self.route).data)
        self.assertEqual(self.client.post(self.route, data={"action": "assign"}).status_code, 403)
        self.assertEqual(self.submit(action="assign", file_id=unknown, series=series_a,
                                     new_title="", season="2", episode="12.5").status_code, 303)
        self.assertEqual(self.match(unknown), (series_a, "A", "Season 2 · Episode 12.5"))
        self.assertEqual(self.submit(action="assign", file_id=anime_a, series="",
                                     new_title="A - Separate Edition", episode="1").status_code, 303)
        self.assertNotEqual(self.match(anime_a)[0], series_a)
        original = Path(self.library_a) / "Mixed" / "01.mkv"
        renamed = original.with_name("02.mkv")
        original.rename(renamed)
        self.scan()
        self.assertEqual(self.file_id("Mixed/02.mkv"), unknown)
        self.assertEqual(self.match(unknown), (series_a, "A", "Season 2 · Episode 12.5"))
        self.assertIn(b'Use Detected Match', self.client.get(self.route, query_string={"file": unknown}).data)
        self.assertEqual(self.submit(action="reset", file_id=unknown).status_code, 303)
        self.assertIsNone(self.match(unknown)[0])
        self.assertTrue(renamed.is_file())

    def test_legacy_and_offline_progress_can_be_linked_without_overwrite(self):
        for name in ("01.mkv", "02.mkv", "03.mkv"):
            self.make_anime(self.library_a, "Series", name)
        self.scan()
        retired = self.file_id("Series/01.mkv")
        occupied = self.file_id("Series/02.mkv")
        target = self.file_id("Series/03.mkv")
        library_watch.save_progress(retired, 30, 80)
        library_watch.save_progress(occupied, 40, 80)
        (Path(self.library_a) / "Series" / "01.mkv").unlink()
        self.make_anime(self.library_a, "Series", "04.mkv")
        self.scan()
        second_target = self.file_id("Series/04.mkv")
        watch.db_save_watch_history_entry("Old Category", {
            "episode": "missing.mkv", "last_seconds": 70, "duration": 80,
        })
        offline_origin = f"file:{retired}"
        legacy = library_watch.legacy_origin("Old Category", "missing.mkv")
        self.assertIn(b'missing.mkv', self.client.get(self.route).data)
        search = self.client.get(self.route, query_string={"origin": offline_origin, "q": "Series"})
        self.assertIn(target.encode(), search.data)
        self.assertNotIn(occupied.encode(), search.data)
        self.assertEqual(self.submit(action="link", origin=offline_origin, target=occupied).status_code, 409)
        self.assertEqual(self.submit(action="link", origin=offline_origin, target=target).status_code, 303)
        self.assertEqual(self.submit(action="link", origin=legacy, target=second_target).status_code, 303)
        self.assertEqual(self.submit(action="link", origin=offline_origin, target=second_target).status_code, 409)
        self.assertIn(b'data-resume="30.0"', self.client.get(f"/library/file/{target}").data)
        self.assertIn(b'data-resume="70.0"', self.client.get(f"/library/file/{second_target}").data)
        self.assertIn(b'data-resume="40.0"', self.client.get(f"/library/file/{occupied}").data)
        self.assertNotIn(b'missing.mkv', self.client.get(self.route).data)
        self.assertEqual(watch.load_history_data()["Old Category"]["last_seconds"], 70)
        with db.db_connection() as conn:
            self.assertEqual(conn.execute("SELECT current_seconds FROM library_watch_progress WHERE file_id = ?",
                                          (retired,)).fetchone(), (30,))

    def test_manual_assignment_does_not_reclassify_the_rest_of_a_title(self):
        for name in ("01.mkv", "02.mkv"):
            self.make_anime(self.library_a, "Series", name)
        self.scan()
        moved = self.file_id("Series/01.mkv")
        remaining = self.file_id("Series/02.mkv")
        initial_series = self.match(remaining)[0]
        self.assertEqual(self.submit(action="assign", file_id=moved, new_title="New Series", episode="1").status_code, 303)
        self.scan()
        self.assertEqual(self.match(remaining)[0], initial_series)
        self.assertEqual(self.submit(action="reset", file_id=moved).status_code, 303)
        self.assertEqual(self.match(moved)[0], initial_series)
