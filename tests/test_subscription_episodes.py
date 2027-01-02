import json
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from anibase.desktop import download_configuration, subscription_episodes, subscriptions
from anibase.integrations import anime_ids, tvmaze
from anibase.web import create_app, subscription_detail
from tests import test_data_sync_b3


class EpisodePreviewFixture(test_data_sync_b3._IsolatedScannerBase):
    route = "/api/subscriptions/episodes"
    headers = {"X-Action-Token": "host-token"}
    tvdb = 42001
    season = 1
    aired = "2020-01-01T00:00:00Z"
    future = "2099-01-01T00:00:00Z"

    def assert_contract(self, scenario, actual):
        fixture_path = Path(__file__).with_name("fixtures") / "m15_episode_previews.json"
        expected = json.loads(fixture_path.read_text(encoding="utf-8"))[scenario]
        numbers = {row["number"] for row in expected["episodes"]}
        sample = [row for row in actual["episodes"] if row["number"] in numbers]
        self.assertEqual({**actual, "context": expected["context"], "episodes": sample}, expected)

    def setUp(self):
        super().setUp()
        self.library = Path(self.library_a)
        self.folder = self.library / "Ongoing" / "Example Show"
        self.season_folder = self.folder / "Season 01"
        self.season_folder.mkdir(parents=True)
        work = Path(self.root) / "managed-downloads"
        work.mkdir()
        self.profile = Path(self.root) / "profile"
        self.profile.mkdir()
        self.config = {"revision": 3, "options": {"library_path": str(self.library), "working_path": str(work)}}
        self.target = {"id": 8, "tvdbId": self.tvdb, "title": "Example Show", "path": str(self.folder),
                       "seriesType": "anime", "seasonFolder": True,
                       "seasons": [{"seasonNumber": 1, "statistics": {"totalEpisodeCount": 13}}]}
        self.series = []
        self.sonarr_rows = [{"id": 500 + n, "seriesId": 8, "seasonNumber": 1, "episodeNumber": n,
                             "hasFile": n <= 10, "airDateUtc": self.future if n == 13 else self.aired}
                            for n in range(1, 14)]
        self.public_rows = [{"number": n, "season": 1, "airstamp": self.future if n == 13 else self.aired}
                            for n in range(1, 14)]
        self.files = []
        self.queue = {"totalRecords": 0, "records": []}
        self.requests = []
        self.catalog_source = {"name": "TVmaze", "url": "https://www.tvmaze.com/", "license": "CC BY-SA"}
        self.public_orders = {1: 13}
        self.link = {"keys": ["anilist:41"], "series_id": 8, "tvdb_id": self.tvdb,
                     "season": 1, "phase": "active", "path": str(self.folder), "title": "Example Show",
                     "since": "2022-01-01T00:00:00+00:00"}
        for number in range(1, 11):
            self.write_episode(number)

        patches = (
            patch.object(download_configuration, "_subscription_connection", return_value=(self.profile, self.config, ())),
            patch.object(subscription_episodes, "series_api", self.sonarr),
            patch.object(subscription_episodes, "load_settings", return_value={"library_paths": [str(self.library)]}),
            patch.object(subscription_episodes, "episode_catalog", side_effect=self.catalog),
            patch.object(subscriptions, "find_anime_path", return_value=str(self.folder)),
            patch("anibase.web.helpers.is_setup_complete", return_value=True),
            patch("anibase.settings.get_action_token", return_value="host-token"),
            patch("anibase.web.api.subscription_routes.companion_bundle", return_value=Path(".")),
        )
        for fixture in patches:
            fixture.start()
            self.addCleanup(fixture.stop)
        app = create_app()
        self.client = app.test_client()
        with app.test_request_context(environ_base={"REMOTE_ADDR": "127.0.0.1"}):
            self.detail = subscription_detail.detail_context(
                {"title": "Example Show"}, anilist_id=41, local_name="Example Show", local_season="Season 01",
            )
            self.other_detail = subscription_detail.detail_context({"title": "Other"}, anilist_id=42)
        self.choice = subscription_detail.sign_choice(
            subscription_detail.read_detail(self.detail), self.tvdb, [1], 3,
        )

    def write_episode(self, number):
        path = self.season_folder / f"Example Show - S01E{number:02d}.mkv"
        path.write_bytes(b"synthetic video")
        return path

    def catalog(self, tvdb):
        self.assertEqual(tvdb, self.tvdb)
        return self.public_rows, self.public_orders, self.catalog_source

    @contextmanager
    def sonarr(self):
        def call(endpoint, *, query):
            self.requests.append((endpoint, query))
            return {"series": self.series, "series/lookup": [self.target], "episode": self.sonarr_rows,
                    "episodefile": self.files, "queue": self.queue}[endpoint]
        yield call

    def initial(self, **overrides):
        return {"detail": self.detail, "choice": self.choice, "season": self.season, **overrides}

    def read(self, body=None):
        response = self.client.post(self.route, headers=self.headers, json=body if body is not None else self.initial())
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        return response.get_json()

    def save_active(self):
        self.series[:] = [self.target]
        subscriptions._save(self.profile, [self.link])
        return {"subscription": subscription_detail.sign_saved_subscription(
            subscriptions.saved_action_reference(self.link),
        )}


