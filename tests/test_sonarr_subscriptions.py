import copy
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Event
from typing import Any, TypedDict
from unittest.mock import patch

from flask import render_template

from anibase.desktop import (
    companions,
    download_configuration,
    subscription_matching,
    subscriptions,
)
from anibase.integrations import anime_ids
from anibase.integrations.sonarr import SonarrDiagnosticError
from anibase.web import create_app, subscription_detail


class BrowserLaunchOptions(TypedDict, total=False):
    headless: bool
    executable_path: str
    channel: str


def require_object(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise AssertionError(f"Expected an object, got {value!r}")
    return value


def require_episode_rows(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise AssertionError(f"Expected episode rows, got {value!r}")
    return [require_object(row) for row in value]


def source(anilist: int | None = 41, **overrides):
    return {
        "keys": [f"anilist:{anilist}"], "anilist_id": anilist, "mal_id": None,
        "local_name": None, "local_season": None, "local_season_number": None,
        "titles": ["Example Show"], "year": 2027, **overrides,
    }


def candidate(**overrides):
    return {"title": "Example Show", "tvdbId": 42001, "year": 2027,
            "seasons": [{"seasonNumber": number, "monitored": False} for number in (0, 1, 2)],
            "alternateTitles": [], **overrides}


class CatalogTests(unittest.TestCase):
    def test_signed_native_and_alternate_titles_match_with_year_and_unique_identity(self):
        with create_app().test_request_context(environ_base={"REMOTE_ADDR": "127.0.0.1"}):
            token = subscription_detail.detail_context({
                "title_english": "Example Show", "year": 2027, "title_native": "星の探偵",
                "synonyms": ["Star Detective", "Star Detective", None],
            }, anilist_id=41)
        detail = subscription_detail.read_detail(token)
        self.assertEqual(detail["titles"], ["Example Show", "星の探偵", "Star Detective"])
        with patch.object(subscription_matching, "tvdb_candidates", return_value=({(42001, 1)}, False)):
            for name, expected in (("星の探偵", (42001, 1)), ("Star Detective", (42001, 1)),
                                   ("月の探偵", None), ("!!!", None)):
                row = candidate(title="Another Name", alternateTitles=[{"title": name, "seasonNumber": -1}])
                _, found = subscription_matching.find_candidates(lambda *a, **kw: [row], detail)
                self.assertEqual(found, expected)

    def test_scoped_sequel_requires_unambiguous_season_alias(self):
        show = candidate(alternateTitles=[{"title": "Example Show Second Season", "seasonNumber": 2}])
        detail = source(titles=["Example Show S02"])
        with patch.object(subscription_matching, "tvdb_candidates", return_value=({(42001, 2)}, False)):
            def match():
                return subscription_matching.find_candidates(lambda *a, **kw: [show], detail)[1]
            self.assertEqual(match(), (42001, 2))
            detail["titles"].append("Example Show Cour II")
            self.assertIsNone(match())
            detail["titles"].pop()
            show["alternateTitles"].append({"title": "Example Show 2nd Season", "seasonNumber": 1})
            self.assertIsNone(match())
        with patch.object(subscription_matching, "tvdb_candidates", return_value=({(42001, 1)}, False)):
            detail["titles"].append("Example Show")
            _, resolved = subscription_matching.find_candidates(lambda *a, **kw: [candidate()], detail)
            self.assertIsNone(resolved)

    def test_lookup_tries_another_title_without_auto_selecting_a_text_hit(self):
        calls = []

        def search(_path, query):
            calls.append(query["term"])
            return [candidate()] if query["term"] == "Example Show" else []

        detail = source(None, titles=["Missing", "Example Show", "Extra"])
        rows, resolved = subscription_matching.find_candidates(search, detail)
        self.assertEqual(calls, ["Missing", "Example Show"])
        self.assertEqual(len(rows), 1)
        self.assertIsNone(resolved)
        subscription_matching.find_candidates(search, detail, "42001")
        self.assertEqual(calls[-1], "tvdb:42001")

    def test_kometa_never_infers_season_from_missing_or_conflicting_ids(self):
        with patch.object(anime_ids, "_records", return_value=[
            {"anilist_id": 41, "mal_id": "51,52", "tvdb_id": 42001, "tvdb_season": 2},
            {"anilist_id": 41, "mal_id": 60, "tvdb_id": 42002},
        ]):
            rows, conflict = anime_ids.tvdb_candidates(41, 51)
            self.assertEqual(rows, {(42001, 2), (42002, None)})
            self.assertTrue(conflict)

    def test_single_mapping_exact_title_and_year_enables_one_click(self):
        with patch.object(subscription_matching, "tvdb_candidates", return_value=({(42001, 1)}, False)):
            rows, resolved = subscription_matching.find_candidates(lambda *_args, **_kw: [candidate()], source())
            self.assertEqual(resolved, (42001, 1))
            self.assertEqual(rows[0]["suggested_season"], 1)
            for other in (candidate(year=2026), candidate(title="Unrelated Show")):
                _, resolved = subscription_matching.find_candidates(lambda *_args, **_kw: [other], source())
                self.assertIsNone(resolved)

    def test_cour_or_ambiguous_mapping_requires_confirmation(self):
        show = candidate(alternateTitles=[{"title": "Example Show Part 2", "seasonNumber": 2}])
        with patch.object(subscription_matching, "tvdb_candidates", return_value=({(42001, 2)}, False)):
            rows, resolved = subscription_matching.find_candidates(
                lambda *_args, **_kw: [show], source(titles=["Example Show Part 2"]),
            )
        self.assertIsNone(resolved)
        self.assertEqual(rows[0]["suggested_season"], 2)


class SubscriptionFlowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name)
        self.library = self.profile / "library"
        self.working = self.profile / "downloads"
        for path in (self.library, self.working):
            path.mkdir()
        self.config = {"revision": 3, "options": {"library_path": str(self.library), "working_path": str(self.working)},
                       "resources": {"quality_profile_id": 7}}
        self.show: dict[str, Any] | None = None
        self.posts = 0
        self.next_series_id = 8
        self.tags = []
        self.lose_response = False
        self.refresh_pending = False
        self.imported_files = []
        self.queue: list[dict[str, Any]] = []
        self.episodes = [
            {"id": season * 10 + number, "episodeNumber": number, "seriesId": 8,
             "seasonNumber": season, "airDateUtc": date, "monitored": False}
            for season in (0, 1, 2) for number, date in ((1, "2000-01-01T00:00:00Z"), (2, "2099-01-01T00:00:00Z"))
        ]

        @contextmanager
        def operation():
            yield self.profile, self.config, (9001, "fixture", self.profile)

        @contextmanager
        def api(*_):
            yield self.call

        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(subscriptions, "subscription_operation", operation))
        stack.enter_context(patch.object(subscriptions, "subscription_read", operation))
        stack.enter_context(patch.object(subscriptions, "series_api", api))
        stack.enter_context(patch.object(subscriptions, "load_settings", return_value={"library_paths": [str(self.library)]}))

    @property
    def current_show(self) -> dict[str, Any]:
        return require_object(self.show)

    def call(self, endpoint, query=None, method="GET", data=None):
        if endpoint == "tag":
            if method == "POST":
                assert data is not None
                self.tags.append({"id": len(self.tags) + 1, **data})
                return
            return copy.deepcopy(self.tags)
        if endpoint == "series/lookup":
            return [candidate()]
        if endpoint == "series" and method == "GET":
            assert query is not None
            return [copy.deepcopy(self.show)] if self.show and self.show["tvdbId"] == query["tvdbId"] else []
        if endpoint == "series" and method == "POST":
            assert data is not None
            self.posts += 1
            self.assertFalse(data["monitored"])
            self.assertFalse(data["addOptions"]["searchForMissingEpisodes"])
            self.assertFalse(data["addOptions"]["searchForCutoffUnmetEpisodes"])
            self.show = {**data, "id": self.next_series_id,
                         "addOptions": data["addOptions"] if self.refresh_pending else None}
            if self.lose_response:
                raise SonarrDiagnosticError("sonarr_unreachable")
            return
        if self.show and endpoint == f'series/{self.show["id"]}':
            if method == "GET":
                return copy.deepcopy(self.show)
            assert self.show is not None and data is not None
            before = subscriptions._season_flags(self.show)
            after = subscriptions._season_flags(data)
            for row in self.episodes:
                number = row["seasonNumber"]
                if before[number] != after[number]:
                    # Sonarr sets every episode in a season when its season flag changes.
                    self.assertFalse(self.show["monitored"])
                    row["monitored"] = after[number]
            self.show = copy.deepcopy(data)
            return
        if endpoint == "episode":
            assert query is not None
            return [] if self.refresh_pending else [
                copy.deepcopy(row) for row in self.episodes if row["seasonNumber"] == query["seasonNumber"]
            ]
        if endpoint == "episode/monitor":
            assert data is not None
            for row in self.episodes:
                if row["id"] in data["episodeIds"]:
                    row["monitored"] = data["monitored"]
            return
        if endpoint.startswith("episode/"):
            episode_id = int(endpoint.split("/")[-1])
            for row in self.episodes:
                if row["id"] == episode_id:
                    return copy.deepcopy(row)
            raise SonarrDiagnosticError("sonarr_api_error", status_code=404)
        if endpoint == "episodefile":
            return self.imported_files
        if endpoint == "queue":
            assert query is not None
            self.assertEqual(query["seriesIds"], 8)
            return {"records": self.queue, "totalRecords": len(self.queue)}
        self.fail(f"Unexpected Sonarr operation {method} {endpoint}")

    def monitored(self):
        return [row["id"] for row in self.episodes if row["monitored"]]

    def test_duplicate_identity_blocks_monitoring_and_existing_files_are_skipped(self):
        choice = {"revision": 3, "tvdb_id": 42001, "season": 1}
        for duplicate in ({"id": 99}, {"episodeNumber": 3}):
            self.episodes.append({**self.episodes[3], **duplicate})
            with self.assertRaisesRegex(subscriptions.SubscriptionError, "conflicting episode"):
                subscriptions.subscribe(source(), choice)
            self.assertFalse(self.monitored())
            self.episodes.pop()
        self.episodes[3]["hasFile"] = True
        self.assertEqual(subscriptions.subscribe(source(), choice)["state"], "active")
        self.assertEqual(self.monitored(), [])
        self.assertEqual(self.posts, 1)

    def test_conflicting_provider_id_cannot_reuse_saved_subscription(self):
        subscriptions.subscribe(source(keys=["anilist:41", "mal:51"], mal_id=51),
                                {"revision": 3, "tvdb_id": 42001, "season": 1})
        with self.assertRaisesRegex(subscriptions.SubscriptionError, "conflicts"):
            subscriptions.unsubscribe(source(keys=["anilist:41", "mal:52"], mal_id=52))
        self.assertEqual(self.monitored(), [12])

    def test_import_status_requires_a_complete_file_for_the_subscribed_episode(self):
        self.assertEqual(subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})["state"],
                         "active")
        folder = self.library / "Example Show [42001]"
        relative = Path("Season 01/Example Show - S01E02.mkv")
        self.queue = [{"seriesId": 8, "episodeId": 22, "sizeleft": 8}]
        with patch.object(subscriptions, "get_user_data_dir", return_value=self.profile.parent), \
             patch.object(subscriptions, "_read", return_value=subscriptions._read(self.profile)), \
             patch.object(subscriptions, "_indexed_import_id", return_value=None) as indexed:
            def read_status():
                return require_object(subscriptions.status(source(), include_import=True)["import_status"])

            self.assertEqual(read_status(), {"state": "waiting", "next_episode": 2,
                                             "airs_at": "2099-01-01T00:00:00+00:00"})
            with patch.object(subscriptions.rss_bridge, "last_issue", return_value="rate_limited"):
                self.assertEqual(subscriptions.status(source(), include_import=True)["feed_issue"], "rate_limited")
                self.assertNotIn("feed_issue", subscriptions.status(source()))
            with patch.object(subscriptions.rss_bridge, "last_issue", return_value="matching_failed"), \
                 patch.object(subscriptions, "queue_records", side_effect=SonarrDiagnosticError("sonarr_unreachable")):
                result = subscriptions.status(source(), include_import=True)
                self.assertEqual(result["import_status"], {"state": "unavailable"})
                self.assertEqual(result["feed_issue"], "matching_failed")
            with patch.dict(self.episodes[3], monitored=False):
                self.assertEqual(read_status(), {"state": "waiting"})
            self.queue.append({"seriesId": 8, "episodeId": 12, "sizeleft": 8})
            self.assertEqual(read_status(), {"state": "queued", "episode": 2})
            self.queue[-1].update(size=32, status="downloading", title="private", downloadId="hidden")
            self.assertEqual(read_status(), {"state": "downloading", "episode": 2, "progress_percent": 75})
            self.queue[-1]["sizeleft"] = 0
            self.assertEqual(read_status(), {"state": "importing", "episode": 2})
            episode = next(row for row in self.episodes if row["id"] == 12)
            episode.update(hasFile=True, episodeFileId=5)
            self.imported_files = [{"seriesId": 8, "seasonNumber": 1, "id": 5, "size": 5,
                                    "relativePath": relative.as_posix(), "dateAdded": "2099-01-01T00:00:00Z"}]
            (folder / relative.parent).mkdir(parents=True)
            (folder / relative).write_bytes(b"xx")
            self.assertEqual(read_status()["state"], "importing")
            (folder / relative).write_bytes(b"video")
            self.assertEqual(read_status(), {"state": "indexing", "episode": 2})
            indexed.return_value = "a" * 32
            self.assertEqual(read_status(), {"state": "available", "episode": 2,
                                             "file_id": "a" * 32,
                                             "anime_name": folder.name, "episode_path": relative.as_posix()})
            previous = read_status()
            link = subscriptions._read(self.profile)[0]
            with patch.dict(link, since="2000-01-01T00:00:00Z"):
                self.episodes.append({**episode, "id": 13, "episodeNumber": 3, "airDateUtc": "2001-01-01T00:00:00Z",
                                      "monitored": True, "hasFile": False})
                self.assertEqual(read_status(), {"state": "waiting", "aired_episode": 3, "latest_available": previous})
                with patch.object(subscriptions, "queue_records", side_effect=SonarrDiagnosticError("sonarr_unreachable")):
                    self.assertEqual(read_status(), previous)
                self.queue.append({"seriesId": 8, "episodeId": 13, "status": "queued"})
                self.assertEqual(read_status(), {"state": "queued", "episode": 3, "latest_available": previous})
                self.queue.pop()
                self.episodes.pop()
            other = "Season 01/Example Show - S01E03.mkv"
            (folder / other).write_bytes(b"video")
            self.imported_files[0]["relativePath"] = other
            self.assertEqual(read_status()["state"], "importing")
            self.imported_files[0]["relativePath"] = "../Example Show - S01E02.mkv"
            self.assertEqual(read_status()["state"], "importing")

    def test_queue_progress_ignores_invalid_sizes_and_reports_stalled_imports(self):
        for total, remaining in [(0, 2), (8, 9), (8, -1), (8, False), (None, 2), (8, "0"), (float("inf"), 5)]:
            row = {"size": total, "sizeleft": remaining}
            self.assertEqual(subscriptions._queue_status(row, 12), {"episode": 12, "state": "queued"})
        paused = {"size": 128.0, "sizeleft": 1.0, "status": "paused"}
        self.assertEqual(subscriptions._queue_status(paused, 1),
                         {"episode": 1, "state": "paused", "progress_percent": 99})
        self.assertEqual(subscriptions._queue_status({**paused, "sizeleft": 0}, 1),
                         {"episode": 1, "state": "paused"})
        blocked = {"sizeleft": 0, "trackedDownloadState": "importBlocked", "statusMessages": ["private"]}
        self.assertEqual(subscriptions._queue_status(blocked, 1),
                         {"episode": 1, "state": "blocked", "reason": "import_blocked"})

    def test_magnet_metadata_is_not_a_completed_transfer(self):
        row = {"size": 0, "sizeleft": 0, "status": "queued",
               "trackedDownloadState": "downloading", "trackedDownloadStatus": "ok"}
        self.assertEqual(subscriptions._queue_status(row, 2), {"state": "queued", "episode": 2})
        row.update(size=100, sizeleft=80, status="downloading")
        self.assertEqual(subscriptions._queue_status(row, 2),
                         {"state": "downloading", "episode": 2, "progress_percent": 20})
        row.update(sizeleft=0, status="completed", trackedDownloadState="importPending")
        self.assertEqual(subscriptions._queue_status(row, 2), {"state": "importing", "episode": 2})

    def test_queue_distinguishes_waiting_for_peers_from_an_import_warning(self):
        row = {"size": 100, "sizeleft": 98, "status": "warning",
               "trackedDownloadState": "downloading", "trackedDownloadStatus": "ok"}
        self.assertEqual(subscriptions._queue_status(row, 2),
                         {"state": "queued", "episode": 2, "progress_percent": 2, "reason": "transfer_waiting"})
        row.update(status="completed", sizeleft=0, trackedDownloadState="importPending")
        self.assertEqual(subscriptions._queue_status(row, 2), {"state": "importing", "episode": 2})
        for health in ("warning", "error"):
            row.update(trackedDownloadStatus=health, statusMessages=[{"title": "private file name"}])
            self.assertEqual(subscriptions._queue_status(row, 2),
                             {"state": "blocked", "episode": 2, "reason": "import_blocked"})

    def test_download_failure_does_not_expose_private_queue_messages(self):
        row = {"status": "failed", "name": "private", "statusMessages": [{"title": "private file name"}]}
        self.assertEqual(subscriptions._queue_status(row, 2),
                         {"state": "blocked", "episode": 2, "reason": "download_failed"})
        self.assertEqual(subscriptions._queue_status({**row, "status": "downloading", "trackedDownloadStatus": "error"}, 2),
                         {"state": "blocked", "episode": 2, "reason": "download_warning"})

    def test_import_status_after_restart_uses_saved_file_and_link(self):
        folder = self.library / "Show"
        season = folder / "Season 01"
        season.mkdir(parents=True)
        path = season / "Show - S01E01.mkv"
        path.write_bytes(b"video")
        profile = self.profile / "complete"
        profile.mkdir()
        subscriptions._save(profile, [dict(keys=["anilist:41"], path=str(folder), title="Show",
                                           phase="inactive", tvdb_id=42001, series_id=8, season=1)])
        with patch.object(subscriptions, "get_user_data_dir", return_value=str(self.profile)):
            self.assertTrue(subscriptions.uses_managed_subtitles(path))
            self.assertFalse(subscriptions.uses_managed_subtitles(folder / "Season 02" / path.name))

    def test_aliases_saved_only_from_confirmed_provider_context(self):
        choice = {"revision": 3, "tvdb_id": 42001, "season": 1}
        detail = source(titles=["Example Show", "星の探偵", "Star Detective"])
        subscriptions.subscribe(detail, choice)
        self.assertEqual(subscriptions._read(self.profile)[0]["aliases"], detail["titles"])
        subscriptions.subscribe(source(titles=["Other"]), None)
        self.assertEqual(subscriptions._read(self.profile)[0]["aliases"], detail["titles"])

    def test_lost_post_response_is_recovered_with_no_duplicate(self):
        self.refresh_pending = self.lose_response = True
        choice = {"revision": 3, "tvdb_id": 42001, "season": 1}
        self.assertEqual(subscriptions.subscribe(source(), choice)["state"], "adding")
        self.refresh_pending = False
        self.assertEqual(subscriptions.subscribe(source(), None)["state"], "adding")
        self.assertEqual(self.monitored(), [])
        assert self.show is not None
        self.show["addOptions"] = None
        self.assertEqual(subscriptions.subscribe(source(), None)["state"], "active")
        self.assertEqual(subscriptions.subscribe(source(), choice)["state"], "active")
        self.assertEqual(self.posts, 1)
        self.assertEqual(self.monitored(), [12])

    def test_recreating_series_rebinds_every_season_and_preserves_local_files(self):
        for season in (1, 2, 3):
            subscriptions.subscribe(source(season), {"revision": 3, "tvdb_id": 42001, "season": min(season, 2)})
        subscriptions.unsubscribe(source(3))
        old = subscriptions._read(self.profile)
        video = Path(old[0]["path"]) / "Season 01" / "Example Show - S01E01.mkv"
        video.parent.mkdir(parents=True)
        video.write_bytes(b"original video")
        self.show = None
        self.next_series_id = 9
        self.refresh_pending = True
        self.lose_response = True
        for row in self.episodes:
            row.update(id=row["id"] + 100, seriesId=9, monitored=False)
        self.assertEqual(subscriptions.subscribe(source(1), None)["state"], "adding")
        rebound = subscriptions._read(self.profile)
        self.assertEqual([row["series_id"] for row in rebound], [9, 9, 9])
        self.assertEqual([row["since"] for row in rebound], [row["since"] for row in old])
        self.assertEqual([subscriptions.link_reference(row) for row in rebound],
                         [subscriptions.link_reference(row) for row in old])
        self.refresh_pending = False
        self.current_show["addOptions"] = None
        subscriptions.resume_pending()
        self.assertEqual([row["phase"] for row in subscriptions._read(self.profile)], ["active", "active", "inactive"])
        self.assertEqual(self.monitored(), [112, 122])
        self.assertEqual(self.posts, 2)
        self.assertEqual(subscriptions.unsubscribe(source(2))["state"], "inactive")
        self.assertEqual(self.monitored(), [112])
        self.assertEqual(video.read_bytes(), b"original video")

    def test_recovery_does_not_adopt_a_foreign_series_with_the_same_tvdb_and_path(self):
        for season in (1, 2):
            subscriptions.subscribe(source(season), {"revision": 3, "tvdb_id": 42001, "season": season})
        foreign = {**self.current_show, "id": 9, "monitored": False}
        self.show = None
        original = self.call

        def reply(endpoint, **kwargs):
            if endpoint == "series" and kwargs.get("method") == "POST":
                self.show = copy.deepcopy(foreign)
                raise SonarrDiagnosticError("sonarr_setup_timeout")
            return original(endpoint, **kwargs)

        with patch.object(self, "call", side_effect=reply):
            with self.assertRaisesRegex(subscriptions.SubscriptionError, "not created by the AniBase recovery"):
                subscriptions.subscribe(source(1), None)
        pending = subscriptions._read(self.profile)
        subscriptions.resume_pending()
        self.assertEqual(subscriptions._read(self.profile), pending)
        self.assertEqual([row["series_id"] for row in pending], [8, 8])
        self.assertEqual(self.show, foreign)
        self.assertEqual(self.posts, 1)

    def test_pending_recovery_waits_for_tagged_series_and_repairs_references_after_restart(self):
        for season in (1, 2):
            subscriptions.subscribe(source(season), {"revision": 3, "tvdb_id": 42001, "season": season})
        self.show = None
        self.next_series_id = 9
        self.lose_response = True
        for row in self.episodes:
            row.update(id=row["id"] + 100, seriesId=9, monitored=False)
        original = self.call

        def hide_series(endpoint, **kwargs):
            if endpoint == "series" and kwargs.get("method", "GET") == "GET":
                return []
            return original(endpoint, **kwargs)

        with patch.object(self, "call", side_effect=hide_series):
            with self.assertRaises(SonarrDiagnosticError):
                subscriptions.subscribe(source(1), None)
            pending, sibling = subscriptions._read(self.profile)
            self.assertIn("series_recovery_tag", pending)
            self.assertEqual((pending["series_id"], sibling["series_id"]), (8, 8))
            with patch.object(subscriptions, "pending_changes", Event()) as retry:
                retry.set()
                subscriptions.resume_pending()
                self.assertTrue(retry.is_set())

        with patch.object(subscriptions, "pending_changes", Event()):
            subscriptions.resume_pending()
            self.assertFalse(subscriptions.pending_changes.is_set())
        links = subscriptions._read(self.profile)
        self.assertEqual([(row["series_id"], row["phase"]) for row in links], [(9, "active"), (9, "active")])
        self.assertNotIn("series_recovery_tag", links[0])
        self.assertEqual(self.monitored(), [112, 122])
        self.assertEqual(self.posts, 2)

    def test_unsubscribe_during_series_recovery_restores_only_remaining_season(self):
        for season in (1, 2):
            subscriptions.subscribe(source(season), {"revision": 3, "tvdb_id": 42001, "season": season})
        self.show = None
        self.next_series_id = 9
        self.refresh_pending = True
        for row in self.episodes:
            row.update(id=row["id"] + 100, seriesId=9, monitored=False)
        self.assertEqual(subscriptions.subscribe(source(1), None)["state"], "adding")
        self.assertEqual(subscriptions.unsubscribe(source(1))["state"], "removing")
        self.refresh_pending = False
        self.current_show["addOptions"] = None

        subscriptions.resume_pending()

        self.assertEqual([(row["series_id"], row["phase"]) for row in subscriptions._read(self.profile)],
                         [(9, "inactive"), (9, "active")])
        self.assertEqual(self.monitored(), [122])
        self.assertEqual(self.posts, 2)

    def test_other_series_can_save_without_losing_recovery_tag_for_invalid_sibling_folder(self):
        for season in (1, 2):
            subscriptions.subscribe(source(season), {"revision": 3, "tvdb_id": 42001, "season": season})
        self.show = None
        self.next_series_id = 9
        for row in self.episodes:
            row.update(id=row["id"] + 100, seriesId=9, monitored=False)
        original_call = self.call

        def hide_series(endpoint, **kwargs):
            if endpoint == "series" and kwargs.get("method", "GET") == "GET":
                return []
            return original_call(endpoint, **kwargs)

        with patch.object(self, "call", side_effect=hide_series):
            self.assertEqual(subscriptions.subscribe(source(1), None)["state"], "adding")
        recovering, sibling = subscriptions._read(self.profile)
        self.assertIn("series_recovery_tag", recovering)
        other = {**sibling, "keys": ["anilist:99"], "phase": "removing", "series_id": 10,
                 "tvdb_id": 42002, "path": str(self.library / "Other Show")}
        subscriptions._save(self.profile, [recovering, sibling, other])
        other_series = {**self.current_show, "id": 10, "tvdbId": 42002, "path": other["path"], "tags": []}
        validate_destination = subscriptions.valid_destination

        def call(endpoint, **kwargs):
            query = kwargs.get("query") or {}
            if endpoint == "series" and query.get("tvdbId") == 42002:
                return [copy.deepcopy(other_series)]
            if endpoint == "episode" and query.get("seriesId") == 10:
                return []
            return original_call(endpoint, **kwargs)

        def unavailable_sibling(link, library):
            return link["keys"] != sibling["keys"] and validate_destination(link, library)

        with patch.object(self, "call", side_effect=call):
            with patch.object(subscriptions, "valid_destination", side_effect=unavailable_sibling):
                subscriptions.resume_pending()
            saved_recovering, saved_sibling, saved_other = subscriptions._read(self.profile)
            self.assertEqual(saved_other, {**other, "phase": "inactive"})
            self.assertEqual(saved_recovering, recovering)
            self.assertEqual(saved_sibling, sibling)
            self.assertFalse(self.current_show["monitored"])

            # Startup schedules the worker with a fresh event and the same saved profile.
            with patch.object(subscriptions, "pending_changes", Event()) as pending:
                pending.set()
                subscriptions.resume_pending()
                self.assertFalse(pending.is_set())

        settled = subscriptions._read(self.profile)
        self.assertEqual([(row["series_id"], row["phase"]) for row in settled],
                         [(9, "active"), (9, "active"), (10, "inactive")])
        self.assertNotIn("series_recovery_tag", settled[0])
        self.assertTrue(self.current_show["monitored"])
        self.assertEqual(self.monitored(), [112, 122])
        self.assertEqual(self.posts, 2)

    def test_failed_rebind_write_keeps_shared_and_saved_references_unchanged(self):
        for season in (1, 2):
            subscriptions.subscribe(source(season), {"revision": 3, "tvdb_id": 42001, "season": season})
        links = subscriptions._read(self.profile)
        links[0].update(phase="adding", series_recovery_tag="anibase-recovery-fixture",
                        monitoring_episode_ids={"1": [11, 12]})
        subscriptions._save(self.profile, links)
        self.tags = [{"id": 1, "label": links[0]["series_recovery_tag"]}]
        replacement = {**self.current_show, "id": 9, "monitored": False, "tags": [1]}
        expected = copy.deepcopy(links)

        with patch.object(subscriptions, "atomic_write_json_file", side_effect=OSError("Cannot save profile")):
            with self.assertRaises(OSError):
                subscriptions._bind_recovered_series(
                    self.call, self.profile, links, links[0], replacement, self.library, 7,
                )

        self.assertEqual(links, expected)
        self.assertEqual(subscriptions._read(self.profile), expected)

    def test_legacy_pending_recovery_repairs_old_sibling_id_using_saved_owner(self):
        for season in (1, 2):
            subscriptions.subscribe(source(season), {"revision": 3, "tvdb_id": 42001, "season": season})
        links = subscriptions._read(self.profile)
        links[0].update(phase="adding", series_id=9)
        subscriptions._save(self.profile, links)
        self.current_show.update(id=9, monitored=False)
        for row in self.episodes:
            row.update(id=row["id"] + 100, seriesId=9, monitored=row["seasonNumber"] in (1, 2))

        subscriptions.resume_pending()

        self.assertEqual([(row["series_id"], row["phase"]) for row in subscriptions._read(self.profile)],
                         [(9, "active"), (9, "active")])
        self.assertEqual(self.monitored(), [112, 122])
        self.assertEqual(self.posts, 1)

    def test_pending_add_finishes_without_another_browser_request(self):
        self.refresh_pending = True
        choice = {"revision": 3, "tvdb_id": 42001, "season": 1}
        self.assertEqual(subscriptions.subscribe(source(), choice)["state"], "adding")
        before = subscriptions._read(self.profile)[0]
        subscriptions.resume_pending()
        self.assertTrue(subscriptions.pending_changes.is_set())
        self.assertEqual(subscriptions._read(self.profile), [before])
        self.refresh_pending = False
        self.current_show["addOptions"] = None
        subscriptions.resume_pending()
        subscriptions.resume_pending()
        self.assertEqual(subscriptions._read(self.profile), [{**before, "phase": "active"}])
        self.assertFalse(subscriptions.pending_changes.is_set())
        self.assertEqual(self.monitored(), [12])
        self.assertEqual(self.posts, 1)

    def test_pending_change_requires_the_original_owned_series_and_configuration(self):
        self.refresh_pending = True
        subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})
        self.refresh_pending = False
        self.current_show["addOptions"] = None
        original = self.current_show.copy()
        for change in ({"id": 9}, {"qualityProfileId": 42}, {"path": str(self.working)}):
            self.show = {**original, **change}
            subscriptions.resume_pending()
        self.show = None
        subscriptions.resume_pending()
        self.show = original
        self.config["revision"] += 1
        subscriptions.resume_pending()
        self.assertEqual(subscriptions._read(self.profile)[0]["phase"], "adding")
        self.assertEqual(self.monitored(), [])
        self.assertEqual(self.posts, 1)

    def test_invalid_pending_series_does_not_block_other_subscriptions(self):
        self.refresh_pending = True
        subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})
        link = subscriptions._read(self.profile)[0]
        self.refresh_pending = False
        self.current_show["addOptions"] = None
        conflict = {**link, "tvdb_id": 42002, "series_id": 9, "keys": ["anilist:998"]}
        subscriptions._save(self.profile, [conflict, link])
        wrong = {**self.current_show, "tvdbId": 42002, "id": 9, "path": str(self.working)}
        with patch.object(subscriptions, "_existing", side_effect=[wrong, self.show]):
            subscriptions.resume_pending()
        self.assertEqual([row["phase"] for row in subscriptions._read(self.profile)], ["adding", "active"])
        self.assertFalse(subscriptions.pending_changes.is_set())
        self.assertEqual(self.monitored(), [12])

    def test_invalid_pending_cutoff_cannot_change_monitoring(self):
        self.refresh_pending = True
        subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})
        link = subscriptions._read(self.profile)[0]
        self.refresh_pending = False
        self.current_show["addOptions"] = None
        original = copy.deepcopy(self.show)
        for cutoff in (None, "invalid", "2027-01-01T12:00:00"):
            subscriptions._save(self.profile, [{**link, "since": cutoff}])
            subscriptions.resume_pending()
            self.assertEqual(self.show, original)
            self.assertEqual(self.monitored(), [])
            self.assertEqual(subscriptions._read(self.profile)[0]["phase"], "adding")

    def test_pending_remove_preserves_another_season(self):
        for season in (1, 2):
            subscriptions.subscribe(source(season), {"revision": 3, "tvdb_id": 42001, "season": season})
        self.current_show["addOptions"] = {"monitor": "none"}
        self.assertEqual(subscriptions.unsubscribe(source(1))["state"], "removing")
        self.current_show["addOptions"] = None
        subscriptions.resume_pending()
        self.assertEqual([link["phase"] for link in subscriptions._read(self.profile)], ["inactive", "active"])
        self.assertEqual(self.monitored(), [22])

    def test_pending_remove_finishes_when_another_season_returns_no_episodes(self):
        for season in (1, 2):
            subscriptions.subscribe(source(season), {"revision": 3, "tvdb_id": 42001, "season": season})
        original_call = self.call
        saved_sibling = subscriptions._read(self.profile)[1]
        lost_confirmation = False

        def reply(endpoint, **kwargs):
            nonlocal lost_confirmation
            if endpoint == "episode" and kwargs["query"]["seasonNumber"] == 2:
                return []
            if (endpoint == "series/8" and kwargs.get("method", "GET") == "GET"
                    and not subscriptions._season_flags(self.show)[1] and not lost_confirmation):
                lost_confirmation = True
                raise SonarrDiagnosticError("sonarr_setup_timeout")
            return original_call(endpoint, **kwargs)

        self.current_show["addOptions"] = {"monitor": "none"}
        self.assertEqual(subscriptions.unsubscribe(source(1))["state"], "removing")
        self.current_show["addOptions"] = None
        with patch.object(self, "call", side_effect=reply):
            subscriptions.resume_pending()
            self.assertEqual(subscriptions._read(self.profile)[0]["phase"], "removing")
            self.assertTrue(lost_confirmation)
            subscriptions.resume_pending()
        removed, sibling = subscriptions._read(self.profile)
        self.assertEqual(removed["phase"], "inactive")
        self.assertEqual(sibling, saved_sibling)
        self.assertFalse(subscriptions.pending_changes.is_set())
        self.assertTrue(self.current_show["monitored"])
        self.assertEqual(subscriptions._season_flags(self.show), {0: False, 1: False, 2: True})
        self.assertEqual(self.monitored(), [22])
        self.assertEqual(subscriptions.unsubscribe(source(2))["state"], "inactive")
        self.assertEqual(self.monitored(), [])

    def assert_empty_episode_read_leaves_subscription_pending(self, complete_reads):
        self.refresh_pending = True
        subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})
        self.refresh_pending = False
        self.current_show["addOptions"] = None
        original_call = self.call
        episode_reads = 0

        def reply(endpoint, **kwargs):
            nonlocal episode_reads
            if endpoint == "episode":
                episode_reads += 1
                if episode_reads > complete_reads:
                    return []
            return original_call(endpoint, **kwargs)

        with patch.object(self, "call", side_effect=reply):
            subscriptions.resume_pending()
        link, = subscriptions._read(self.profile)
        self.assertEqual(link["phase"], "adding")
        self.assertTrue(link["monitoring_started"])
        self.assertFalse(self.current_show["monitored"])
        self.assertTrue(subscriptions.pending_changes.is_set())

        subscriptions.resume_pending()
        self.assertEqual(subscriptions._read(self.profile)[0]["phase"], "active")
        self.assertTrue(self.current_show["monitored"])
        self.assertEqual(self.monitored(), [12])
        self.assertFalse(subscriptions.pending_changes.is_set())

    def test_empty_episode_read_after_preflight_leaves_subscription_pending(self):
        self.assert_empty_episode_read_leaves_subscription_pending(complete_reads=1)

    def test_empty_episode_confirmation_leaves_subscription_pending(self):
        self.assert_empty_episode_read_leaves_subscription_pending(complete_reads=2)

    def test_retry_releases_deleted_ids_but_keeps_episodes_omitted_from_the_list(self):
        self.refresh_pending = True
        subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})
        self.refresh_pending = False
        self.current_show["addOptions"] = None
        original = self.call
        views = iter(({11, 12}, {12}))
        lookup_error = False

        def reply(endpoint, **kwargs):
            if endpoint == "episode/11" and lookup_error:
                raise SonarrDiagnosticError("sonarr_api_error", status_code=503)
            rows = original(endpoint, **kwargs)
            if endpoint == "episode":
                ids = next(views, {12})
                return [row for row in require_episode_rows(rows) if row["id"] in ids]
            return rows

        with patch.object(self, "call", side_effect=reply):
            subscriptions.resume_pending()
            subscriptions.resume_pending()
            self.assertEqual(subscriptions._read(self.profile)[0]["phase"], "adding")
            self.assertFalse(self.current_show["monitored"])
            self.episodes = [row for row in self.episodes if row["id"] != 11]
            lookup_error = True
            subscriptions.resume_pending()
            self.assertEqual(subscriptions._read(self.profile)[0]["phase"], "adding")
            self.assertFalse(self.current_show["monitored"])
            lookup_error = False
            subscriptions.resume_pending()

        self.assertEqual(subscriptions._read(self.profile)[0]["phase"], "active")
        self.assertEqual(self.monitored(), [12])
        self.assertEqual(self.posts, 1)

    def test_unsubscribe_releases_deleted_episode_ids_and_preserves_other_season(self):
        for season in (1, 2):
            subscriptions.subscribe(source(season), {"revision": 3, "tvdb_id": 42001, "season": season})
        original = self.call

        def interrupted(endpoint, **kwargs):
            if endpoint == "series/8" and kwargs.get("method") == "PUT":
                raise SonarrDiagnosticError("sonarr_setup_timeout")
            return original(endpoint, **kwargs)

        with patch.object(self, "call", side_effect=interrupted):
            with self.assertRaises(SonarrDiagnosticError):
                subscriptions.unsubscribe(source(1))
        self.episodes = [row for row in self.episodes if row["seasonNumber"] != 1]
        subscriptions.resume_pending()

        removed, sibling = subscriptions._read(self.profile)
        self.assertEqual((removed["phase"], sibling["phase"]), ("inactive", "active"))
        self.assertNotIn("monitoring_episode_ids", removed)
        self.assertTrue(self.current_show["monitored"])
        self.assertEqual(self.monitored(), [22])

    def test_repeated_partial_episode_reads_stay_pending_across_restart(self):
        self.refresh_pending = True
        subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})
        self.refresh_pending = False
        self.current_show["addOptions"] = None
        original_call = self.call
        episode_views = iter(({11, 12}, {12}))
        visible = {12}

        def reply(endpoint, **kwargs):
            result = original_call(endpoint, **kwargs)
            if endpoint == "episode":
                ids = next(episode_views, visible)
                return [row for row in require_episode_rows(result) if row["id"] in ids]
            return result

        def assert_pending():
            link, = subscriptions._read(self.profile)
            self.assertEqual(link["phase"], "adding")
            self.assertEqual(link["series_id"], 8)
            self.assertFalse(self.current_show["monitored"])
            self.assertTrue(subscriptions.pending_changes.is_set())
            self.assertEqual(self.posts, 1)

        def run_pending_job(group, key, limit, job):
            if group == "subscriptions":
                job()

        with patch.object(self, "call", side_effect=reply):
            subscriptions.resume_pending()
            assert_pending()
            self.assertEqual(subscriptions._read(self.profile)[0]["monitoring_episode_ids"], {"1": [11, 12]})
            with patch.object(subscriptions, "pending_changes", Event()), \
                 patch.object(companions, "_STOP", spec=Event) as stop, \
                 patch.object(companions, "start", return_value=True), \
                 patch("anibase.background.start_background_job", side_effect=run_pending_job) as start_job:
                stop.wait.side_effect = [False, True]
                stop.is_set.return_value = False
                companions._monitor()
                self.assertIn("subscriptions", [call.args[0] for call in start_job.call_args_list])
                assert_pending()
                subscriptions.resume_pending()
                assert_pending()
                visible = set()
                subscriptions.resume_pending()
                assert_pending()
                visible = {11, 12}
                subscriptions.resume_pending()
                self.assertFalse(subscriptions.pending_changes.is_set())

        link, = subscriptions._read(self.profile)
        self.assertEqual(link["phase"], "active")
        self.assertEqual(link["series_id"], 8)
        self.assertNotIn("monitoring_episode_ids", link)
        self.assertTrue(self.current_show["monitored"])
        self.assertEqual(self.monitored(), [12])
        self.assertEqual(self.posts, 1)

    def test_retry_keeps_episode_first_seen_in_monitoring_confirmation(self):
        self.refresh_pending = True
        subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})
        self.refresh_pending = False
        self.current_show["addOptions"] = None
        original_call = self.call
        episode_reads = 0
        hide_new_episode = False

        def reply(endpoint, **kwargs):
            nonlocal episode_reads
            if endpoint == "episode":
                episode_reads += 1
                if episode_reads == 3:
                    self.episodes.append(dict(self.episodes[2], id=13, episodeNumber=3, monitored=True))
                rows = original_call(endpoint, **kwargs)
                return [row for row in require_episode_rows(rows) if row["id"] != 13] if hide_new_episode else rows
            if endpoint == "episode/monitor" and 13 in kwargs["data"]["episodeIds"] and episode_reads == 3:
                raise SonarrDiagnosticError("sonarr_setup_timeout")
            return original_call(endpoint, **kwargs)

        with patch.object(self, "call", side_effect=reply):
            subscriptions.resume_pending()
            link, = subscriptions._read(self.profile)
            self.assertEqual(link["phase"], "adding")
            self.assertEqual(link["monitoring_episode_ids"], {"1": [11, 12, 13]})
            hide_new_episode = True
            subscriptions.resume_pending()
            self.assertEqual(subscriptions._read(self.profile)[0], link)
            self.assertFalse(self.current_show["monitored"])
            hide_new_episode = False
            subscriptions.resume_pending()

        self.assertEqual(subscriptions._read(self.profile)[0]["phase"], "active")
        self.assertEqual(self.monitored(), [12])
        self.assertEqual(self.posts, 1)

    def test_retry_monitoring_keeps_original_cutoff_and_episodes_that_aired(self):
        subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})
        link, = subscriptions._read(self.profile)
        link["since"] = "2005-01-01T00:00:00+00:00"
        subscriptions._save(self.profile, [link])
        self.episodes[3].update(airDateUtc="2010-01-01T00:00:00Z", monitored=False)
        self.current_show["monitored"] = False

        self.assertEqual(subscriptions.subscribe(source(), None)["state"], "active")
        self.assertEqual(subscriptions._read(self.profile), [link])
        self.assertEqual(self.monitored(), [12])
        self.assertEqual(self.posts, 1)

    def test_interrupted_monitoring_recovers_after_rss_revision_change(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                if legacy:
                    subscriptions.unsubscribe(source(2))
                else:
                    subscriptions.subscribe(source(1), {"revision": 3, "tvdb_id": 42001, "season": 1})
                original_call = self.call

                def interrupted(endpoint, **kwargs):
                    if endpoint == "episode/monitor":
                        raise SonarrDiagnosticError("sonarr_setup_timeout")
                    return original_call(endpoint, **kwargs)

                revision = self.config["revision"]
                with patch.object(self, "call", side_effect=interrupted), self.assertRaises(SonarrDiagnosticError):
                    subscriptions.subscribe(source(2), {"revision": revision, "tvdb_id": 42001, "season": 2})
                self.assertFalse(self.current_show["monitored"])
                links = subscriptions._read(self.profile)
                self.assertTrue(links[1]["monitoring_started"])
                if legacy:
                    links[1].pop("monitoring_started")
                    links[1].pop("monitoring_episode_ids")
                    subscriptions._save(self.profile, links)
                self.config["revision"] += 1
                with patch.dict(self.show, qualityProfileId=99):
                    subscriptions.resume_pending()
                    self.assertFalse(self.current_show["monitored"])
                    self.assertEqual(subscriptions._read(self.profile), links)
                subscriptions.resume_pending()
                subscriptions.resume_pending()

                self.assertTrue(self.current_show["monitored"])
                self.assertEqual(self.monitored(), [12, 22])
                settled = subscriptions._read(self.profile)
                self.assertEqual([row["phase"] for row in settled], ["active", "active"])
                self.assertNotIn("monitoring_started", settled[1])
                self.assertEqual(settled[0], links[0])
                self.assertEqual(self.posts, 1)

    def test_monitoring_worker_retries_an_unconfirmed_write(self):
        self.refresh_pending = True
        subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})
        self.refresh_pending = False
        self.current_show["addOptions"] = None
        original_call = self.call

        def drop_episode_updates(endpoint, **kwargs):
            if endpoint != "episode/monitor":
                return original_call(endpoint, **kwargs)

        with patch.object(self, "call", side_effect=drop_episode_updates):
            subscriptions.resume_pending()
        self.assertTrue(subscriptions.pending_changes.is_set())
        self.assertFalse(self.current_show["monitored"])
        subscriptions.resume_pending()
        self.assertEqual(self.monitored(), [12])
        self.assertTrue(self.current_show["monitored"])
        self.assertFalse(subscriptions.pending_changes.is_set())

    def test_queue_order_cannot_hide_a_newer_episode(self):
        subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})
        link = subscriptions._read(self.profile)[0]
        self.episodes.append({**self.episodes[3], "episodeNumber": 3, "id": 13})
        self.queue = [{"seriesId": 8, "episodeId": 12, "status": "queued"},
                      {"seriesId": 8, "episodeId": 13, "status": "downloading", "size": 40, "sizeleft": 20}]
        for _ in range(2):
            self.assertEqual(subscriptions._import_status(self.call, link, 8, self.library),
                             {"state": "downloading", "episode": 3, "progress_percent": 50})
            self.queue.reverse()

    def test_older_blocked_import_stays_visible_alongside_progress_and_playback(self):
        subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})
        link, = subscriptions._read(self.profile)
        self.episodes.extend([
            {**self.episodes[3], "id": 13, "episodeNumber": 3, "hasFile": True, "episodeFileId": 5},
            {**self.episodes[3], "id": 14, "episodeNumber": 4},
        ])
        path = Path(link["path"]) / "Season 01" / "Example Show - S01E03.mkv"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"video")
        self.imported_files = [dict(id=5, seriesId=8, seasonNumber=1, size=5,
                                    dateAdded="2099-01-01T00:00:00Z",
                                    relativePath=path.relative_to(link["path"]).as_posix())]
        blocked_row = {"seriesId": 8, "episodeId": 12, "trackedDownloadState": "importBlocked"}
        self.queue = [blocked_row, {**blocked_row, "episodeId": 13}]
        warning = {"state": "blocked", "episode": 2, "reason": "import_blocked"}
        with patch.object(subscriptions, "_indexed_import_id", return_value="verified"):
            result = subscriptions._import_status(self.call, link, 8, self.library)
            available = result.pop("latest_available")
            self.assertEqual(available["episode"], 3)
            self.assertEqual(result, warning)
            # The same episode can have a stalled grab and a working replacement.
            self.queue.extend([
                {**blocked_row, "episodeId": 14},
                {"seriesId": 8, "episodeId": 14, "status": "downloading", "size": 40, "sizeleft": 10},
            ])
            for _ in range(2):
                self.assertEqual(subscriptions._import_status(self.call, link, 8, self.library), {
                    "state": "downloading", "episode": 4, "progress_percent": 75,
                    "queue_warning": warning, "latest_available": available,
                })
                self.queue.reverse()
            self.queue = [{**blocked_row, "episodeId": 13}]
            self.assertEqual(subscriptions._import_status(self.call, link, 8, self.library), available)

    def test_legacy_library_mismatch_can_be_restored_or_unsubscribed(self):
        subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})
        links = subscriptions._read(self.profile)
        reference = subscriptions.saved_action_reference(links[0])
        other = self.profile / "Other"
        other.mkdir()
        with patch.object(subscriptions.companions, "profile_path", return_value=self.profile):
            with patch.dict(self.config["options"], library_path=str(other)):
                status = subscriptions.saved_status(reference)
                self.assertEqual(status["import_status"], {"state": "library_mismatch"})
            import_status = require_object(subscriptions.saved_status(reference)["import_status"])
            self.assertEqual(import_status["next_episode"], 2)
            self.assertEqual(subscriptions._read(self.profile), links)
            with patch.dict(self.config["options"], library_path=str(other)):
                self.assertEqual(subscriptions.unsubscribe_saved(reference)["state"], "inactive")
            self.assertFalse(self.current_show["monitored"])

    def test_unsubscribe_preserves_other_links_and_resubscribe_skips_backlog(self):
        first, part, second = source(41), source(42), source(43)
        for link, season in ((first, 1), (part, 1), (second, 2)):
            subscriptions.subscribe(link, {"revision": 3, "tvdb_id": 42001, "season": season})
        self.assertTrue(subscriptions.unsubscribe(first)["same_season"])
        self.assertEqual(self.monitored(), [12, 22])
        self.assertTrue(subscriptions.unsubscribe(part)["also_monitored"])
        self.assertEqual(self.monitored(), [22])
        self.assertFalse(subscriptions.unsubscribe(second)["also_monitored"])
        assert self.show is not None
        self.assertFalse(self.show["monitored"])
        self.episodes[3]["airDateUtc"] = "2001-01-01T00:00:00Z"
        self.episodes.append({**self.episodes[3], "id": 13, "episodeNumber": 3, "airDateUtc": "2099-01-02T00:00:00Z"})
        self.assertEqual(subscriptions.subscribe(first, None)["state"], "active")
        self.assertEqual(subscriptions.subscribe(first, None)["state"], "active")
        self.assertTrue(self.show["monitored"])
        self.assertEqual(self.monitored(), [13])
        self.assertEqual(subscriptions._read(self.profile)[0]["series_id"], 8)
        self.assertEqual(self.posts, 1)

    def test_confirmed_season_replacement_keeps_old_files_and_recovers_original_mapping(self):
        page, sibling = source(41), source(42)
        first = {"revision": 3, "tvdb_id": 42001, "season": 1}
        second = {**first, "season": 2}
        subscriptions.subscribe(page, first)
        subscriptions.subscribe(sibling, first)
        with self.assertRaisesRegex(subscriptions.SubscriptionError, "Unsubscribe"):
            subscriptions.subscribe(page, second)
        old, other = subscriptions._read(self.profile)
        path = Path(old["path"]) / "Season 01" / "Example Show - S01E01.mkv"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"keep")

        subscriptions.unsubscribe(page)
        with self.assertRaisesRegex(subscriptions.SubscriptionError, "verify"):
            subscriptions.subscribe(page, {**second, "season": 99})
        self.assertEqual(subscriptions.lookup(page)["saved"]["season"], 1)
        self.assertEqual(subscriptions.subscribe(page, second)["season"], 2)
        self.assertEqual(subscriptions.lookup(page)["saved"]["season"], 2)
        self.assertEqual(self.monitored(), [12, 22])
        self.assertEqual(subscriptions._read(self.profile)[:2], [
            {**old, "phase": "inactive", "superseded": True}, other,
        ])

        subscriptions.unsubscribe(page)
        self.assertEqual(subscriptions.subscribe(page, first)["season"], 1)
        self.assertEqual(subscriptions.lookup(page)["saved"]["season"], 1)
        self.assertEqual(self.monitored(), [12])
        self.assertEqual(self.posts, 1)
        self.assertEqual(path.read_bytes(), b"keep")

    def test_subscribe_can_replace_an_inactive_tvdb_mapping(self):
        page, sibling = source(41), source(42)
        choice = {"revision": 3, "tvdb_id": 42001, "season": 1}
        subscriptions.subscribe(sibling, choice)
        owner, = subscriptions._read(self.profile)
        previous = {**owner, "tvdb_id": 42002, "series_id": 9, "keys": page["keys"],
                    "path": str(self.library / "Previous Show"), "phase": "inactive"}
        subscriptions._save(self.profile, [owner, previous])
        old_reference = subscriptions.saved_action_reference(previous)

        self.assertEqual(subscriptions.subscribe(page, choice)["tvdb_id"], 42001)
        self.assertEqual(subscriptions.lookup(page)["saved"]["tvdb_id"], 42001)
        current_owner, retired, replacement = subscriptions._read(self.profile)
        self.assertEqual(current_owner, owner)
        self.assertEqual(retired, {**previous, "superseded": True})
        self.assertEqual(replacement["series_id"], owner["series_id"])
        with self.assertRaises(subscriptions.StaleSavedSubscription):
            subscriptions.unsubscribe_saved(old_reference)
        self.assertEqual(self.monitored(), [12])
        self.assertEqual(self.posts, 1)

    def test_settings_manages_the_exact_saved_subscription_and_rejects_stale_choices(self):
        choice = {"revision": 3, "tvdb_id": 42001, "season": 1}
        subscriptions.subscribe(source(41), choice)
        subscriptions.subscribe(source(42), choice)
        app = create_app()
        headers = {"X-Action-Token": "host-token"}
        with patch.object(subscriptions.companions, "profile_path", return_value=self.profile), \
             patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="host-token"), \
             patch("anibase.web.api.subscription_routes.companion_bundle", return_value=Path(".")), \
             patch("anibase.web.api.subscription_routes.configuration_status", return_value={"state": "configured"}):
            client = app.test_client()
            route = "/api/subscriptions/list"
            self.assertEqual(client.post(route, json={}).status_code, 403)
            self.assertEqual(client.post(route, json={}, headers=headers,
                                         environ_overrides={"REMOTE_ADDR": "192.168.0.10"}).status_code, 403)
            rows = require_object(client.post(route, json={}, headers=headers).json)["subscriptions"]
            self.assertEqual([row["detail_url"] for row in rows], ["/anime/external/41", "/anime/external/42"])
            self.assertNotIn(str(self.library), json.dumps(rows))
            first = {"subscription": rows[0]["subscription"]}
            response = client.post("/api/subscriptions/status", json=first, headers=headers)
            self.assertEqual(require_object(response.json)["state"], "active")
            stop_url = "/api/subscriptions/unsubscribe"
            self.assertEqual(client.post(stop_url, json={"subscription": "bad"}, headers=headers).status_code, 400)
            self.assertTrue(require_object(client.post(stop_url, json=first, headers=headers).json)["same_season"])
            self.assertEqual(self.monitored(), [12])
            remaining = require_object(client.post(route, json={}, headers=headers).json)["subscriptions"]
            self.assertEqual([row["detail_url"] for row in remaining], ["/anime/external/42"])
            self.assertEqual(require_object(client.post(stop_url, json=first, headers=headers).json)["error"], "stale_saved_subscription")
            subscriptions.subscribe(source(41), None)
            self.assertEqual(client.post(stop_url, json=first, headers=headers).status_code, 409)
            self.assertEqual([row["phase"] for row in subscriptions._read(self.profile)], ["active", "active"])

    def test_settings_retry_uses_signed_season_and_current_phase(self):
        subscriptions.subscribe(source(41), {"revision": 3, "tvdb_id": 42001, "season": 1})
        self.current_show["addOptions"] = {"monitor": "none"}
        self.assertEqual(
            subscriptions.subscribe(source(42), {"revision": 3, "tvdb_id": 42001, "season": 2})["state"], "adding",
        )
        app = create_app()
        headers = {"X-Action-Token": "host-token"}
        with patch.object(subscriptions.companions, "profile_path", return_value=self.profile), \
             patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="host-token"), \
             patch("anibase.web.api.subscription_routes.companion_bundle", return_value=Path(".")), \
             patch("anibase.web.api.subscription_routes.configuration_status", return_value={"state": "configured"}):
            client = app.test_client()
            rows = require_object(client.post("/api/subscriptions/list", json={}, headers=headers).json)["subscriptions"]
            by_season = {row["season"]: row for row in rows}
            self.assertEqual(by_season[2]["phase"], "adding")
            payload = {"subscription": by_season[2]["subscription"]}
            retry = "/api/subscriptions/subscribe"
            self.assertEqual(client.post(retry, json=payload).status_code, 403)
            self.assertEqual(client.post(retry, json=payload, headers=headers,
                                         environ_overrides={"REMOTE_ADDR": "192.168.0.10"}).status_code, 403)
            self.assertEqual(client.post(retry, json={**payload, "season": 1}, headers=headers).status_code, 400)
            self.current_show["addOptions"] = None
            result = client.post(retry, json=payload, headers=headers)
            self.assertEqual(result.status_code, 200, result.json)
            result_body = require_object(result.json)
            self.assertEqual((result_body["season"], result_body["phase"]), (2, "active"))
            renewed = subscription_detail.read_saved_subscription(result_body["subscription"])
            self.assertEqual(renewed["phase"], "active")
            self.assertEqual(renewed["keys"], ["anilist:42"])
            self.assertEqual(self.monitored(), [12, 22])
            self.assertEqual(self.posts, 1)

            with patch.object(subscriptions, "series_api") as sonarr:
                for operation in ("subscribe", "unsubscribe"):
                    stale = client.post(f"/api/subscriptions/{operation}", json=payload, headers=headers)
                    self.assertEqual((stale.status_code, require_object(stale.json)["error"]), (409, "stale_saved_subscription"))
                sonarr.assert_not_called()

            checked = client.post("/api/subscriptions/status", json=payload, headers=headers)
            checked_body = require_object(checked.json)
            self.assertEqual((checked_body["state"], checked_body["phase"]), ("active", "active"))

    def test_settings_status_distinguishes_replaced_link_from_sonarr_failure(self):
        choice = {"revision": 3, "tvdb_id": 42001, "season": 1}
        subscriptions.subscribe(source(), choice)
        old, = subscriptions._read(self.profile)
        payload = {"subscription": subscription_detail.sign_saved_subscription(
            subscriptions.saved_action_reference(old),
        )}
        headers = {"X-Action-Token": "host-token"}
        with patch.object(subscriptions.companions, "profile_path", return_value=self.profile), \
             patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="host-token"), \
             patch("anibase.web.api.subscription_routes.companion_bundle", return_value=Path(".")), \
             patch("anibase.web.api.subscription_routes.configuration_status", return_value={"state": "configured"}):
            client = create_app().test_client()
            status = "/api/subscriptions/status"
            with patch.object(subscriptions, "series_api", side_effect=SonarrDiagnosticError("sonarr_unreachable")):
                unavailable = client.post(status, json=payload, headers=headers)
            self.assertEqual((unavailable.status_code, require_object(unavailable.json)["error"]), (503, "sonarr_unreachable"))

            subscriptions.unsubscribe(source())
            subscriptions.subscribe(source(), {**choice, "season": 2})
            with patch.object(subscriptions, "series_api") as sonarr:
                for operation in ("status", "subscribe", "unsubscribe"):
                    stale = client.post(f"/api/subscriptions/{operation}", json=payload, headers=headers)
                    self.assertEqual((stale.status_code, require_object(stale.json)["error"]), (409, "stale_saved_subscription"))
                sonarr.assert_not_called()
            rows = require_object(client.post("/api/subscriptions/list", json={}, headers=headers).json)["subscriptions"]
            self.assertEqual([(row["season"], row["phase"]) for row in rows], [(2, "active")])
            self.assertEqual(self.monitored(), [22])

    def test_settings_retry_unsubscribe_requires_current_removing_token(self):
        subscriptions.subscribe(source(), {"revision": 3, "tvdb_id": 42001, "season": 1})
        self.current_show["addOptions"] = {"monitor": "none"}
        headers = {"X-Action-Token": "host-token"}
        with patch.object(subscriptions.companions, "profile_path", return_value=self.profile), \
             patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="host-token"), \
             patch("anibase.web.api.subscription_routes.companion_bundle", return_value=Path(".")), \
             patch("anibase.web.api.subscription_routes.configuration_status", return_value={"state": "configured"}):
            client = create_app().test_client()
            (row,) = require_object(client.post("/api/subscriptions/list", json={}, headers=headers).json)["subscriptions"]
            old = {"subscription": row["subscription"]}
            stop = "/api/subscriptions/unsubscribe"
            first = client.post(stop, json=old, headers=headers)
            self.assertEqual((first.status_code, require_object(first.json)["phase"]), (200, "removing"))
            self.current_show["addOptions"] = None
            late = client.post(stop, json=old, headers=headers)
            self.assertEqual((late.status_code, require_object(late.json)["error"]), (409, "stale_saved_subscription"))
            self.assertEqual(self.monitored(), [12])
            with patch.object(subscriptions, "subscription_read", download_configuration.subscription_read), \
                 patch.object(download_configuration, "_SUBSCRIPTION_ACTIVE", True):
                busy = client.post("/api/subscriptions/status", json=old, headers=headers)
            self.assertEqual((busy.status_code, require_object(busy.json)["error"]), (409, "subscription_read_busy"))
            checked = client.post("/api/subscriptions/status", json=old, headers=headers)
            checked_body = require_object(checked.json)
            self.assertEqual(checked_body["phase"], "removing")
            fresh = {"subscription": checked_body["subscription"]}
            self.assertEqual(require_object(client.post(stop, json=fresh, headers=headers).json)["phase"], "inactive")
            self.assertEqual(self.monitored(), [])

    def test_settings_list_is_paginated_and_available_while_paused(self):
        subscriptions._save(self.profile, [
            {"keys": [f"anilist:{number}"], "title": f"Anime {number:02d}", "tvdb_id": number, "season": 1,
             "path": str(self.library / str(number)), "phase": "active" if number < 32 else "inactive"}
            for number in range(1, 33)
        ])
        with patch.object(subscriptions.companions, "profile_path", return_value=self.profile), \
             patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="host-token"), \
             patch("anibase.web.api.subscription_routes.configuration_status", return_value={"state": "paused"}):
            client = create_app().test_client()
            route = "/api/subscriptions/list"
            headers = {"X-Action-Token": "host-token"}
            first = require_object(client.post(route, json={}, headers=headers).json)
            self.assertEqual(first["setup_state"], "paused")
            self.assertEqual(len(first["subscriptions"]), 30)
            second = require_object(client.post(route, json={"page": first["next_page"]}, headers=headers).json)
            self.assertIsNone(second["next_page"])
            self.assertEqual([row["title"] for row in second["subscriptions"]], ["Anime 31"])
            self.assertEqual(client.post(route, json={"page": True}, headers=headers).status_code, 400)

    def test_nested_local_series_keeps_loose_episodes_and_tracks_new_season(self):
        folder = self.library / "Onggoing" / "Example Show"
        folder.mkdir(parents=True)
        old = folder / "[Group] Example Show - 01 [1080p].mkv"
        old.write_bytes(b"existing")
        identity = source(local_name=folder.name)
        choice = {"revision": 3, "tvdb_id": 42001, "season": 1}
        with patch.object(subscriptions, "find_anime_path", return_value=str(folder)):
            self.assertEqual(subscriptions.subscribe(identity, choice)["state"], "active")
        self.assertEqual(self.current_show["path"], str(folder))
        self.assertTrue(self.current_show["seasonFolder"])
        self.assertFalse((self.library / folder.name).exists())
        link, = subscriptions.active_in_library(self.profile, self.library)
        self.assertEqual(subscriptions._import_status(self.call, link, 8, self.library)["next_episode"], 2)
        self.assertEqual(old.read_bytes(), b"existing")

    def test_nested_destination_rejects_escape_and_redirects(self):
        outside = self.profile / "other"
        outside.mkdir()
        folder = self.library / "Group" / "Show"
        folder.mkdir(parents=True)
        for path in (self.library, outside, self.library / ".." / "other"):
            self.assertFalse(subscriptions.valid_destination({"path": path, "season": 1}, self.library))
        try:
            (folder / "Season 01").symlink_to(outside, target_is_directory=True)
            (self.library / "Alias").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("Directory symlinks unavailable")
        for path in (folder, self.library / "Alias" / "Show"):
            self.assertFalse(subscriptions.valid_destination({"path": path, "season": 1}, self.library))

    def test_local_path_requires_compatible_existing_files(self):
        folder = self.library / "Example Show"
        season_folder = folder / "Season 01"
        season_folder.mkdir(parents=True)
        file = season_folder / "Example Show - 01.mkv"
        file.write_bytes(b"fixture")
        identity = source(local_name="Example Show", local_season="Season 01", local_season_number=1)
        choice = {"revision": 3, "tvdb_id": 42001, "season": 1}
        with patch.object(subscriptions, "find_anime_path", return_value=str(folder)):
            with self.assertRaisesRegex(subscriptions.SubscriptionError, "SxxEyy"):
                subscriptions.subscribe(identity, choice)
            file = file.rename(season_folder / "Example Show - S01E01.mkv")
            subscriptions.subscribe(identity, choice)
        assert self.show is not None
        self.assertEqual(self.show["path"], str(folder))
        subscriptions.unsubscribe(identity)
        self.assertEqual(file.read_bytes(), b"fixture")

    def test_blocks_unmanaged_series_or_stale_configuration(self):
        request = {"revision": 2, "tvdb_id": 42001, "season": 1}
        with self.assertRaisesRegex(subscriptions.SubscriptionError, "settings changed"):
            subscriptions.subscribe(source(), request)
        self.show = candidate(id=19, monitored=True, path=str(self.library / "Manual"))
        with self.assertRaisesRegex(subscriptions.SubscriptionError, "outside AniBase"):
            subscriptions.subscribe(source(), {**request, "revision": 3})
        self.assertEqual(self.posts, 0)


