"""Preset import recovery with a temporary profile and synthetic API responses."""

import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from anibase.desktop import companions, rss_matching, rss_sources, subscriptions
from anibase.desktop import download_configuration as config
from anibase.desktop import import_recovery as recovery
from anibase.integrations import qbittorrent as qb
from tests.test_rss_matching import feed


class ImportRecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.profile = root / "profile"
        self.profile.mkdir()
        self.library = root / "library"
        self.work = root / "work"
        self.folder = self.work / "complete"
        self.folder.mkdir(parents=True)
        show = self.library / "Test Series"
        show.mkdir(parents=True)
        self.source = rss_sources.MANUAL_PRESETS[2]
        self.options = dict(library_path=str(self.library), working_path=str(self.work),
                            rss_source=self.source.key, rss_url=self.source.url)
        self.saved = dict(schema=1, configured=True, matched_rss=True, options=self.options)
        config._write_state(self.profile, self.saved)
        (self.profile / "enabled.json").write_text('{"schema":1,"legal_notice_accepted":true}')
        self.series = dict(id=3, tvdbId=123, path=str(show), seasonFolder=True, seriesType="anime",
                           monitored=True, title="Test Series", seasons=[dict(seasonNumber=4, monitored=True)])
        self.alias = "Test Title Act II Second Season"
        self.link = dict(series_id=3, tvdb_id=123, path=str(show), title="Test Series", season=4,
                         phase="active", keys=["anilist:43"], aliases=[self.alias],
                         since="2026-12-30T00:00:00+00:00")
        subscriptions._save(self.profile, [self.link])
        self.episode = dict(seriesId=3, seasonNumber=4, episodeNumber=2, id=38, monitored=True,
                            hasFile=False, absoluteEpisodeNumber=38, airDateUtc="2026-12-31T00:00:00Z")
        self.parsed = dict(series={"id": 3}, episodes=[{"id": 38}])
        self.matches = {}
        items = rss_matching.read_items(feed("Test Title Act II S2 - 02 (720p)"))
        rss_matching.render(items, [self.link], self.sonarr, resolution="720", matches=self.matches)
        self.digest, = self.matches
        recovery.remember_matches(self.profile, self.source, self.matches)
        self.old = self.folder / self.matches[self.digest]["original"]
        self.new = self.folder / self.matches[self.digest]["canonical"]
        self.old.write_bytes(b"test")
        self.messages = [dict(title=self.old.name, messages=[
            "Episode 1x02 was not found in the grabbed release: " + self.new.name])]
        self.row = dict(seriesId=3, episodeId=38, seasonNumber=4, episodeHasFile=False,
                        status="completed", trackedDownloadState="importPending", trackedDownloadStatus="warning",
                        statusMessages=self.messages, size=4, sizeleft=0, outputPath=str(self.old),
                        downloadId=self.digest.upper(), protocol="torrent", indexer="AniBase RSS",
                        downloadClient="AniBase qBittorrent")
        self.queue = dict(totalRecords=1, records=[self.row])
        self.grab = dict(seriesId=3, episodeId=38, downloadId=self.digest.upper(), eventType="grabbed",
                         date="2026-12-31T00:00:01Z", sourceTitle=self.new.name,
                         data=dict(indexer="AniBase RSS", downloadClientName="AniBase qBittorrent",
                                   torrentInfoHash=self.digest.upper()))
        self.history = dict(totalRecords=1, records=[self.grab])
        self.torrent = dict(hash=self.digest, save_path=str(self.folder), content_path=str(self.old),
                            progress=1, amount_left=0, completed=4, total_size=4, category="anibase", state="stoppedUP")
        self.entry: dict[str, str | int] = dict(name=self.old.name, progress=1, size=4, index=0)
        self.files: list[dict[str, str | int]] = [self.entry]
        self.renames = []
        self.commands = []

    def sonarr(self, path, *, query=None, method="GET", data=None):
        if path == "series":
            return [self.series]
        if path == "episode":
            return [self.episode]
        if path == "parse":
            return self.parsed
        if path == "queue":
            return self.queue
        if path == "history":
            return self.history
        if path == "command":
            self.commands.append((method, data))
            return
        self.fail(path)

    def qbit(self, path, *, fields=None):
        if path == "torrents/info?hashes=" + self.digest:
            return json.dumps([self.torrent])
        if path == "torrents/files?hash=" + self.digest:
            return json.dumps(self.files)
        self.renames.append((path, fields))
        if path == "torrents/renameFile":
            self.old.rename(self.new)
            self.entry["name"] = self.new.name
            self.torrent["content_path"] = str(self.new)

    def run_check(self):
        api = nullcontext((self.qbit, {"save_path": str(self.folder)}))
        connection = self.profile / "sonarr", 18982, "fixture"
        with patch.object(companions, "profile_path", return_value=self.profile), \
                patch.object(companions, "sonarr_connection", return_value=connection), \
                patch.object(companions, "setup_connection", return_value=(*connection, 18981, "pw")), \
                patch.object(config, "load_settings", return_value={"library_paths": [str(self.library)]}), \
                patch.object(recovery, "series_api", return_value=nullcontext(self.sonarr)), \
                patch.object(qb, "_authenticated_api", return_value=api), \
                patch.object(recovery, "app_log") as log:
            recovery.check_pending()
            self.assertNotIn("WARN", [c.args[1] for c in log.call_args_list])

    def test_recovery_accepts_nested_series_inside_selected_library(self):
        folder = self.library / "Onggoing" / "Test Series"
        folder.mkdir(parents=True)
        self.series["path"] = self.link["path"] = str(folder)
        subscriptions._save(self.profile, [self.link])
        self.run_check()
        self.assertEqual(self.new.read_bytes(), b"test")

    def test_recovers_once_after_restart_without_touching_library(self):
        self.run_check()
        self.run_check()
        self.assertEqual(self.renames, [("torrents/renameFile", {
            "hash": self.digest, "oldPath": self.old.name, "newPath": self.new.name})])
        self.assertEqual(self.commands, [("POST", {"name": "RefreshMonitoredDownloads"})])
        self.assertEqual(self.new.read_bytes(), b"test")
        self.assertFalse(list(self.library.rglob("*.mkv")))
        self.assertNotIn("magnet:", (self.profile / recovery._MATCHES).read_text())

    def test_recover_on_second_page_but_not_if_another_page_has_same_hash(self):
        first = [{"id": i, "downloadId": f"{i + 100:040X}"} for i in range(100)]
        second = [{**self.row, "id": 100}]
        original = self.sonarr

        def paged(path, *, query=None, **kwargs):
            if path == "queue":
                page = (query or {}).get("page", 1)
                return {"totalRecords": 101, "page": page, "records": first if page == 1 else second}
            return original(path, query=query, **kwargs)

        with patch.object(self, "sonarr", side_effect=paged):
            with patch.dict(first[0], downloadId=self.digest):
                self.run_check()
            self.assertEqual(self.renames, [])
            self.run_check()
            self.assertEqual(len(self.renames), 1)

    def test_foreign_ambiguous_or_unmonitored_imports_are_untouched(self):
        for target, change in (
            (self.row, {"downloadClient": "another"}), (self.row, {"episodeId": 39}),
            (self.row, {"indexer": "another"}), (self.row, {"statusMessages": []}),
            (self.row, {"outputPath": str(self.library / self.old.name)}),
            (self.row, {"statusMessages": self.messages * 2}),
            (self.row, {"trackedDownloadState": "importBlocked"}),
            (self.messages[0], {"messages": ["Permission denied"]}),
            (self.history, {"totalRecords": 2}), (self.queue, {"totalRecords": 2, "records": [self.row]*2}),
            (self.grab, {"eventType": "downloadFailed"}), (self.grab, {"date": "2026-01-01T00:00:00Z"}),
            (self.grab, {"sourceTitle": "wrong.mkv"}), (self.grab["data"], {"torrentInfoHash": "0"*40}),
            (self.series, {"tvdbId": 456}), (self.series, {"monitored": False}),
            (self.episode, {"hasFile": True}), (self.episode, {"monitored": False}),
            (self.parsed, {"episodes": [{"id": 37}]}),
            (self.torrent, {"category": "custom"}), (self.torrent, {"state": "uploading"}),
            (self.torrent, {"progress": 0.5}), (self.torrent, {"hash": "0"*40}),
            (self.torrent, {"content_path": str(self.library / self.old.name)}),
            (self.entry, {"name": "../test.mkv"}), (self.entry, {"size": 99}),
        ):
            with self.subTest(change=change), patch.dict(target, change):
                self.run_check()
                self.assertEqual(self.renames, [])
        self.assertEqual(self.commands, [])

    def test_no_rename_for_unconfirmed_source_or_subscription(self):
        with patch.object(companions, "_is_enabled", return_value=False):
            self.run_check()
        config._write_state(self.profile, {**self.saved, "options": {"rss_url": self.source.url}})
        self.run_check()
        config._write_state(self.profile, self.saved)
        subscriptions._save(self.profile, [{**self.link, "phase": "inactive"}])
        self.run_check()
        subscriptions._save(self.profile, [self.link])
        (self.profile / recovery._MATCHES).write_text("{}")
        self.run_check()
        self.assertEqual(self.renames, [])

    def test_never_overwrite_a_file_or_touch_multifile_torrent(self):
        self.files.append({"name": "subtitle.srt"})
        self.run_check()
        self.files.pop()
        self.new.write_bytes(b"keep")
        self.run_check()
        self.assertEqual(self.new.read_bytes(), b"keep")
        self.assertEqual(self.old.read_bytes(), b"test")
        self.assertEqual(self.renames, [])

    def test_unrelated_release_or_new_alias_conflict_cannot_force_import(self):
        subscriptions._save(self.profile, [{**self.link, "aliases": ["Other Show"]}])
        self.run_check()
        subscriptions._save(self.profile, [self.link])
        with patch.dict(self.series, alternateTitles=[{"title": self.alias, "seasonNumber": 2}]):
            self.run_check()
        with patch.dict(self.episode, episodeNumber=3):
            self.run_check()
        self.assertEqual(self.renames, [])

    def test_filesystem_guards_reject_hardlinks_bad_sizes_and_case_collisions(self):
        self.old.write_bytes(b"incomplete")
        self.run_check()
        self.old.write_bytes(b"test")
        collision = self.new.with_name(self.new.name.upper())
        collision.write_bytes(b"keep")
        self.run_check()
        self.assertEqual(collision.read_bytes(), b"keep")
        collision.unlink()
        linked = self.library / "keep.mkv"
        linked.hardlink_to(self.old)
        self.run_check()
        self.assertEqual(linked.read_bytes(), b"test")
        self.assertEqual(self.renames, [])

    def test_symlinks_are_never_followed(self):
        other = self.library / "other.mkv"
        self.old.rename(other)
        try:
            self.old.symlink_to(other)
        except OSError:
            self.skipTest("Creating symbolic links is unavailable")
        self.run_check()
        self.assertEqual(self.renames, [])
        self.assertEqual(other.read_bytes(), b"test")

    def test_revalidate_subscription_before_rename(self):
        with patch.object(subscriptions, "_read", side_effect=[[self.link], []]):
            self.run_check()
        self.assertEqual(self.renames, [])

    def test_redirected_season_cannot_receive_a_recovered_download(self):
        series_path = self.link["path"]
        assert isinstance(series_path, str)
        season = Path(series_path) / "Season 04"
        try:
            season.symlink_to(self.work, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Directory symlinks are unavailable")
        self.run_check()
        self.assertEqual(self.renames, [])
        self.assertEqual(self.commands, [])
        self.assertEqual(self.old.read_bytes(), b"test")

    def test_no_write_repeated_after_lost_response(self):
        original = self.qbit

        def lose_response(path, **kwargs):
            result = original(path, **kwargs)
            if path == "torrents/renameFile":
                raise qb.QBittorrentSetupError("Lost response")
            return result

        with patch.object(self, "qbit", side_effect=lose_response):
            self.run_check()
        self.run_check()
        self.assertEqual(len(self.renames), 1)
        self.assertEqual(self.new.read_bytes(), b"test")
        self.assertEqual(self.commands, [("POST", {"name": "RefreshMonitoredDownloads"})])

    def test_unconfirmed_rename_does_not_request_import(self):
        original = self.qbit

        def drop_request(path, **kwargs):
            if path == "torrents/renameFile":
                self.renames.append(path)
                raise qb.QBittorrentSetupError("Request interrupted")
            return original(path, **kwargs)

        with patch.object(self, "qbit", side_effect=drop_request), patch.object(qb.time, "sleep"):
            self.run_check()
        self.assertEqual(len(self.renames), 1)
        self.assertEqual(self.old.read_bytes(), b"test")
        self.assertFalse(self.new.exists())
        self.assertEqual(self.commands, [])

    def test_bounded_match_cache_is_scoped_to_the_preset(self):
        other = rss_sources.MANUAL_PRESETS[0]
        self.assertEqual(recovery._read_matches(self.profile, other), {})
        with patch.object(recovery, "_LIMIT", 2):
            recovery.remember_matches(self.profile, self.source, {"next": {}, "last": {}})
            self.assertEqual(list(recovery._read_matches(self.profile, self.source)), ["next", "last"])
