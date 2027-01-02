import os
import shutil
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
from unittest import skipUnless
from unittest.mock import patch

from anibase import constants, db, scanner, watch, watcher
from anibase.desktop import subscriptions
from anibase.web import create_app, routes_api, routes_pages
from anibase.web.subscription_detail import detail_context
from tests import test_data_sync_b3


class ManagedHomeResumeTests(test_data_sync_b3._IsolatedScannerBase):
    anime = "Managed Show"
    episode = "Season 01/01.mkv"
    legacy_anime = "Legacy Show"
    legacy_episode = "01.mkv"

    def setUp(self):
        super().setUp()
        self.addCleanup(scanner.clear_media_path_cache)
        self.make_anime(self.library_b, f"{self.anime}/Season 01", "01.mkv")
        self.make_anime(self.library_a, self.legacy_anime, self.legacy_episode)
        profile = Path(self.root, "complete")
        profile.mkdir()
        subscriptions._save(profile, [dict(
            keys=["anilist:41"], path=str(Path(self.library_b, self.anime)), title=self.anime,
            phase="active", tvdb_id=42001, series_id=8, season=1, since="2026-01-01T00:00:00Z",
        )])
        self.enterContext(patch.object(subscriptions, "get_user_data_dir", return_value=self.root))
        self.enterContext(patch("anibase.web.helpers.is_setup_complete", return_value=True))
        self.enterContext(patch("anibase.settings.get_action_token", return_value="host-token"))
        self.client = create_app().test_client()
        self.headers = {"X-Action-Token": "host-token"}
        for name, episode in ((self.anime, self.episode), (self.legacy_anime, self.legacy_episode)):
            watch.db_save_watch_history_entry(name, {"episode": episode, "last_seconds": 25, "duration": 80})

    def scan(self, *roots):
        constants.ANIME_PATHS = list(roots)
        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        with db.db_connection() as conn:
            self.file_id = conn.execute(
                "SELECT id FROM library_files WHERE root = ? AND relative_path = ? AND available = 1",
                (str(Path(self.library_b).resolve()), f"{self.anime}/{self.episode}"),
            ).fetchone()[0]

    def save_progress(self, seconds, *, ended=False):
        response = self.client.post(f"/library/file/{self.file_id}/progress", headers=self.headers,
                                    json={"seconds": seconds, "duration": 80, "ended": ended})
        self.assertEqual(response.status_code, 200, response.data)

    def remove_resume(self):
        response = self.client.post("/api/watch-history/remove", headers=self.headers,
                                    json={"file_id": self.file_id})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.json, {"ok": True, "removed": True})

    def assert_home(self, *, indexed, legacy_duplicate):
        with self.client.get("/") as response:
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
        legacy_url = quote(f"/player/{self.anime}/{self.episode}")
        if indexed:
            self.assertIn(f'href="{legacy_url}?file_id={self.file_id}" class="home-resume-link"', html)
        else:
            self.assertNotIn(f'file_id={self.file_id}', html)
        legacy_link = f'href="{legacy_url}" class="home-resume-link"'
        if legacy_duplicate:
            self.assertIn(legacy_link, html)
        else:
            self.assertNotIn(legacy_link, html)
        self.assertIn('href="/player/Legacy%20Show/01.mkv" class="home-resume-link"', html)

    def test_remove_preserves_progress_and_hides_legacy_duplicate_without_import(self):
        self.scan(self.library_a, self.library_b)
        self.assert_home(indexed=False, legacy_duplicate=True)
        self.save_progress(40)
        self.assert_home(indexed=True, legacy_duplicate=False)
        self.remove_resume()
        self.assert_home(indexed=False, legacy_duplicate=False)
        with db.db_connection() as conn:
            self.assertEqual(conn.execute("""
                SELECT current_seconds, continue_watching FROM library_watch_progress WHERE file_id = ?
            """, (self.file_id,)).fetchone(), (40, 0))
        self.assertEqual(watch.load_history_data()[self.anime]["last_seconds"], 25)

    def test_completion_hides_legacy_duplicate_after_import(self):
        self.scan(self.library_a, self.library_b)
        result = scanner.sync_all_library(enrich_metadata=False, import_watch_history=True)
        self.assertEqual(result["imported"], 2)
        self.scan(self.library_a, self.library_b)
        self.save_progress(40)
        self.assert_home(indexed=True, legacy_duplicate=False)
        self.save_progress(80, ended=True)
        self.assert_home(indexed=False, legacy_duplicate=False)

    def test_same_title_and_episode_in_another_root_keeps_legacy_card(self):
        self.make_anime(self.library_a, f"{self.anime}/Season 01", "01.mkv")
        Path(self.library_a, self.anime, self.episode).write_bytes(b"Different physical video")
        self.scan(self.library_a, self.library_b)
        self.assertEqual(Path(scanner.find_media_path(self.anime)), Path(self.library_a, self.anime))
        self.save_progress(40)
        self.assert_home(indexed=True, legacy_duplicate=True)
        self.remove_resume()
        self.assert_home(indexed=False, legacy_duplicate=True)
        self.scan(self.library_b, self.library_a)
        self.assertEqual(Path(scanner.find_media_path(self.anime)), Path(self.library_b, self.anime))
        self.assert_home(indexed=False, legacy_duplicate=False)


@skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg and FFprobe are required for the media fixture")
class ImportedPlaybackTests(test_data_sync_b3._IsolatedScannerBase):
    def test_subscription_play_uses_the_imported_file_across_root_reordering(self):
        anime = "Example Show [42001]"
        relative = Path("Season 01/Example Show - S01E02.mp4")
        older = relative.with_name("Example Show - S01E01.mp4")
        folder = Path(self.library_b, anime)
        video = folder / relative
        shadow = Path(self.library_a, anime) / relative
        for path, color in ((video, "blue"), (shadow, "red")):
            path.parent.mkdir(parents=True)
            subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                            f"color=c={color}:s=64x64:r=10:d=4", "-c:v", "mpeg4", str(path)],
                           check=True, timeout=15, capture_output=True)
            path.with_suffix(".ind.srt").write_text(
                f"1\n00:00:01,000 --> 00:00:02,000\n{color} caption\n", encoding="utf-8")
        shutil.copyfile(video, folder / older)
        link = dict(keys=["anilist:41"], path=str(folder), title="Example Show", phase="active",
                    tvdb_id=42001, series_id=8, season=1, since="2026-01-01T00:00:00Z")
        profile = Path(self.root, "complete")
        profile.mkdir()
        subscriptions._save(profile, [link])
        saved_links = subscriptions._read(profile)

        @contextmanager
        def operation():
            yield profile, {"options": {"library_path": self.library_b}}, (9001, "fixture", profile)

        @contextmanager
        def sonarr_api(*_):
            def call(endpoint, **_kwargs):
                return {
                    "series": [{"id": 8, "tvdbId": 42001, "seriesType": "anime", "seasonFolder": True,
                                "path": str(folder), "monitored": True,
                                "seasons": [{"seasonNumber": 1, "monitored": True}]}],
                    "episode": [{"id": 2, "seriesId": 8, "seasonNumber": 1, "episodeNumber": 2,
                                 "hasFile": True, "episodeFileId": 5, "airDateUtc": "2026-02-01T00:00:00Z"}],
                    "episodefile": [{"id": 5, "seriesId": 8, "seasonNumber": 1, "size": video.stat().st_size,
                                     "relativePath": relative.as_posix(), "dateAdded": "2026-02-02T00:00:00Z"}],
                    "queue": {"records": [], "totalRecords": 0},
                }[endpoint]
            yield call

        with patch.object(constants, "ANIME_PATHS", [self.library_a, self.library_b]), \
             patch.object(subscriptions, "get_user_data_dir", return_value=self.root), \
             patch.object(subscriptions, "subscription_read", operation), \
             patch.object(subscriptions, "series_api", sonarr_api), \
             patch("anibase.web.api.subscription_routes.companion_bundle", return_value=True), \
             patch("anibase.web.api.subscription_routes.configuration_status", return_value={"state": "configured"}), \
             patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="host-token"):
            app = create_app()
            with app.test_request_context(environ_base={"REMOTE_ADDR": "127.0.0.1"}):
                token = detail_context({"title": "Example Show"}, anilist_id=41)
            client = app.test_client()
            headers = {"X-Action-Token": "host-token"}

            def read_import():
                response = client.post("/api/subscriptions/status", headers=headers,
                                       json={"detail": token, "include_import": True})
                self.assertEqual(response.status_code, 200, response.data)
                return response.json["import_status"]

            self.assertEqual(read_import(), {"state": "indexing", "episode": 2})
            expected_url = None
            for roots in ([self.library_b, self.library_a], [self.library_a, self.library_b]):
                constants.ANIME_PATHS = roots
                self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
                result = read_import()
                self.assertEqual(result["state"], "available")
                expected_url = expected_url or result["play_url"]
                self.assertEqual(result["play_url"], expected_url)
            self.assertEqual(Path(scanner.find_anime_path(anime)), shadow.parent.parent)

            query = urlsplit(expected_url).query
            file_id = parse_qs(query)["file_id"][0]
            full_player = client.get(expected_url)
            self.assertEqual(full_player.status_code, 200)
            self.assertIn(b'id="videoPlayerContainer"', full_player.data)
            self.assertIn(b'href="/library/series/', full_player.data)
            self.assertIn(older.name.encode(), full_player.data)
            with client.get(f"/stream/{anime}/{relative.as_posix()}?{query}") as streamed:
                self.assertEqual(streamed.data, video.read_bytes())
                self.assertNotEqual(streamed.data, shadow.read_bytes())
            with client.get(f"/subtitle/{anime}/{relative.as_posix()}?{query}") as subtitle:
                self.assertIn(b"blue caption", subtitle.data)
            tracks = client.get(f"/api/media/{anime}/{relative.as_posix()}/subtitles?{query}").json
            self.assertEqual(tracks["default_track_id"], f"sidecar:{video.with_suffix('.ind.srt').name}")
            sidecar = video.with_suffix(".ind.srt")
            refreshed = sidecar.with_suffix(".part")
            refreshed.write_text("1\n00:00:01,000 --> 00:00:02,000\nnew! caption\n", encoding="utf-8")
            os.utime(refreshed, (1, 1))
            refreshed.replace(sidecar)
            with client.get(f"/subtitle/{anime}/{relative.as_posix()}?{query}") as subtitle:
                self.assertIn(b"new! caption", subtitle.data)
                self.assertNotIn(b"blue caption", subtitle.data)
            self.assertEqual(client.get(f"/stream/{anime}/{older.as_posix()}?{query}").status_code, 404)
            response = client.post(f"/library/file/{file_id}/progress", headers=headers,
                                   json={"seconds": 1.5, "duration": 4})
            self.assertEqual(response.status_code, 200, response.data)
            self.assertIn(b'data-resume-time="1.5"', client.get(expected_url).data)
            self.assertIn(b'data-resume-time="0"', client.get(f"/player/{anime}/{relative.as_posix()}").data)
            with client.get("/") as home:
                self.assertIn(f'data-file-id="{file_id}"'.encode(), home.data)
                self.assertIn(f'file_id={file_id}'.encode(), home.data)
            constants.ANIME_PATHS = [self.library_b, self.library_a]
            self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
            self.assertIn(b'data-resume-time="1.5"', client.get(f"/player/{anime}/{relative.as_posix()}").data)
            self.assertEqual(client.post("/api/watch-history/remove", json={"file_id": file_id}).status_code, 403)
            self.assertTrue(client.post("/api/watch-history/remove", headers=headers, json={"file_id": file_id}).json["ok"])
            self.assertNotIn(f'data-file-id="{file_id}"'.encode(), client.get("/").data)
            self.assertIn(b'data-resume-time="1.5"', client.get(expected_url).data)
            self.assertEqual(subscriptions._read(profile), saved_links)
            stream_url = f"/stream/{anime}/{relative.as_posix()}?{query}"
            if os.name != "nt":
                # Removing the client's copy leaves Sonarr's hardlinked import intact.
                download = Path(self.root) / "download.mp4"
                os.link(video, download)
                download.unlink()
                self.assertEqual(client.get(stream_url, headers={"Range": "bytes=0-15"}).status_code, 206)
                self.assertEqual(read_import()["play_url"], expected_url)
            info = video.stat()
            with video.open("r+b") as handle:
                first = handle.read(1)
                handle.seek(0)
                handle.write(bytes([first[0] ^ 1]))
            os.utime(video, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.assertEqual(subscriptions._indexed_import_id(video, video.stat()), None)
            self.assertEqual(read_import()["state"], "indexing")
            self.assertEqual(client.get(stream_url, headers={"Range": "bytes=0-15"}).status_code, 404)
            self.assertEqual(client.post(f"/library/file/{file_id}/progress", headers=headers,
                                         json={"seconds": 2, "duration": 4}).status_code, 404)
            replacement = video.with_suffix(".part")
            shutil.copyfile(shadow, replacement)
            replacement.replace(video)
            self.assertEqual(client.get(expected_url).status_code, 404)
            self.assertEqual(client.get(stream_url).status_code, 404)
            self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
            new_url = read_import()["play_url"]
            self.assertNotEqual(new_url, expected_url)
            self.assertIn(b'data-resume-time="0"', client.get(new_url).data)

    def test_import_reaches_spotlight_and_player_and_preserves_resume(self):
        base = Path(self.root)
        anime = "Example Show [42001]"
        folder = Path(self.library_a) / anime
        relative = Path("Season 01/Example Show - S01E02.mp4")
        video = folder / relative
        staging = base / "finished.mp4"
        subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                        "color=c=blue:s=64x64:r=10:d=4", "-c:v", "mpeg4", str(staging)],
                       check=True, timeout=15, capture_output=True)
        profile = base / "complete"
        profile.mkdir()
        subscriptions._save(profile, [dict(keys=["anilist:41"], path=str(folder), title="Example Show",
                                           phase="active", tvdb_id=42001, series_id=8, season=1)])
        with patch.object(constants, "LIBRARY_SYNC_DEBOUNCE_SECONDS", 0.05), \
             patch.object(subscriptions, "get_user_data_dir", return_value=str(base)), \
             patch.object(scanner, "get_cached_anilist_info", return_value={}), \
             patch.object(routes_pages, "get_cached_anilist_info", return_value={}), \
             patch.object(routes_api, "trigger_mal_scrobble_if_enabled") as scrobble, \
             patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="host-token"):
            watcher.reconfigure_library_observer(strict=True)
            self.addCleanup(watcher.stop_library_observer)
            video.parent.mkdir(parents=True)
            try:
                os.link(staging, video)
            except OSError:
                shutil.copy2(staging, video)
            deadline = time.monotonic() + 8
            while anime not in self.fts_names() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertEqual(self.fts_names(), {anime})
            client = create_app().test_client()
            player_route = f"/player/{anime}/{relative.as_posix()}"
            stream_route = f"/stream/{anime}/{relative.as_posix()}"
            self.assertEqual(client.get('/api/search/spotlight?q=example').status_code, 200)
            self.assertIn(anime, client.get('/api/search/spotlight?q=example').get_data(as_text=True))
            self.assertEqual(client.get(player_route).status_code, 200)
            with client.get(stream_route, headers={"Range": "bytes=0-15"}) as response:
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.data, staging.read_bytes()[:16])
            with db.db_connection() as conn:
                indexed = conn.execute("""
                    SELECT id FROM library_files WHERE relative_path = ? AND available = 1
                """, ((Path(anime) / relative).as_posix(),)).fetchall()
            self.assertEqual(len(indexed), 1)
            file_id = indexed[0][0]
            self.assertEqual(client.get(f"/library/file/{file_id}").status_code, 200)
            with client.get(f"/library/file/{file_id}/stream", headers={"Range": "bytes=0-15"}) as response:
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.data, staging.read_bytes()[:16])
            self.assertEqual(watch.load_history_data(), {})
            self.assertEqual(watch.load_watch_status(), {})
            scrobble.assert_not_called()

            caption = "1\n00:00:01,000 --> 00:00:02,000\n{}\n"
            english = video.with_suffix(".eng.srt")
            english.write_text(caption.format("A test caption"), encoding="utf-8")
            list_route = f"/api/media/{anime}/{relative.as_posix()}/subtitles"
            self.assertEqual(client.get(list_route).json["default_track_id"], f"sidecar:{english.name}")
            indonesian = video.with_suffix(".ind.srt")
            indonesian.write_text(caption.format("Ini teks uji"), encoding="utf-8")
            self.assertEqual(client.get(list_route).json["default_track_id"], f"sidecar:{indonesian.name}")
            with client.get(f"/subtitle/{anime}/{relative.as_posix()}") as response:
                self.assertIn(b"Ini teks uji", response.data)

            progress = client.post("/update_progress", headers={"X-Action-Token": "host-token"}, json={
                "anime_name": anime, "episode": relative.as_posix(), "episode_num": 2,
                "last_seconds": 1.5, "duration": 4,
            })
            self.assertEqual(progress.status_code, 200, progress.get_data(as_text=True))
            watcher.stop_library_observer()
            self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
            restarted = create_app().test_client()
            self.assertIn('data-resume-time="1.5"', restarted.get(player_route).get_data(as_text=True))
            with db.db_connection() as connection:
                self.assertEqual(connection.execute("SELECT name, episodes FROM anime_library").fetchall(), [(anime, 1)])
            scrobble.assert_not_called()
