"""Verify incremental scans and file identity using temporary library trees."""

import os
from pathlib import Path
import time
from unittest.mock import patch

from watchdog.events import FileMovedEvent

from anibase import constants, db, library_folders, library_identity, library_watch, scanner, watcher
from anibase.library_review import assign_file
from anibase.web import create_app
from tests.test_data_sync_b3 import _IsolatedScannerBase


class LibraryRelocationTests(_IsolatedScannerBase):
    def setUp(self):
        super().setUp()
        self.root_path = Path(self.library_a).resolve()
        self.addCleanup(scanner.clear_media_path_cache)

    def _add(self, relative, data=b"fixture"):
        path = self.root_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def _rows(self):
        with db.db_connection() as conn:
            return dict(conn.execute("SELECT relative_path, id FROM library_files WHERE available = 1"))

    def _progress(self, identifier):
        with db.db_connection() as conn:
            return conn.execute("""
                SELECT current_seconds, watched FROM library_watch_progress WHERE file_id = ?
            """, (identifier,)).fetchone()

    def test_auto_import_indexes_the_actual_destination_without_an_observer(self):
        self._add("Show/01.mkv")
        destination = Path(self.library_b, "Category", "Show")
        destination.mkdir(parents=True)
        staged = Path(self.root, "Show - 02.mkv")
        staged.write_bytes(b"downloaded episode")
        with patch.object(constants, "ANIME_PATHS", [self.library_a, self.library_b]), \
             patch.object(scanner, "get_cached_anilist_info", return_value={}):
            self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
            actual = watcher.move_auto_import_file(str(staged), str(destination), "Show")
            self.assertEqual(Path(actual), destination / staged.name)
            self.assertFalse(staged.exists())
            self.assertIn("Category/Show/Show - 02.mkv", self._rows())
            self.assertEqual(Path(scanner.find_anime_path("Show")), self.root_path / "Show")

    def test_auto_import_retries_indexing_after_an_active_scan(self):
        destination = self.root_path / "Show"
        staged = Path(self.root, "Show - 01.mkv")
        staged.write_bytes(b"downloaded episode")
        self.addCleanup(watcher.stop_library_observer)
        with patch.object(constants, "LIBRARY_SYNC_DEBOUNCE_SECONDS", 0.01), \
             patch.object(scanner, "get_cached_anilist_info", return_value={}):
            with constants.LIBRARY_SYNC_LOCK:
                actual = watcher.move_auto_import_file(str(staged), str(destination), "Show")
                self.assertTrue(Path(actual).is_file())
                self.assertEqual(self._rows(), {})
            deadline = time.monotonic() + 5
            while not self._rows() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertIn("Show/Show - 01.mkv", self._rows())
            self.assertEqual(self.fts_names(), {"Show"})

    def test_rename_and_move_preserve_file_id_and_scan_only_touched_branches(self):
        video = self._add("Action/86/01.mkv")
        self._add("Comedy/Other/01.mp4")
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        watched = self._rows()["Action/86/01.mkv"]
        library_watch.save_progress(watched, 40, 40, ended=True)
        destination = self.root_path / "Archive/86/02.mkv"
        destination.parent.mkdir(parents=True)
        video.rename(destination)
        handler = watcher.LibraryHandler()
        with patch.object(watcher, "queue_anime_sync") as queue:
            handler.on_moved(FileMovedEvent(str(video), str(destination)))
            branches = queue.call_args.args[0]
        self.assertEqual({part for _, part in branches}, {"Action", "Archive"})
        with patch.object(library_folders, "discover_branch", wraps=library_folders.discover_branch) as discover:
            self.assertTrue(scanner.sync_library_branches(branches)["ok"])
        self.assertEqual({Path(call.args[0]).name for call in discover.call_args_list}, {"Action", "Archive"})
        self.assertEqual(self._rows()["Archive/86/02.mkv"], watched)
        self.assertEqual(self._progress(watched), (40, 1))
        self.assertEqual(self.fts_names(), {"86", "Other"})
        self.assertEqual(Path(scanner.find_anime_path("86")), destination.parent)

        self._add("Archive/86/03.mp4", b"new episode")
        self.assertTrue(scanner.sync_library_branches(((str(self.root_path), "Archive"),))["ok"])
        with db.db_connection() as conn:
            self.assertEqual(conn.execute("SELECT episodes FROM anime_library WHERE name = '86'").fetchone(), (2,))

    def test_copy_and_replacement_do_not_inherit_progress(self):
        original = self._add("Show/01.mkv")
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        old = self._rows()["Show/01.mkv"]
        library_watch.save_progress(old, 13, 40)
        self._add("Copies/Show/01.mkv", original.read_bytes())
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        self.assertNotEqual(self._rows()["Copies/Show/01.mkv"], old)
        self.assertIsNone(self._progress(self._rows()["Copies/Show/01.mkv"]))

        temporary = self._add("Show/replacement.part", b"new video")
        temporary.replace(original)
        with patch("anibase.web.helpers.is_setup_complete", return_value=True):
            with create_app().test_client().get(f"/library/file/{old}/stream") as response:
                self.assertEqual(response.status_code, 404)
        self.assertTrue(scanner.sync_library_branches(((str(self.root_path), "Show"),))["ok"])
        new = self._rows()["Show/01.mkv"]
        self.assertNotEqual(old, new)
        self.assertIsNone(self._progress(new))
        self.assertEqual(self._progress(old), (13, 0))

    def test_transient_identity_read_error_preserves_previous_inventory_until_retry(self):
        video = self._add("Show/01.mkv")
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        old = self._rows()["Show/01.mkv"]
        library_watch.save_progress(old, 18, 80)
        self._add("Show/00.mkv", b"actual new episode")
        read_evidence = library_identity._file_evidence

        def fail_late(root, relative, existing):
            if relative.endswith("01.mkv"):
                raise OSError("Temporary read error")
            return read_evidence(root, relative, existing)

        with patch.object(library_identity, "_file_evidence", side_effect=fail_late):
            result = scanner.sync_library_branches(((str(self.root_path), "Show"),))
            self.assertFalse(result["ok"])
            self.assertEqual(result["scan_errors"][0]["path"], str(video))
            self.assertEqual(self._rows(), {"Show/01.mkv": old})
            result = scanner.sync_all_library(enrich_metadata=False)
            self.assertFalse(result["ok"])
            self.assertEqual(self._rows(), {"Show/01.mkv": old})
            self.assertEqual(self._progress(old), (18, 0))
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        self.assertEqual(self._rows()["Show/01.mkv"], old)
        self.assertIn("Show/00.mkv", self._rows())

    def test_full_scan_preserves_rename_and_offline_root_defers_scan(self):
        video = self._add("Show/01.mkv")
        second = Path(self.library_b)
        second.mkdir()
        constants.ANIME_PATHS = [self.library_a, self.library_b]
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        old = self._rows()["Show/01.mkv"]
        library_watch.save_progress(old, 11, 40)
        target = video.with_name("02.mkv")
        video.rename(target)
        second.rmdir()
        self.assertEqual(scanner.sync_library_branches(((str(self.root_path), "Show"),))["reason"],
                         "full_scan_required")
        self.assertEqual(self._rows()["Show/01.mkv"], old)
        second.mkdir()
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        self.assertEqual(self._rows()["Show/02.mkv"], old)
        self.assertEqual(self._progress(old), (11, 0))

    def test_overlapping_root_order_preserves_progress_and_manual_match(self):
        self._add("Action/Show/01.mkv")
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        old = self._rows()["Action/Show/01.mkv"]
        library_watch.save_progress(old, 25, 80)
        with db.db_connection() as conn:
            assign_file(conn, old, series_id="", new_title="My Edition", season="", episode="7")
        child = str(self.root_path / "Action")
        for roots, expected_path in (
            ([child, self.library_a], "Show/01.mkv"),
            ([self.library_a, child], "Action/Show/01.mkv"),
            ([child], "Show/01.mkv"),
            ([self.library_a], "Action/Show/01.mkv"),
        ):
            with self.subTest(roots=roots):
                constants.ANIME_PATHS = roots
                self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
                self.assertEqual(self._rows(), {expected_path: old})
                self.assertEqual(self._progress(old), (25, 0))
                with db.db_connection() as conn:
                    self.assertEqual(conn.execute(
                        "SELECT label FROM library_file_matches WHERE file_id = ?", (old,)
                    ).fetchone(), ("Episode 7",))

    def test_existing_empty_alias_recovers_progress_but_conflicting_aliases_are_preserved(self):
        self._add("Action/Show/01.mkv")
        child = str(self.root_path / "Action")
        for existing_progress in (False, True):
            with self.subTest(existing_progress=existing_progress):
                constants.ANIME_PATHS = [self.library_a]
                self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
                original = self._rows()["Action/Show/01.mkv"]
                library_watch.save_progress(original, 25, 80)
                # Reproduce the duplicate row an earlier release could create.
                with db.db_connection() as conn:
                    conn.execute("""
                        INSERT INTO library_files (id, source_id, root, relative_path, episode_key, label,
                                                   available, file_key, signature, sample)
                        SELECT 'old-alias', source_id, ?, 'Show/01.mkv', episode_key, label,
                               0, file_key, signature, sample FROM library_files WHERE id = ?
                    """, (child, original))
                if existing_progress:
                    library_watch.save_progress("old-alias", 12, 80)
                constants.ANIME_PATHS = [child, self.library_a]
                self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
                self.assertEqual(self._rows(), {
                    "Show/01.mkv": "old-alias" if existing_progress else original,
                })
                self.assertEqual(self._progress(original), (25, 0))
                self.assertEqual(self._progress("old-alias"), (12, 0) if existing_progress else None)
                with db.db_connection() as conn:
                    conn.execute("DELETE FROM library_watch_progress WHERE file_id = 'old-alias'")
                    conn.execute("DELETE FROM library_files WHERE id = 'old-alias'")

    def test_hard_link_does_not_claim_old_progress(self):
        video = self._add("Show/01.mkv")
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        old = self._rows()["Show/01.mkv"]
        link = video.with_name("02.mkv")
        try:
            os.link(video, link)
        except OSError:
            self.skipTest("Hard links are unavailable")
        video.rename(video.with_name("03.mkv"))
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        self.assertNotIn(old, self._rows().values())

    def test_real_observer_updates_library_sources_and_keeps_resume(self):
        video = self._add("Action/86/01.mkv")
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        file_id = self._rows()["Action/86/01.mkv"]
        library_watch.save_progress(file_id, 19, 80)
        destination = self.root_path / "Archive"
        destination.mkdir()
        with patch.object(constants, "LIBRARY_SYNC_DEBOUNCE_SECONDS", 0.05):
            watcher.reconfigure_library_observer(strict=True)
            try:
                video.parent.rename(destination / "86")
                deadline = time.monotonic() + 8
                while "Archive/86/01.mkv" not in self._rows() and time.monotonic() < deadline:
                    time.sleep(0.025)
            finally:
                watcher.stop_library_observer()
        self.assertEqual(self._rows(), {"Archive/86/01.mkv": file_id})
        self.assertEqual(self._progress(file_id), (19, 0))

    def test_version_six_upgrade_preserves_file_links(self):
        video = self._add("Series/01.mkv")
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        file_id = self._rows()["Series/01.mkv"]
        library_watch.save_progress(file_id, 17, 80)
        with db.db_connection() as conn:
            conn.execute("""
                CREATE TABLE legacy_files (
                    id TEXT PRIMARY KEY, source_id TEXT, root TEXT, relative_path TEXT,
                    episode_key TEXT, label TEXT, available INTEGER, UNIQUE(root, relative_path)
                )
            """)
            conn.execute("""
                INSERT INTO legacy_files SELECT id, source_id, root, relative_path, episode_key, label, available
                FROM library_files
            """)
            conn.execute("DROP TABLE library_files")
            conn.execute("ALTER TABLE legacy_files RENAME TO library_files")
            conn.execute("PRAGMA user_version = 6")
        db.init_db()
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        video.rename(video.with_name("02.mkv"))
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        self.assertEqual(self._rows(), {"Series/02.mkv": file_id})
        self.assertEqual(self._progress(file_id), (17, 0))
        with db.db_connection() as conn:
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