class SubscriptionRoutesTests(unittest.TestCase):
    def test_subscription_dialog_escapes_title_and_starts_without_transfer_or_confirmation(self):
        with create_app().test_request_context():
            html = render_template("_anime_subscription.html", subscription_title="One <Two> & Three",
                                   subscription_detail="fixture", action_token="host-token")
        self.assertIn('aria-describedby="subscriptionTitle"', html)
        self.assertIn('>One &lt;Two&gt; &amp; Three</strong>', html)
        self.assertIn('data-subscription-meter hidden', html)
        self.assertIn('data-subscription-confirm hidden', html)
        self.assertIn('data-subscription-cancel', html)
        self.assertIn('data-subscription-stop', html)

    def test_host_can_open_subscribe_and_diagnose_a_missing_bundle(self):
        app = create_app()
        with app.test_request_context(environ_base={"REMOTE_ADDR": "127.0.0.1"}):
            detail = subscription_detail.detail_context({"title": "Example Show"}, anilist_id=41)
            self.assertTrue(detail)
        with app.test_request_context(environ_base={"REMOTE_ADDR": "192.168.0.10"}):
            self.assertIsNone(subscription_detail.detail_context({"title": "Example Show"}, anilist_id=41))
        with patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="host-token"), \
             patch("anibase.web.api.subscription_routes.companion_bundle", return_value=None):
            for body in ({}, {"detail": detail}):
                result = app.test_client().post("/api/subscriptions/status", json=body,
                                                headers={"X-Action-Token": "host-token"})
                self.assertEqual(result.status_code, 503)
                self.assertEqual(result.get_json()["error"], "missing_companions")

    def test_detail_status_returns_setup_options_only_to_the_host(self):
        app = create_app()
        route = "/api/subscriptions/status"
        setup = {"state": "paused", "enabled": False, "message": "",
                 "options": {"working_path": "/downloads"}}
        with app.test_request_context(environ_base={"REMOTE_ADDR": "127.0.0.1"}):
            detail = subscription_detail.detail_context({"title": "Example Show"}, anilist_id=41)

        with patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="host-token"), \
             patch("anibase.web.api.subscription_routes.companion_bundle", return_value=Path(".")), \
             patch("anibase.web.api.subscription_routes.configuration_status", return_value=setup), \
             patch("anibase.web.api.subscription_routes.load_settings", return_value={"library_paths": ["/anime"]}):
            client = app.test_client()
            headers = {"X-Action-Token": "host-token"}
            request = {"detail": detail}
            blocked = client.post(route, json=request, headers=headers,
                                  environ_overrides={"REMOTE_ADDR": "192.168.0.10"})
            self.assertEqual(blocked.status_code, 403)
            self.assertNotIn("setup", blocked.get_json())
            self.assertEqual(client.post(route, json=request).status_code, 403)

            response = client.post(route, json=request, headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(response.get_json(), {
                "ok": True, "state": "disabled", "message": "",
                "setup": setup, "library_paths": ["/anime"],
            })

    def test_routes_require_host_token_and_current_signed_season(self):
        app = create_app()
        with app.test_request_context(environ_base={"REMOTE_ADDR": "127.0.0.1"}):
            detail = subscription_detail.detail_context({"title": "Example Show"}, anilist_id=41)
        self.assertIsNotNone(detail)
        assert detail is not None
        context = subscription_detail.read_detail(detail)
        choice = subscription_detail.sign_choice(context, 42001, [1], 3)
        data = {"detail": detail, "choice": choice, "season": 1}
        headers = {"X-Action-Token": "host-token", "Accept": "application/json"}
        with patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="host-token"), \
             patch("anibase.web.api.subscription_routes.companion_bundle", return_value=Path(".")), \
             patch.object(subscriptions, "subscribe", return_value={"state": "active"}) as subscribe:
            client = app.test_client()
            route = "/api/subscriptions/subscribe"
            self.assertEqual(client.post(route, json=data).status_code, 403)
            self.assertEqual(client.post(route, json=data, headers=headers,
                                         environ_overrides={"REMOTE_ADDR": "192.168.0.10"}).status_code, 403)
            self.assertEqual(client.post(route, json={**data, "season": 2}, headers=headers).status_code, 400)
            subscribe.assert_not_called()
            response = client.post(route, json=data, headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(subscribe.call_args.args[1]["season"], 1)

    def test_setup_and_subscriptions_cannot_mutate_together(self):
        with tempfile.TemporaryDirectory() as temp:
            profile = Path(temp) / "complete"
            download_configuration._write_state(profile, {"schema": 1, "options": {}, "configured": True})
            (profile / "enabled.json").touch()
            with patch.object(download_configuration, "get_user_data_dir", return_value=temp), \
                 patch.object(download_configuration.companions, "sonarr_connection", return_value=(profile, 9001, "key")), \
                 download_configuration.subscription_operation():
                self.assertFalse(download_configuration.request_pause())
                with self.assertRaisesRegex(download_configuration.DownloadConfigurationError, "busy"), \
                     download_configuration.subscription_operation():
                    self.fail("Admitted a second tab while the first was mutating Sonarr.")

    def test_pause_is_admitted_while_an_active_status_read_waits_for_sonarr(self):
        with tempfile.TemporaryDirectory() as temp, ThreadPoolExecutor(max_workers=1) as worker:
            profile = Path(temp) / "complete"
            download_configuration._write_state(profile, {"schema": 1, "options": {}, "configured": True})
            (profile / "enabled.json").touch()
            subscriptions._save(profile, [{"keys": ["anilist:41"], "series_id": 8, "tvdb_id": 42001,
                                           "season": 1, "phase": "active", "path": str(profile / "Show"),
                                           "title": "Example Show"}])
            requested = Event()
            finish = Event()

            @contextmanager
            def slow_api(*_):
                def call(_endpoint, **_kwargs):
                    requested.set()
                    if not finish.wait(5):
                        raise TimeoutError("The status fixture did not release the Sonarr response")
                    return []
                yield call

            with patch.object(subscriptions, "get_user_data_dir", return_value=temp), \
                 patch.object(subscriptions, "series_api", slow_api), \
                 patch.object(download_configuration, "get_user_data_dir", return_value=temp), \
                 patch.object(download_configuration, "_STATE", {"state": "idle", "message": ""}), \
                 patch.object(download_configuration, "start_background_job", return_value=True) as enqueue, \
                 patch.object(download_configuration.companions, "sonarr_connection", return_value=(profile, 9001, "key")), \
                 patch("anibase.web.helpers.is_setup_complete", return_value=True), \
                 patch("anibase.settings.get_action_token", return_value="host-token"), \
                 patch("anibase.web.api.subscription_routes.companion_bundle", return_value=Path(".")):
                status = worker.submit(subscriptions.status, source(), include_import=True)
                try:
                    self.assertTrue(requested.wait(3))
                    client = create_app().test_client()
                    pause = client.post("/api/subscriptions/disable", json={}, headers={"X-Action-Token": "host-token"})
                    self.assertEqual(pause.status_code, 202)
                    self.assertEqual(require_object(pause.json)["state"], "pausing")
                    enqueue.assert_called_once()
                    self.assertFalse(download_configuration.request_setup({}))
                finally:
                    finish.set()
                with self.assertRaises(download_configuration.SubscriptionReadBusy):
                    status.result(timeout=5)


@unittest.skipUnless(os.environ.get("ANIBASE_BROWSER_TESTS") == "1", "Opt-in browser test")
class SubscriptionBrowserTests(unittest.TestCase):
    def test_inactive_subscription_waits_for_resubscribe_or_manual_correction(self):
        from playwright.sync_api import expect, sync_playwright

        with create_app().test_request_context():
            html = render_template("_anime_subscription.html", subscription_title="Fixture Show",
                                   subscription_detail="fixture", action_token="host-token")
        launch: BrowserLaunchOptions = {"headless": True}
        if executable := os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH"):
            launch["executable_path"] = executable
        elif channel := os.environ.get("PLAYWRIGHT_CHANNEL"):
            launch["channel"] = channel
        with sync_playwright() as pw, pw.chromium.launch(**launch) as browser:
            page = browser.new_page(viewport={"width": 390, "height": 800})
            page.set_content(html)
            page.evaluate("""() => {
                window.actions = [];
                let saved = {state: 'inactive', title: 'Fixture Show', season: 1};
                window.fetch = async (url, request) => {
                    const action = url.split('/').pop();
                    const body = JSON.parse(request.body);
                    if (action !== 'status') actions.push([action, body]);
                    if (action === 'subscribe') saved = {...saved, state: 'active', season: body.season};
                    const data = action === 'lookup' ? {
                        candidates: [{tvdb_id: 9, title: 'Fixture Show', seasons: [1, 2],
                                      suggested_season: null, choice: 'signed'}],
                    } : action === 'episodes' ? {catalog_complete: false, episodes: []} : saved;
                    return {ok: true, json: async () => ({ok: true, ...data})};
                };
            }""")
            page.add_script_tag(path=str(Path(__file__).resolve().parents[1] / "static/js/subscriptions.js"))
            page.locator("[data-subscription-open]").click()
            expect(page.get_by_role("button", name="Resubscribe")).to_be_enabled()
            self.assertEqual(page.evaluate("actions"), [])
            page.get_by_label("Search by title or TVDB ID").fill("9")
            page.get_by_role("button", name="Search", exact=True).click()
            page.get_by_label("TVDB season").select_option("2")
            page.get_by_role("dialog").get_by_role("button", name="Continue", exact=True).click()
            page.get_by_role("dialog").get_by_role("button", name="Subscribe", exact=True).click()
            expect(page.locator("[data-subscription-label]")).to_have_text("Subscribed")
            self.assertEqual(page.evaluate("actions"), [
                ["lookup", {"detail": "fixture", "query": "9"}],
                ["episodes", {"detail": "fixture", "choice": "signed", "season": 2}],
                ["subscribe", {"detail": "fixture", "choice": "signed", "season": 2}],
            ])

    def test_settings_subscription_can_check_play_and_confirm_unsubscribe(self):
        from playwright.sync_api import expect, sync_playwright

        with create_app().test_request_context():
            html = render_template("_settings_subscriptions.html", action_token="host-token")
        launch: BrowserLaunchOptions = {"headless": True}
        if executable := os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH"):
            launch["executable_path"] = executable
        elif channel := os.environ.get("PLAYWRIGHT_CHANNEL"):
            launch["channel"] = channel
        with sync_playwright() as pw, pw.chromium.launch(**launch) as browser:
            page = browser.new_page(viewport={"width": 390, "height": 800})
            page.set_content(html)
            page.evaluate("""() => {
                let active = true;
                window.operations = [];
                window.fetch = async (url, request) => {
                    const action = url.split('/').pop();
                    const body = JSON.parse(request.body);
                    operations.push([action, body.subscription || null]);
                    let result;
                    if (action === 'list') result = {setup_state: 'configured', next_page: null, subscriptions: active ? [
                        {title: 'Fixture Show', season: 2, state: 'active', subscription: 'signed-row'},
                    ] : []};
                    else if (action === 'status') result = {state: 'active', import_status: {
                        state: 'waiting', aired_episode: 8,
                        latest_available: {state: 'available', episode: 7, play_url: '/player/fixture?file_id=verified'},
                        queue_warning: {state: 'blocked', episode: 6, reason: 'import_blocked'},
                    }};
                    else { active = false; result = {state: 'inactive'}; }
                    return {ok: true, json: async () => ({ok: true, ...result})};
                };
            }""")
            page.add_script_tag(path=str(Path(__file__).resolve().parents[1] / "static/js/settings-subscriptions.js"))
            expect(page.locator('[data-subscriptions-list] li')).to_have_count(1)
            page.get_by_role("button", name="Check Status for Fixture Show, Season 2").click()
            expect(page.locator('[data-subscription-current-status]')).to_contain_text("Episode 8 aired")
            expect(page.locator('[data-subscription-current-status]')).to_contain_text("Episode 6 import on hold")
            expect(page.get_by_role("link", name="Play Episode 7")).to_have_attribute("href", "/player/fixture?file_id=verified")
            stop = page.get_by_role("button", name="Unsubscribe from Fixture Show, Season 2")
            stop.click()
            page.get_by_role("button", name="Keep Subscription").click()
            expect(stop).to_be_focused()
            stop.click()
            page.get_by_role("dialog").get_by_role("button", name="Unsubscribe", exact=True).click()
            expect(page.locator('[data-subscriptions-list] li')).to_have_count(0)
            expect(page.locator('[data-subscriptions-message]')).to_contain_text("watch progress are kept")
            self.assertEqual(page.evaluate("operations"), [
                ["list", None], ["status", "signed-row"], ["unsubscribe", "signed-row"], ["list", None],
            ])

    def test_dialog_opens_during_prefetch_and_ignores_the_late_response(self):
        from playwright.sync_api import expect, sync_playwright

        with create_app().test_request_context():
            html = render_template("_anime_subscription.html", subscription_title="Test Show",
                                   subscription_detail="fixture", action_token="host-token")
        launch: BrowserLaunchOptions = {"headless": True}
        if executable := os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH"):
            launch["executable_path"] = executable
        elif channel := os.environ.get("PLAYWRIGHT_CHANNEL"):
            launch["channel"] = channel
        with sync_playwright() as pw, pw.chromium.launch(**launch) as browser:
            page = browser.new_page()
            page.set_content(html)
            page.evaluate("""() => {
                window.requests = [];
                window.fetch = async (url, options) => {
                    window.requests.push(url);
                    if (window.requests.length === 1) {
                        await new Promise(resolve => { window.finishInitial = resolve; });
                        return {ok: true, json: async () => ({ok: true, state: 'inactive', title: 'Old response'})};
                    }
                    return {ok: true, json: async () => ({ok: true, state: 'active', title: 'Test Show', season: 1,
                        import_status: {state: 'library_unavailable'}})};
                };
            }""")
            page.add_script_tag(path=str(Path(__file__).resolve().parents[1] / "static/js/subscriptions.js"))
            page.locator("[data-subscription-open]").click(timeout=1500)
            expect(page.locator("dialog")).to_be_visible()
            expect(page.locator("[data-subscription-message]")).to_contain_text("Reconnect it and check again")
            expect(page.get_by_role("link", name="Open Library Folders")).to_be_visible()
            page.evaluate("window.finishInitial()")
            expect(page.locator("#subscriptionTitle")).to_have_text("Test Show")
            expect(page.locator("[data-subscription-label]")).to_have_text("Subscribed")
            self.assertEqual(page.evaluate("requests"), ["/api/subscriptions/status"] * 2)

    def test_indexing_keeps_the_previous_episode_playable_until_the_new_one_is_ready(self):
        from playwright.sync_api import expect, sync_playwright

        with create_app().test_request_context():
            html = render_template("_anime_subscription.html", subscription_title="Test Show",
                                   subscription_detail="fixture", action_token="host-token")
        launch: BrowserLaunchOptions = {"headless": True}
        if executable := os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH"):
            launch["executable_path"] = executable
        elif channel := os.environ.get("PLAYWRIGHT_CHANNEL"):
            launch["channel"] = channel
        with sync_playwright() as pw, pw.chromium.launch(**launch) as browser:
            page = browser.new_page()
            page.set_content(html)
            page.clock.install()
            page.evaluate("""() => {
                let calls = 0;
                window.fetch = async () => {
                    calls++;
                    const latest = {state: 'available', episode: 2, play_url: '/episode-2'};
                    const imports = [
                        undefined,
                        {state: 'waiting', aired_episode: 3, latest_available: latest},
                        {state: 'indexing', episode: 3, latest_available: latest,
                            queue_warning: {state: 'blocked', episode: 1, reason: 'import_blocked'}},
                        {state: 'available', episode: 3, play_url: '/episode-3'},
                    ];
                    const imported = imports[Math.min(calls - 1, imports.length - 1)];
                    return {ok: true, json: async () => ({ ok: true, state: 'active', import_status: imported,
                        feed_issue: calls === 5 ? 'matching_failed' : undefined })};
                };
            }""")
            page.add_script_tag(path=str(Path(__file__).resolve().parents[1] / "static/js/subscriptions.js"))
            page.locator("[data-subscription-open]").click()
            message = page.locator("[data-subscription-message]")
            expect(message).to_contain_text("Episode 3 aired")
            play = page.locator("[data-subscription-play]")
            expect(play).to_have_attribute("href", "/episode-2")
            page.clock.fast_forward(5000)
            expect(message).to_contain_text("Episode 3 was imported")
            expect(message).to_contain_text("Episode 1 could not be imported")
            expect(play).to_have_attribute("href", "/episode-2")
            page.clock.fast_forward(8000)
            expect(play).to_have_attribute("href", "/episode-3")
            check = page.get_by_role("button", name="Check Status")
            check.click()
            expect(message).to_contain_text("could not check releases against your Sonarr subscriptions")
            expect(play).to_have_attribute("href", "/episode-3")
            check.click()
            expect(message).to_contain_text("Episode 3 is ready to play")

    def test_polling_recovers_without_resubscribing_or_dismissing_confirmation(self):
        from playwright.sync_api import expect, sync_playwright

        with create_app().test_request_context():
            html = render_template("_anime_subscription.html", subscription_title="Test Show",
                                   subscription_detail="fixture", action_token="host-token")
        launch: BrowserLaunchOptions = {"headless": True}
        if executable := os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH"):
            launch["executable_path"] = executable
        elif channel := os.environ.get("PLAYWRIGHT_CHANNEL"):
            launch["channel"] = channel
        with sync_playwright() as pw, pw.chromium.launch(**launch) as browser:
            page = browser.new_page()
            page.set_content(html)
            page.clock.install()
            page.evaluate("""() => {
                window.requests = [];
                window.fetch = async url => {
                    requests.push(url);
                    const count = requests.length;
                    if (count === 3) throw new Error('offline');
                    if (count === 5) await new Promise(resolve => { window.finish = resolve; });
                    const status = count < 4 ? {state: 'waiting'} :
                        count === 4 ? {state: 'blocked', episode: 2, reason: 'import_blocked'} :
                        {state: 'available', episode: 2, play_url: '/watch'};
                    return {ok: true, json: async () => ({
                        ok: true, state: 'active', season: 1, import_status: count === 1 ? undefined : status
                    })};
                };
            }""")
            page.add_script_tag(path=str(Path(__file__).resolve().parents[1] / "static/js/subscriptions.js"))
            message = page.locator("[data-subscription-message]")
            page.locator("[data-subscription-open]").click()
            expect(message).to_contain_text("Waiting for a matching release")
            page.clock.fast_forward(5000)
            expect(message).to_contain_text("Could not reach AniBase")
            page.clock.fast_forward(10000)
            expect(message).to_contain_text("Sonarr could not import it")
            page.clock.fast_forward(8000)
            page.locator("[data-subscription-remove]").click()
            page.evaluate("window.finish()")
            expect(page.locator("[data-subscription-confirm]")).to_be_visible()
            page.locator("[data-subscription-cancel]").click()
            page.clock.fast_forward(8000)
            expect(page.locator("[data-subscription-play]")).to_have_text("Play Episode 2")
            page.locator(".subscription-dialog-close").click()
            page.clock.fast_forward(60000)
            self.assertEqual(page.evaluate("requests"), ["/api/subscriptions/status"] * 6)
