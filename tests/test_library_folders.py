"""Synthetic folder trees only. Never scan the user's configured library."""

import errno
import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from anibase import constants, db, library_folders, media, metadata, scanner, watch, watcher
from anibase.integrations import mal
from anibase.web import create_app, routes_pages
from tests.test_data_sync_b3 import _IsolatedScannerBase


class FolderDiscoveryTests(_IsolatedScannerBase):
    def setUp(self):
        super().setUp()
        self.addCleanup(scanner.clear_media_path_cache)
        self.root_dir = Path(self.library_a)
        self.app = create_app()
        self.app.config["TESTING"] = True

    def add(self, relative):
        path = self.root_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"video")
        return path

    def scan(self):
        return scanner.sync_all_library(enrich_metadata=False)

    def test_categories_are_not_series(self):
        video = self.add("Action/86/86 - 07.mkv")
        self.add("Action/86/86 - 08.MP4")
        self.add("Action/2024/Fall/Studio A/Show/Season 01/Episode 01.mkv")
        self.add("Action/2024/Fall/Studio A/Show/Season 02/S02E01.mkv")
        self.add("Romance/Series 2024/01.mp4")
        self.add("Another/2020/One/01.mkv")
        self.add("Archive/OVA/Some Show/01.mkv")
        self.add("Action/trailer.mkv")
        for name in ("Empty", "Action/Extras", "Pictures", "Unused/Season 01"):
            (self.root_dir / name).mkdir(parents=True, exist_ok=True)
        for name in (".hidden/Title/01.mkv", "_Unmatched Downloads/Missing/01.mkv",
                     "Pictures/cover.jpg", "Incoming/01.mkv.part", "Action/Extras/Trailer.mp4",
                     "More/Films/Movie.mkv", "Sample/.hidden.mp4"):
            self.add(name)
        constants.MOVIE_PATH = str(self.root_dir / "More" / "Films")
        self.assertEqual(self.scan()["anime_count"], 5)
        expected = {"86": 2, "Show": 2, "Series 2024": 1, "One": 1, "Some Show": 1}
        with db.db_connection() as conn:
            self.assertEqual(dict(conn.execute("SELECT name, episodes FROM anime_library")), expected)
        self.assertEqual(self.fts_names(), set(expected))
        self.assertEqual(scanner.get_existing_anime_names(), set(expected))
        self.assertEqual(scanner.find_anime_path("86"), str(video.parent))
        for name in ("Action", "2024", "Season 01", "Action/86", "../86", ".hidden", "Empty"):
            self.assertIsNone(scanner.find_anime_path(name), name)
        scanner.clear_media_path_cache()
        self.assertEqual(scanner.find_media_path("86"), str(video.parent))
        folder, score, _ = watcher.resolve_auto_import_target("86", {
            "library_paths": [self.library_a], "auto_import_destination_root": self.library_a,
        })
        self.assertEqual((folder["path"], score), (str(video.parent), 1))

    def test_duplicate_title_precedence_is_stable(self):
        self.add("Z/Show/01.mp4")
        first = self.add("A/Show/01.mp4")
        self.scan()
        self.assertEqual(scanner.find_anime_path("Show"), str(first.parent))
        direct = self.add("Show/01.mp4")
        self.scan()
        self.assertEqual(scanner.find_anime_path("Show"), str(direct.parent))
        self.assertEqual(self.db_names(), {"Show"})
        direct.unlink()
        with patch.object(scanner, "get_cached_anilist_info", return_value={}):
            self.assertTrue(scanner.sync_anime_to_db("Show")["ok"])
        self.assertEqual(scanner.find_anime_path("Show"), str(first.parent))

    def test_named_seasons_are_grouped_without_moving_files_or_losing_progress(self):
        first = self.add("Watchlist/Clannad/Clannad/Clannad - 01.mkv")
        second = self.add("Watchlist/Clannad/Clannad After Story/Clannad After Story - 01.mkv")
        owner = first.parent.parent
        with patch.dict(library_folders._NAMED_SEASONS, clear=True):
            self.assertEqual(self.scan()["anime_count"], 2)
        with db.db_connection() as conn:
            old_ids = dict(conn.execute("SELECT relative_path, id FROM library_files WHERE available = 1"))
            first_series = conn.execute("SELECT series_id FROM library_sources WHERE relative_path = ?",
                                        ("Watchlist/Clannad/Clannad",)).fetchone()[0]
            for path, seconds, updated in ((first, 30, "2026-12-01T00:00:00"), (second, 45, "2026-12-02T00:00:00")):
                title = path.parent.name
                watch.db_save_watch_history_entry(title, {
                    "episode": path.name, "last_seconds": seconds, "duration": 100, "updated_at": updated,
                }, conn=conn)
                watch.db_save_episode_watch_status(title, path.name, {
                    "current_seconds": seconds, "progress": seconds, "duration": 100, "updated_at": updated,
                }, conn=conn)
            watch.db_save_episode_watch_status("Clannad", f"Clannad/{first.name}", {
                "current_seconds": 10, "progress": 10, "duration": 100, "updated_at": "2026-11-30T00:00:00",
            }, conn=conn)

        with patch.object(scanner, "_schedule_watch_json_backup_flush"):
            self.assertEqual(self.scan()["anime_count"], 1)
            self.assertEqual(self.scan()["anime_count"], 1)
        self.assertTrue(first.is_file() and second.is_file())
        self.assertEqual(self.db_names(), {"Clannad"})
        self.assertEqual(scanner.find_anime_path("Clannad"), str(owner))
        self.assertFalse(library_folders.safe_to_delete(str(owner)))
        self.assertEqual(library_folders.episode_groups(owner), (["Clannad", "Clannad After Story"], False))
        self.assertEqual(metadata.get_season_metadata_name("Clannad", "Clannad After Story"), "Clannad After Story")
        with db.db_connection() as conn:
            self.assertEqual(dict(conn.execute("SELECT relative_path, id FROM library_files WHERE available = 1")), old_ids)
            self.assertEqual(set(conn.execute("""
                SELECT s.series_id, f.episode_key FROM library_files f JOIN library_sources s ON s.id = f.source_id
                WHERE f.available = 1
            """)), {(first_series, "1:1"), (first_series, "2:1")})
        first_episode = first.relative_to(owner).as_posix()
        second_episode = second.relative_to(owner).as_posix()
        self.assertEqual(watch.load_history_data()["Clannad"]["episode"], second_episode)
        self.assertEqual(watch.get_episode_watch_status("Clannad", first_episode)["current_seconds"], 30)
        self.assertEqual(watch.get_episode_watch_status("Clannad", second_episode)["current_seconds"], 45)
        with patch.object(routes_pages, "get_episode_cache", return_value={"duration": "", "resolution": ""}), \
             patch.object(routes_pages, "get_season_anilist_info", return_value={}), \
             patch.object(routes_pages, "render_template", side_effect=lambda _, **context: context):
            with self.app.test_request_context("/anime/Clannad?season=Clannad%20After%20Story"):
                detail = routes_pages.anime_detail("Clannad")
            self.assertEqual(detail["seasons"], [{"name": "Clannad", "label": "1"},
                                                 {"name": "Clannad After Story", "label": "2"}])
            self.assertEqual(detail["resume_episode"]["file"], second_episode)
            with self.app.test_request_context(f"/player/Clannad/{first_episode}"):
                player = routes_pages.player("Clannad", first_episode)
            self.assertEqual(player["resume_time"], 30)
        with patch("anibase.web.helpers.is_setup_complete", return_value=True):
            with self.app.test_client().get(f"/stream/Clannad/{second_episode}") as response:
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data, b"video")

    def test_standalone_named_sequel_prevents_ambiguous_progress_remap(self):
        standalone = self.add("Standalone/Clannad After Story/Episode 01.mkv")
        self.add("Watchlist/Clannad/Clannad/Episode 01.mkv")
        self.add("Watchlist/Clannad/Clannad After Story/Episode 01.mkv")
        watch.db_save_episode_watch_status("Clannad After Story", standalone.name, {"current_seconds": 45})
        self.assertEqual(self.scan()["anime_count"], 2)
        self.assertEqual(scanner.find_anime_path("Clannad After Story"), str(standalone.parent))
        self.assertEqual(watch.get_episode_watch_status("Clannad After Story", standalone.name)["current_seconds"], 45)
        self.assertEqual(watch.get_episode_watch_status("Clannad", f"Clannad After Story/{standalone.name}"), {})

    def test_same_named_season_keeps_history_for_existing_loose_episode(self):
        loose = self.add("Clannad/01.mkv")
        nested = self.add("Clannad/Clannad/01.mkv")
        nested.write_bytes(b"different video")
        watch.db_save_watch_history_entry("Clannad", {
            "episode": loose.name, "last_seconds": 23, "duration": 80,
        })
        watch.db_save_episode_watch_status("Clannad", loose.name, {"current_seconds": 23})
        for old_file_present in (True, False):
            if not old_file_present:
                loose.unlink()
            self.assertTrue(self.scan()["ok"])
            self.assertEqual(watch.load_history_data()["Clannad"]["episode"], loose.name)
            self.assertEqual(watch.get_episode_watch_status("Clannad", loose.name)["current_seconds"], 23)
            self.assertEqual(watch.get_episode_watch_status("Clannad", "Clannad/01.mkv"), {})

    def test_folder_io_error_preserves_catalog_fts_and_file_inventory(self):
        video = self.add("Show/01.mkv")
        self.add("Other/01.mkv")
        self.assertTrue(self.scan()["ok"])
        branches = [(str(self.root_dir.resolve()), "Show")]
        real_stat, real_lstat = os.stat, os.lstat

        def fail_for_show(stat_file):
            def read(path, *args, **kwargs):
                if path == str(video.parent):
                    raise OSError(errno.EIO, "I/O error", path)
                return stat_file(path, *args, **kwargs)
            return read

        def assert_index(available):
            names = {"Other", "Show"} if available else {"Other"}
            self.assertEqual(self.db_names(), names)
            self.assertEqual(self.fts_names(), names)
            with db.db_connection() as conn:
                self.assertEqual(conn.execute(
                    "SELECT available FROM library_files WHERE relative_path = 'Show/01.mkv'"
                ).fetchone(), (available,))

        with patch.object(os, "stat", side_effect=fail_for_show(real_stat)), \
             patch.object(os, "lstat", side_effect=fail_for_show(real_lstat)):
            branch_result = scanner.sync_library_branches(branches)
            self.assertFalse(branch_result["ok"])
            self.assertEqual(branch_result["scan_errors"][0]["path"], str(video.parent))
            assert_index(1)
            full_result = self.scan()
            self.assertTrue(full_result["stale_cleanup_skipped"])
            self.assertEqual(full_result["scan_errors"][0]["path"], str(video.parent))
            assert_index(1)

        self.assertTrue(self.scan()["ok"])
        video.unlink()
        video.parent.rmdir()
        self.assertTrue(scanner.sync_library_branches(branches)["ok"])
        assert_index(0)

    def test_last_episode_removed_without_an_observer(self):
        path = self.add("A/AS1/01.mp4")
        self.scan()
        self.assertEqual(self.db_names(), {"AS1"})
        path.unlink()
        self.assertTrue(scanner.sync_anime_to_db("AS1")["ok"])
        self.assertEqual(self.fts_names(), set())
        self.assertIsNone(scanner.find_anime_path("AS1"))

    def test_watchdog_maps_episode_and_season_changes_to_branch(self):
        path = self.add("2026/Action/86/Season 01/1080p/86 - 07.mkv")
        with patch.object(watcher, "queue_anime_sync") as queued:
            watcher.LibraryHandler().process_event(str(path))
            queued.assert_called_once_with(((str(self.root_dir.resolve()), "2026"),))
        with patch.object(scanner, "get_cached_anilist_info", return_value={}):
            self.assertTrue(scanner.sync_anime_to_db("86")["ok"])
        self.assertEqual(self.db_names(), {"86"})
        self.assertEqual(mal._resolve_local_play_target("86", local_status={}), "Season 01/1080p/86 - 07.mkv")
        self.assertEqual(metadata.get_season_metadata_name("86", "Season 01/1080p"), "86 Season 01")
        path.unlink()
        with patch.object(watcher, "queue_anime_sync") as queued:
            watcher.LibraryHandler().process_event(str(path))
            queued.assert_called_once_with(((str(self.root_dir.resolve()), "2026"),))
        scanner.sync_anime_to_db("86")
        self.assertEqual(self.db_names(), set())

    def test_detail_and_stream_agree_on_nested_paths_and_loose_episodes(self):
        self.add("Science Fiction/86/86 - 01.mkv")
        self.add("Science Fiction/86/Season 02/1080p/86.S02E07v2.mkv")
        self.add("Science Fiction/86/Season 10/86.S10E01.mkv")
        self.scan()
        with self.app.test_request_context("/anime/86"), \
             patch.object(routes_pages, "get_cached_anilist_info", return_value={}), \
             patch.object(routes_pages, "get_season_anilist_info", return_value={}), \
             patch.object(routes_pages, "get_episode_cache", return_value={"duration": "", "resolution": ""}), \
             patch.object(routes_pages, "render_template", side_effect=lambda _, **context: context):
            main = routes_pages.anime_detail("86")
            self.assertEqual([s["name"] for s in main["seasons"]], ["", "Season 02/1080p", "Season 10"])
            self.assertEqual(main["episodes"][0]["episode"], 1)
            with self.app.test_request_context("/anime/86?season=Season%2002/1080p"):
                second = routes_pages.anime_detail("86")
            self.assertEqual(second["episodes"][0]["episode"], 7)
            self.assertEqual(second["episodes"][0]["file"], "Season 02/1080p/86.S02E07v2.mkv")
        with patch("anibase.web.helpers.is_setup_complete", return_value=True):
            with self.app.test_client().get("/stream/86/Season%2002/1080p/86.S02E07v2.mkv") as response:
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data, b"video")

    def test_delete_cannot_remove_a_category_even_with_stale_lookup(self):
        target = self.add("Action/86/01.mkv")
        self.add("Action/Demo/02.mkv")
        self.scan()
        with patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="fixture"), \
             patch("anibase.web.routes_api.find_anime_path", return_value=str(target.parent.parent)):
            response = self.app.test_client().post("/api/anime/delete", json={"anime_name": "Action"},
                                                   headers={"X-Action-Token": "fixture"})
            self.assertEqual(response.status_code, 409)
        self.assertTrue(target.is_file())
        self.assertTrue(library_folders.safe_to_delete(str(target.parent)))

    def test_symlinks_are_not_traversed_or_served_through_a_cached_parent(self):
        path = self.add("Action/86/01.mkv")
        outside = Path(self.root) / "outside"
        (outside / "86").mkdir(parents=True)
        (outside / "86" / "01.mkv").write_bytes(b"other")
        try:
            (self.root_dir / "Alias").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("Symbolic links unavailable")
        (path.parent / "02.mkv").symlink_to(outside / "86" / "01.mkv")
        self.scan()
        self.assertEqual(self.db_names(), {"86"})
        self.assertEqual(scanner.find_anime_path("86"), str(path.parent))
        path.parent.parent.rename(self.root_dir / "Old")
        (self.root_dir / "Action").symlink_to(outside, target_is_directory=True)
        self.assertNotEqual(scanner.find_anime_path("86"), str(outside / "86"))
        self.assertIsNone(scanner.find_anime_path("Alias"))


