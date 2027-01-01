import os
import shutil
import subprocess
import time
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from anibase import constants, db, scanner, watch, watcher
from anibase.desktop import subscriptions
from anibase.web import create_app, routes_api, routes_pages
from tests import test_data_sync_b3


@skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg and FFprobe are required for the media fixture")
class ImportedPlaybackTests(test_data_sync_b3._IsolatedScannerBase):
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