class EpisodePreviewTests(EpisodePreviewFixture):
    def test_preview_before_subscribe_and_after_series_is_known(self):
        initial_stat = [entry.stat() for entry in sorted(self.season_folder.iterdir())]
        before = self.read()
        self.assertEqual(self.requests, [("series", {"tvdbId": self.tvdb}), ("series/lookup", {"term": "tvdb:42001"})])
        self.assertEqual(list(self.profile.iterdir()), [])
        self.assertEqual(before["catalog_source"], self.catalog_source)
        self.assert_contract("phase_b", before)
        context = subscription_detail._signer.loads(before["context"], salt="subscription-episode-selection")
        self.assertEqual((context["tvdb_id"], context["season"], context["revision"], context["mode"]),
                         (self.tvdb, 1, 3, "subscribe"))
        self.assertTrue(before["catalog_complete"])
        self.assertEqual(before["source_scope"], "none")
        self.assertEqual([row["state"] for row in before["episodes"]], ["owned"] * 10 + ["missing", "missing", "unaired"])
        for row in before["episodes"]:
            self.assertFalse(row["selectable"])
            self.assertRegex(row["episode_id"], r"^[0-9a-f]{32}$")
        self.assertEqual([row["reason"] for row in before["episodes"][10:12]], ["outside_source_scope"] * 2)
        self.assertNotIn(str(self.folder), str(before))

        saved = self.save_active()
        journal, = self.profile.iterdir()
        journal_before = journal.read_bytes(), journal.stat().st_mtime_ns
        after = self.read(saved)
        self.assertEqual(after["episodes"], before["episodes"])
        self.assertTrue(after["catalog_complete"])
        self.assertIsNone(after["catalog_source"])
        self.assertEqual(journal_before, (journal.read_bytes(), journal.stat().st_mtime_ns))
        current = [entry.stat() for entry in sorted(self.season_folder.iterdir())]
        self.assertEqual([(item.st_size, item.st_ino, item.st_mtime_ns) for item in current],
                         [(item.st_size, item.st_ino, item.st_mtime_ns) for item in initial_stat])

    def test_gap_future_and_new_unindexed_file(self):
        (self.season_folder / "Example Show - S01E06.mkv").unlink()
        self.public_rows[11]["airstamp"] = self.future
        before = self.read()
        self.assertEqual([row["number"] for row in before["episodes"] if row["state"] == "missing"], [6, 11])
        self.assertEqual(before["episodes"][11]["state"], "unaired")
        self.write_episode(11)
        self.assertEqual(self.read()["episodes"][10]["state"], "owned")

    def test_partial_public_catalog_and_unavailable_mapping_fail_closed(self):
        self.public_rows.pop()
        partial = self.read()
        self.assertFalse(partial["catalog_complete"])
        self.assertEqual(partial["episodes"][10]["state"], "unverified")
        self.public_rows.append(self.public_rows[0])
        self.assertEqual(self.read()["episodes"], [])
        with patch.object(subscription_episodes, "episode_catalog", return_value=None):
            unavailable = self.read()
        self.assertFalse(unavailable["catalog_complete"])
        self.assertEqual(unavailable["episodes"], [])
        self.assert_contract("unavailable", unavailable)

    def test_missing_public_order_uses_only_an_exact_single_season_mapping(self):
        self.public_orders.clear()
        mapping = {"anilist_id": 41, "tvdb_id": self.tvdb, "tvdb_season": 1}
        for path in self.season_folder.iterdir():
            number = int(path.stem.split("E")[-1])
            path.rename(self.folder / f"[Group]_Example_Show_S1_-_{number:02d}_[1080p].mkv")
        with patch.object(anime_ids, "_records", return_value=[mapping]) as records, \
             patch.object(subscription_episodes, "finished_tv_episode_count", return_value=13) as count:
            preview = self.read()
            self.assertTrue(preview["catalog_complete"])
            self.assertEqual([row["state"] for row in preview["episodes"]],
                             ["owned"] * 10 + ["missing", "missing", "unaired"])
            count.assert_called_once_with(41, mal_id=None)

            count.return_value = 14
            self.assertFalse(self.read()["catalog_complete"])

            count.reset_mock()
            records.return_value = [mapping, {**mapping, "anilist_id": 42}]
            self.assertFalse(self.read()["catalog_complete"])
            count.assert_not_called()

    def test_sonarr_total_and_unmapped_queue_fail_closed(self):
        saved = self.save_active()
        self.queue.update(totalRecords=2, records=[
            {"id": 1, "seriesId": 8, "episodeId": 511, "status": "downloading", "size": 100, "sizeleft": 40},
            {"id": 2, "seriesId": 8, "episodeId": 599, "status": "queued"},
        ])
        result = self.read(saved)
        self.assertFalse(result["catalog_complete"])
        self.assertEqual(result["episodes"][10]["progress_percent"], 60)
        self.assertEqual(result["episodes"][11]["state"], "unverified")
        self.queue.update(totalRecords=0, records=[])
        self.sonarr_rows.pop()
        partial = self.read(saved)
        self.assertFalse(partial["catalog_complete"])
        self.assertEqual(partial["episodes"][11]["state"], "unverified")

    def test_loose_absolute_number_is_accepted_only_with_unambiguous_mapping(self):
        saved = self.save_active()
        (self.folder / "Example Show - 11.mkv").write_bytes(b"synthetic video")
        self.target["seasons"].append({"seasonNumber": 2})
        self.sonarr_rows[10]["absoluteEpisodeNumber"] = 11
        self.assertEqual(self.read(saved)["episodes"][10]["state"], "owned")
        self.sonarr_rows.append({"id": 601, "seriesId": 8, "seasonNumber": 2, "episodeNumber": 1,
                                 "absoluteEpisodeNumber": 11, "hasFile": False})
        ambiguous = self.read(saved)
        self.assertFalse(ambiguous["catalog_complete"])
        self.assertEqual(ambiguous["episodes"][10]["state"], "unverified")

    def test_redirected_video_is_never_counted_as_local_ownership(self):
        saved = self.save_active()
        elsewhere = Path(self.root) / "outside.mkv"
        elsewhere.write_bytes(b"synthetic video")
        redirect = self.season_folder / "Example Show - S01E11.mkv"
        try:
            redirect.symlink_to(elsewhere)
        except (OSError, NotImplementedError):
            self.skipTest("File symlinks are unavailable")
        result = self.read(saved)
        self.assertFalse(result["catalog_complete"])
        self.assertEqual(result["episodes"][10]["state"], "unverified")

    def test_sonarr_file_claim_needs_on_disk_evidence(self):
        saved = self.save_active()
        self.sonarr_rows[10].update(hasFile=True, episodeFileId=991)
        relative = "Season 01/unusual title.mkv"
        self.files.append({"id": 991, "seriesId": 8, "seasonNumber": 1, "relativePath": relative, "size": 5})
        self.assertEqual(self.read(saved)["episodes"][10]["reason"], "file_unverified")
        (self.folder / relative).write_bytes(b"video")
        self.assertEqual(self.read(saved)["episodes"][10]["state"], "owned")
        self.files[0]["relativePath"] = "../unusual title.mkv"
        self.assertEqual(self.read(saved)["episodes"][10]["state"], "unverified")

    def test_saved_preview_is_bound_to_detail_season_and_phase(self):
        inactive = {**self.link, "phase": "inactive"}
        subscriptions._save(self.profile, [inactive])
        response = self.client.post("/api/subscriptions/lookup", headers=self.headers, json={"detail": self.detail})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        preview = response.get_json()["saved"]["preview"]
        self.assertEqual(self.read({"detail": self.detail, "preview": preview})["series"]["season"], 1)
        self.assertEqual(self.client.post(self.route, headers=self.headers,
                                         json={"detail": self.other_detail, "preview": preview}).status_code, 400)
        self.save_active()
        self.assertEqual(self.client.post(self.route, headers=self.headers,
                                         json={"detail": self.detail, "preview": preview}).status_code, 409)

    def test_requires_host_current_choice_and_managed_series(self):
        self.assertEqual(self.client.post(self.route, json=self.initial()).status_code, 403)
        self.assertEqual(self.client.post(self.route, json=self.initial(), headers=self.headers,
                                         environ_overrides={"REMOTE_ADDR": "192.168.0.10"}).status_code, 403)
        self.assertEqual(self.client.post(self.route, json=self.initial(season=2), headers=self.headers).status_code, 400)
        self.config["revision"] = 4
        self.assertEqual(self.client.post(self.route, json=self.initial(), headers=self.headers).status_code, 409)
        self.assertEqual(self.requests, [])
        self.config["revision"] = 3
        self.series[:] = [self.target]
        self.assertEqual(self.client.post(self.route, json=self.initial(), headers=self.headers).status_code, 409)
        self.assertEqual(self.requests, [("series", {"tvdbId": self.tvdb})])


class TVmazeEpisodeCatalogTests(unittest.TestCase):
    def test_resolves_exact_tvdb_and_preserves_independent_season_order(self):
        rows = [{"season": 1, "number": 1}]
        with patch.object(tvmaze, "_CACHE", tvmaze.OrderedDict()), patch.object(tvmaze, "_BACKOFF_UNTIL", 0), \
             patch.object(tvmaze, "_read", side_effect=[
                 {"id": 11, "externals": {"thetvdb": 42}}, rows, [{"number": 1, "episodeOrder": 12}],
                 {"id": 12, "externals": {"thetvdb": 45}},
             ]) as request:
            result = tvmaze.episode_catalog(42)
            self.assertEqual(result, (rows, {1: 12}, tvmaze._ATTRIBUTION))
            self.assertEqual(tvmaze.episode_catalog(42), result)
            self.assertIsNone(tvmaze.episode_catalog(43))
            self.assertEqual([call.args[0] for call in request.call_args_list], [
                "/lookup/shows?thetvdb=42", "/shows/11/episodes", "/shows/11/seasons", "/lookup/shows?thetvdb=43",
            ])