class EpisodeFilenameTests(TestCase):
    def test_fansub_localized_and_season_formats(self):
        for filename, number in {
            "[Group] 86 [07v2] [1080p].mkv": 7,
            "86 - 07 - Spearhead.mkv": 7,
            "86.S02E01v2.1080p.WEB-DL.mkv": 1,
            "[Fansub] Anime - 012v2 [10bit].mkv": 12,
            "Anime - 03 [12345678].mp4": 3,
            "Anime E07.mkv": 7, "Anime EP12v2.mp4": 12, "Anime 第０７話.mkv": 7,
            "Anime #12.mkv": 12, "Anime 01 of 12.mp4": 1, "Anime 2x03.mkv": 3,
            "Anime S01E01 - Special Delivery.mkv": 1, "Anime – 12.5 [1080p].mp4": 12.5,
            "One Piece - 1123 [1080p].mkv": 1123, "Anime 1x09 [1920x1080].mkv": 9,
            "01 - Pilot.mkv": 1, "Anime - 09 Sub Indo.mp4": 9,
            "Anime 07 - Pilot.mkv": 7, "Anime 12 DualSubs 10-bit.mkv": 12,
            Path("Show S01E03 - 2024.mkv"): 3,
        }.items():
            with self.subTest(filename=filename):
                identity = media.parse_episode_identity(filename)
                self.assertEqual((identity["kind"], identity["number"]), ("episode", number))
        self.assertEqual(media.parse_episode_identity("Title S00E03.mkv")["kind"], "special")
        self.assertEqual(media.parse_episode_identity("Title S01E01E02.mkv")["end_number"], 2)
        self.assertLess(media.get_episode_sort_key("Show S01E10.mp4"), media.get_episode_sort_key("Show S02E01.mp4"))

    def test_metadata_is_not_an_episode(self):
        for stem in ("86 - Eighty Six", "Anime - 1080p", "Anime [12345678]", "Anime - 2024-01-09", "Anime (2024)",
                     "Anime Season 2", "Anime [1920x1080]", "Anime [x265] [10bit] [AAC 2.0]"):
            self.assertEqual(media.parse_episode_identity(stem + ".mkv")["kind"], "unknown", stem)
