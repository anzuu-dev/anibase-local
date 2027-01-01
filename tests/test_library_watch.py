"""Watch history migration exercises a temporary library and SQLite profile."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch

from anibase import constants, db, library_watch, scanner, watch
from anibase.library_review import review_progress_entries
from anibase.web import create_app
from tests.test_data_sync_b3 import _IsolatedScannerBase


class LibraryWatchTests(_IsolatedScannerBase):
    def _import(self):
        return scanner.sync_all_library(enrich_metadata=False, import_watch_history=True)

    def _progress(self):
        with db.db_connection() as conn:
            return conn.execute("""
                SELECT f.relative_path, w.current_seconds, w.watched, w.continue_watching
                FROM library_watch_progress w JOIN library_files f ON f.id = w.file_id
                ORDER BY f.relative_path
            """).fetchall()

    def test_category_history_and_json_backup_are_restorable(self):
        self.make_anime(self.library_a, "Action/86/Season 01", "07.mkv")
        self.make_anime(self.library_a, "Action/86/Season 01", "08.mkv")
        with db.db_connection() as conn:
            watch.db_save_watch_history_entry("Action", {
                "episode": "86\\Season 01\\07.mkv", "last_seconds": 93, "duration": 1200,
                "updated_at": "2027-01-01T10:00:00",
            }, conn)
        mirror = {"86": {"Season 01/08.mkv": {"watched": True, "current_seconds": 1200, "duration": 1200}}}
        original = json.dumps(mirror).encode()
        mirror_path = Path(constants.WATCH_STATUS_FILE + ".bak")
        mirror_path.write_bytes(original)

        result = self._import()
        self.assertEqual(result["imported"], 2)
        self.assertEqual(self._progress(), [
            ("Action/86/Season 01/07.mkv", 93, 0, 1),
            ("Action/86/Season 01/08.mkv", 1200, 1, 0),
        ])
        bundle = Path(self.root) / "library-history-backups" / result["backup"]
        self.assertEqual(json.loads((bundle / "manifest.json").read_text())["mirrors"],
                         {"status.json.bak": mirror_path.name})
        self.assertEqual((bundle / "status.json.bak").read_bytes(), original)
        restored_path = Path(self.root) / "restored.db"
        with closing(sqlite3.connect(bundle / "library.db")) as source, \
             closing(sqlite3.connect(restored_path)) as target:
            source.backup(target)
            self.assertEqual(target.execute("SELECT last_seconds FROM watch_history").fetchone(), (93,))
            self.assertEqual(target.execute("SELECT COUNT(*) FROM library_watch_progress").fetchone(), (0,))
        self.assertEqual(self._import()["imported"], 0)
        self.assertEqual(list(bundle.parent.iterdir()), [bundle])
        self.assertEqual(watch.load_history_data()["Action"]["last_seconds"], 93)

    def test_import_does_not_replay_progress_when_renamed_file_path_is_reused(self):
        self.make_anime(self.library_a, "Series", "01.mkv")
        watch.db_save_watch_history_entry("Series", {
            "episode": "01.mkv", "last_seconds": 30, "duration": 80,
        })
        self.assertEqual(self._import()["imported"], 1)
        original = Path(self.library_a) / "Series/01.mkv"
        original.rename(original.with_name("02.mkv"))
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        with db.db_connection() as conn:
            self.assertEqual(review_progress_entries(conn), {})
            self.assertEqual(conn.execute("""
                SELECT f.relative_path FROM library_watch_matches m
                JOIN library_files f ON f.id = m.file_id WHERE m.origin = ?
            """, (library_watch.legacy_origin("Series", "01.mkv"),)).fetchone(), ("Series/02.mkv",))
        original.write_bytes(b"a different video file")
        result = self._import()
        self.assertEqual((result["imported"], result["unresolved"]), (0, 0))
        self.assertEqual(self._progress(), [("Series/02.mkv", 30, 0, 1)])

    def test_preupgrade_import_stays_ambiguous_if_old_path_is_reused(self):
        self.make_anime(self.library_a, "Series", "01.mkv")
        watch.db_save_watch_history_entry("Series", {
            "episode": "01.mkv", "last_seconds": 30, "duration": 80,
        })
        self.assertEqual(self._import()["imported"], 1)
        # Schema 8 stored imported progress without an origin link or path history.
        with db.db_connection() as conn:
            conn.execute("DELETE FROM library_watch_matches")
            conn.execute("DROP TABLE library_previous_paths")
            conn.execute("PRAGMA user_version = 8")
        db.init_db()
        original = Path(self.library_a) / "Series/01.mkv"
        original.rename(original.with_name("02.mkv"))
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        original.write_bytes(b"a different video file")
        result = self._import()
        self.assertEqual((result["imported"], result["unresolved"]), (0, 1))
        self.assertEqual(self._progress(), [("Series/02.mkv", 30, 0, 1)])

    def test_ambiguous_and_disconnected_sources_are_not_imported(self):
        constants.ANIME_PATHS = [self.library_a, self.library_b]
        self.make_anime(self.library_a, "Action/Show", "01.mkv")
        with db.db_connection() as conn:
            watch.db_save_watch_history_entry("Show", {"episode": "01.mkv", "last_seconds": 30}, conn)
        self.assertEqual(self._import()["reason"], "incomplete_scan")
        self.assertEqual(self._progress(), [])
        self.make_anime(self.library_b, "Other/Show", "01.mkv")
        result = self._import()
        self.assertEqual((result["imported"], result["unresolved"]), (0, 1))
        self.assertEqual(self._progress(), [])
        self.assertFalse((Path(self.root) / "library-history-backups").exists())

    def test_failed_backup_and_failed_transaction_leave_legacy_rows_for_retry(self):
        for name in ("01.mkv", "02.mkv"):
            self.make_anime(self.library_a, "Series", name)
            with db.db_connection() as conn:
                watch.db_save_episode_watch_status("Series", name, {"current_seconds": 11}, conn)
        with patch.object(library_watch, "_backup_legacy", side_effect=OSError("Disk full")):
            with self.assertRaises(OSError):
                self._import()
        self.assertEqual(self._progress(), [])
        with db.db_connection() as conn:
            conn.execute("""
                CREATE TRIGGER fail_second_match BEFORE INSERT ON library_watch_matches
                WHEN NEW.origin = 'legacy:["Series", "02.mkv"]'
                BEGIN SELECT RAISE(ABORT, 'Simulated interruption'); END
            """)
        with self.assertRaises(sqlite3.IntegrityError):
            self._import()
        self.assertEqual(self._progress(), [])
        with db.db_connection() as conn:
            self.assertEqual(conn.execute("SELECT * FROM library_watch_matches").fetchall(), [])
            conn.execute("DROP TRIGGER fail_second_match")
        self.assertEqual(self._import()["imported"], 2)
        self.assertEqual(len(watch.load_watch_status()["Series"]), 2)

    def test_player_resumes_migrated_file_and_saves_new_progress(self):
        self.make_anime(self.library_a, "Series", "01.mkv")
        with db.db_connection() as conn:
            watch.db_save_watch_history_entry("Series", {
                "episode": "01.mkv", "last_seconds": 27, "duration": 80,
            }, conn)
        with patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="fixture"):
            client = create_app().test_client()
            auth = {"X-Action-Token": "fixture"}
            self.assertEqual(client.post("/library/sources/import-history").status_code, 403)
            self.assertIn(b"Imported progress for 1 file", client.post("/library/sources/import-history", headers=auth).data)
            self.assertIn(b"Continue Watching", client.get("/library/sources").data)
            with db.db_connection() as conn:
                file_id = conn.execute("SELECT id FROM library_files").fetchone()[0]
            player = f"/library/file/{file_id}"
            self.assertIn(b'data-resume="27.0"', client.get(player).data)
            response = client.post(player + "/progress", headers=auth,
                                   json={"seconds": 43, "duration": 80})
            self.assertEqual(response.status_code, 200)
            self.assertIn(b'data-resume="43.0"', client.get(player).data)
            self.assertEqual(self._import()["imported"], 0)
            self.assertIn(b'data-resume="43.0"', client.get(player).data)
