"""Exercise portable Library Sources backups through Settings API routes."""

from io import BytesIO
import json
from pathlib import Path
import shutil
from unittest.mock import patch

from anibase import constants, db, library_watch, scanner, watch
from anibase.library_review import assign_file, review_progress_entries
from anibase.web import create_app
from tests.test_data_sync_b3 import _IsolatedScannerBase


class LibraryBackupTests(_IsolatedScannerBase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("anibase.web.helpers.is_setup_complete", return_value=True))
        self.enterContext(patch("anibase.settings.get_action_token", return_value="fixture"))
        self.client = create_app().test_client()
        self.headers = {"X-Action-Token": "fixture", "Accept": "application/json"}

    def _upload(self, path, payload, *sections):
        route = "/api/settings/backup/inspect" if path == "inspect" else "/settings/backup/import"
        return self.client.post(
            route, headers=self.headers,
            data={"backup_file": (BytesIO(json.dumps(payload).encode()), "backup.json"),
                  **{section: "1" for section in sections}},
        )

    def _file(self, path):
        with db.db_connection() as conn:
            return conn.execute("""
                SELECT f.id, s.id, s.title FROM library_files f
                LEFT JOIN library_sources l ON l.id = f.source_id
                LEFT JOIN library_series s ON s.id = l.series_id
                WHERE f.relative_path = ? AND f.available = 1
            """, (path,)).fetchone()

    def test_backup_reassociates_verified_progress_and_match_on_a_new_profile(self):
        self.make_anime(self.library_a, "Drop", "01.mkv")
        self.make_anime(self.library_a, "Real Show", "02.mkv")
        watch.db_save_watch_history_entry("Drop", {"episode": "01.mkv", "last_seconds": 43, "duration": 80})
        self.assertEqual(scanner.sync_all_library(enrich_metadata=False, import_watch_history=True)["imported"], 1)
        first, _, _ = self._file("Drop/01.mkv")
        _, series_id, _ = self._file("Real Show/02.mkv")
        with db.db_connection() as conn:
            assign_file(conn, first, series_id=series_id, new_title="", season="2", episode="3")
        response = self.client.get("/settings/backup/export?include_watch_history=1"
                                   "&include_settings=0&include_mappings=0&include_reviews=0",
                                   headers=self.headers)
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.data)
        self.assertNotIn(self.library_a, response.get_data(as_text=True))
        self.assertIn("library_identity", payload["included_sections"])
        self.assertEqual(payload["library_identity"]["files"][0]["origins"],
                         [library_watch.legacy_origin("Drop", "01.mkv")])
        payload.pop("watch_history")
        payload.pop("watch_status")
        inspection = self._upload("inspect", payload)
        self.assertEqual(inspection.status_code, 200)
        self.assertTrue(inspection.json["summary"]["has_watch_history"])
        self.assertEqual(inspection.json["summary"]["library_identity_count"], 1)

        root = Path(self.library_b)
        shutil.copytree(self.library_a, root)
        constants.ANIME_PATHS = [str(root)]
        constants.DB_PATH = str(Path(self.cache_dir) / "new-profile.db")
        db.init_db()
        before_scan = self._upload("import", payload, "restore_watch_history")
        self.assertEqual(before_scan.status_code, 200)
        self.assertIn("could not be matched", before_scan.json["warnings"][0])
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])

        # A similarly named replacement must not inherit the saved state.
        target = root / "Drop/01.mkv"
        original = target.read_bytes()
        target.write_bytes(b"different content")
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        wrong_file = self._upload("import", payload, "restore_watch_history")
        self.assertEqual(wrong_file.status_code, 200)
        self.assertIn("could not be matched", wrong_file.json["warnings"][0])
        target.write_bytes(original)
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        restored_file, _, _ = self._file("Drop/01.mkv")
        _, destination_series, _ = self._file("Real Show/02.mkv")
        self.assertNotEqual(first, restored_file)
        restored = self._upload("import", payload, "restore_watch_history")
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(restored.json["warnings"], [])
        self.assertEqual(self._file("Drop/01.mkv"), (restored_file, destination_series, "Real Show"))
        self.assertIn(b'data-resume="43.0"', self.client.get(f"/library/file/{restored_file}").data)
        with db.db_connection() as conn:
            self.assertEqual(conn.execute("SELECT origin, file_id FROM library_watch_matches").fetchall(),
                             [(library_watch.legacy_origin("Drop", "01.mkv"), restored_file)])
            self.assertEqual(conn.execute("SELECT label FROM library_file_matches").fetchone(),
                             ("Season 2 · Episode 3",))

        library_watch.save_progress(restored_file, 51, 80)
        self.assertEqual(self._upload("import", payload, "restore_watch_history").status_code, 200)
        self.assertIn(b'data-resume="51.0"', self.client.get(f"/library/file/{restored_file}").data)
        with db.db_connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM library_file_matches").fetchone(), (1,))

    def test_invalid_backup_is_rejected_before_restoring_legacy_history(self):
        payload = {
            "format": "anibase-settings-backup", "version": 2,
            "watch_history": {"Show": {"episode": "01.mkv", "last_seconds": 20}},
            "library_identity": {
                "version": 1, "series": {},
                "files": [{"id": "1" * 32, "path": "../01.mkv", "sample": "2" * 64, "size": 30,
                           "progress": {"seconds": 20}}],
            },
        }
        response = self._upload("import", payload, "restore_watch_history")
        self.assertEqual(response.status_code, 400)
        self.assertIn("Invalid Library Sources", response.json["error"])
        self.assertEqual(watch.load_history_data(), {})

    def test_restore_defers_legacy_origin_when_the_old_path_is_reused(self):
        self.make_anime(self.library_a, "Show", "01.mkv")
        original = Path(self.library_a, "Show", "01.mkv")
        watch.db_save_watch_history_entry("Show", {"episode": "01.mkv", "last_seconds": 43, "duration": 80})
        import_history = {"enrich_metadata": False, "import_watch_history": True}
        self.assertEqual(scanner.sync_all_library(**import_history)["imported"], 1)
        moved = original.with_name("02.mkv")
        original.rename(moved)
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        export_url = ("/settings/backup/export?include_watch_history=1"
                      "&include_settings=0&include_mappings=0&include_reviews=0")
        payload = json.loads(self.client.get(export_url, headers=self.headers).data)
        origin = library_watch.legacy_origin("Show", "01.mkv")
        self.assertEqual(payload["library_identity"]["files"][0]["path"], "Show/02.mkv")

        self.make_anime(self.library_b, "Show", "01.mkv")
        replacement = Path(self.library_b, "Show", "01.mkv")
        replacement.write_bytes(b"unrelated replacement")
        constants.ANIME_PATHS = [self.library_b]
        constants.DB_PATH = str(Path(self.cache_dir) / "destination.db")
        db.init_db()
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        restore = self._upload("import", payload, "restore_watch_history")
        self.assertEqual(restore.status_code, 200)
        self.assertIn("could not be matched", restore.json["warnings"][0])
        self.assertEqual(watch.load_history_data()["Show"]["last_seconds"], 43)

        result = scanner.sync_all_library(**import_history)
        self.assertEqual(result["imported"], 0)
        self.assertGreater(result["unresolved"], 0)
        with db.db_connection() as conn:
            self.assertIn(origin, review_progress_entries(conn))
        deferred = json.loads(self.client.get(export_url, headers=self.headers).data)
        self.assertEqual(deferred["library_identity"]["pending_origins"], [origin])
        self.assertTrue(self._upload("inspect", deferred).json["summary"]["has_watch_history"])

        constants.DB_PATH = str(Path(self.cache_dir) / "retry.db")
        db.init_db()
        self.assertEqual(self._upload("import", deferred, "restore_watch_history").status_code, 200)
        self.assertEqual(scanner.sync_all_library(**import_history)["imported"], 0)

        shutil.copy2(moved, replacement.with_name("02.mkv"))
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        retry = self._upload("import", payload, "restore_watch_history")
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.json["warnings"], [])
        self.assertEqual(scanner.sync_all_library(**import_history)["imported"], 0)
        with db.db_connection() as conn:
            self.assertEqual(conn.execute("""
                SELECT f.relative_path, w.current_seconds FROM library_watch_progress w
                JOIN library_files f ON f.id = w.file_id
            """).fetchall(), [("Show/02.mkv", 43)])
            self.assertEqual(conn.execute("SELECT origin FROM library_watch_matches").fetchall(), [(origin,)])
        restored = json.loads(self.client.get(export_url, headers=self.headers).data)
        self.assertNotIn("pending_origins", restored["library_identity"])

    def test_existing_indexed_progress_keeps_legacy_origin_through_backup(self):
        self.make_anime(self.library_a, "Show", "01.mkv")
        original = Path(self.library_a, "Show", "01.mkv")
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        file_id, _, _ = self._file("Show/01.mkv")
        library_watch.save_progress(file_id, 53, 80)
        watch.db_save_watch_history_entry("Show", {"episode": "01.mkv", "last_seconds": 43, "duration": 80})
        import_history = {"enrich_metadata": False, "import_watch_history": True}
        for _ in range(2):
            self.assertEqual(scanner.sync_all_library(**import_history)["imported"], 0)
        moved = original.with_name("02.mkv")
        original.rename(moved)
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        export_url = ("/settings/backup/export?include_watch_history=1"
                      "&include_settings=0&include_mappings=0&include_reviews=0")
        payload = json.loads(self.client.get(export_url, headers=self.headers).data)

        self.make_anime(self.library_b, "Show", "01.mkv")
        replacement = Path(self.library_b, "Show", "01.mkv")
        replacement.write_bytes(b"unrelated replacement")
        shutil.copy2(moved, replacement.with_name("02.mkv"))
        constants.ANIME_PATHS = [self.library_b]
        constants.DB_PATH = str(Path(self.cache_dir) / "existing-progress-restore.db")
        db.init_db()
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        self.assertEqual(self._upload("import", payload, "restore_watch_history").status_code, 200)
        for _ in range(2):
            self.assertEqual(scanner.sync_all_library(**import_history)["imported"], 0)
        with db.db_connection() as conn:
            self.assertEqual(conn.execute("""
                SELECT f.relative_path, w.current_seconds FROM library_watch_progress w
                JOIN library_files f ON f.id = w.file_id
            """).fetchall(), [("Show/02.mkv", 53)])
            self.assertEqual(conn.execute("SELECT origin FROM library_watch_matches").fetchall(),
                             [(library_watch.legacy_origin("Show", "01.mkv"),)])

    def test_export_reports_unavailable_library_sources_section(self):
        with patch("anibase.web.api.backup_routes.export_library_state", side_effect=RuntimeError("db locked")):
            response = self.client.get("/settings/backup/export?include_tracker=0", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.data)
        self.assertIn("watch_history", payload["included_sections"])
        self.assertNotIn("library_identity", payload["included_sections"])
        self.assertIn("Failed to export Library Sources progress and manual matches.", payload["export_warnings"])
