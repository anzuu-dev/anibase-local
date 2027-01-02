import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from anibase import scanner
from anibase.desktop import (
    download_configuration,
    episode_download_store,
    episode_downloads,
    episode_sources,
    subscriptions,
)
from anibase.integrations.sonarr import SonarrDiagnosticError
from anibase.web import create_app
from tests import test_subscription_episodes


class ExplicitDownloadTests(test_subscription_episodes.EpisodePreviewFixture):
    submit_route = "/api/subscriptions/episode-downloads"
    digest = "3" * 40

    def setUp(self):
        super().setUp()
        self.target["monitored"] = True
        self.target["seasons"][0]["monitored"] = True
        self.indexer = {
            "id": 9, "name": episode_sources.NAME, "implementation": "Torznab", "tags": [],
            "enableRss": False, "enableAutomaticSearch": False, "enableInteractiveSearch": True, "downloadClientId": 6,
            "fields": [{"name": name, "value": value} for name, value in {
                "baseUrl": "http://127.0.0.1:3333/index", "apiPath": "/api", "apiKey": "",
                "categories": [5070], "animeCategories": [5070],
            }.items()],
        }
        self.config.update(schema=1, configured=True, resources={"download_client_id": 6, "episode_indexer_id": 9})
        download_configuration._write_state(self.profile, self.config)
        (self.profile / "enabled.json").write_text(json.dumps({"schema": 1, "legal_notice_accepted": True}))
        (self.profile / episode_sources.FILENAME).write_text(json.dumps(
            {"schema": 1, "url": "http://127.0.0.1:3333/index", "scope": "archive"},
        ))
        self.grabs = []
        self.commands = []
        self.history = {"totalRecords": 0, "records": []}
        self.source = {("test-12", self.digest)}
        self.fail_response = False
        fixtures = (
            patch.object(episode_downloads, "profile_path", return_value=self.profile),
            patch.object(episode_downloads, "schedule"),
            patch.object(episode_downloads, "series_api", self.sonarr),
            patch.object(episode_downloads, "load_settings", return_value={"library_paths": [str(self.library)]}),
            patch.object(episode_sources, "search", side_effect=self.find_release),
        )
        for fixture in fixtures:
            fixture.start()
            self.addCleanup(fixture.stop)

    def find_release(self, _, title, season, number):
        self.assertEqual((title, season, number), ("Example Show", 1, 12))
        return self.source

    def releases(self):
        return [
            {**release, "fullSeason": pack, "mappedEpisodeNumbers": [11, 12] if pack else [12]}
            for pack in (True, False)
            for release in [{
                "guid": "test-12", "infoHash": self.digest, "indexerId": 9, "mappedSeriesId": 8,
                "mappedSeasonNumber": 1, "mappedEpisodeInfo": [{"id": 512, "seasonNumber": 1, "episodeNumber": 12}],
                "approved": True, "downloadAllowed": True, "protocol": "torrent",
                "downloadUrl": "http://127.0.0.1:3333/torrent/12",
            }]
        ]

    @contextmanager
    def sonarr(self):
        with super().sonarr() as read:
            def call(endpoint, *, query=None, method="GET", data=None):
                if endpoint == "indexer":
                    return [self.indexer]
                if endpoint == "history":
                    assert query is not None
                    self.assertEqual(query["episodeId"], 512)
                    return self.history
                if endpoint == "episode/512":
                    return self.sonarr_rows[11]
                if endpoint == "release" and method == "GET":
                    self.assertEqual(query, {"episodeId": 512})
                    return self.releases()
                if endpoint == "release" and method == "POST":
                    self.grabs.append(data)
                    self.history.update(totalRecords=1, records=[{
                        "seriesId": 8, "episodeId": 512, "eventType": "grabbed", "downloadId": self.digest.upper(),
                        "date": "2099-01-01T00:00:00Z",
                    }])
                    if self.fail_response:
                        raise SonarrDiagnosticError("sonarr_unreachable")
                    return None
                if endpoint == "command" and method == "POST":
                    self.commands.append(data)
                    return {"id": 421}
                self.assertEqual(method, "GET")
                return read(endpoint, query=query)
            yield call

    def selection(self, row=12):
        state = self.read(self.save_active())
        self.assertEqual(state["source_scope"], "archives")
        self.assertEqual([row["number"] for row in state["episodes"] if row["selectable"]], [11, 12])
        return {"context": state["context"], "episode_ids": [state["episodes"][row - 1]["episode_id"]]}

    def submit(self, body, key, route="", client=None):
        return (client or self.client).post(self.submit_route + route, json=body,
                                            headers={**self.headers, "Idempotency-Key": key})

    def status(self, **body):
        response = self.client.post(self.submit_route + "/status", json=body, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_json()

    def test_two_tabs_timeout_then_restart_reconcile_one_grab(self):
        body = self.selection()
        app = create_app()
        with ThreadPoolExecutor(2) as tabs:
            replies = list(tabs.map(lambda key: self.submit(body, key, client=app.test_client()), ("a", "b")))
        self.assertEqual([reply.status_code for reply in replies], [202, 202])
        receipts = [reply.get_json() for reply in replies]
        self.assertNotEqual(receipts[0]["batch_id"], receipts[1]["batch_id"])
        self.assertEqual(len(episode_download_store.pending(self.profile)), 1)
        self.assertEqual(self.submit(body, "a").get_json()["batch_id"], receipts[0]["batch_id"])
        self.assertEqual(self.submit({**body, "episode_ids": ["f" * 32]}, "a").status_code, 409)
        self.assertEqual(self.grabs, [])
        self.fail_response = True
        episode_downloads.run_pending()
        item = self.status(idempotency_key="a")["episodes"][0]
        self.assertEqual((item["state"], item["retryable"]), ("unconfirmed", False))
        self.assertEqual(self.submit(body, "c", route="/retry").status_code, 409)
        self.queue.update(totalRecords=1, records=[{"seriesId": 8, "episodeId": 512, "downloadId": self.digest,
                                                     "status": "downloading", "size": 100, "sizeleft": 40}])
        episode_downloads.run_pending()
        current = self.status(batch_id=receipts[1]["batch_id"])["episodes"][0]
        self.assertEqual((current["number"], current["state"], current["progress_percent"]), (12, "downloading", 60))
        episode_downloads.run_pending()
        self.assertEqual(self.grabs, [{"guid": "test-12", "indexerId": 9}])

    def test_source_empty_failure_and_single_episode_retry(self):
        body = self.selection()
        self.source = set()
        self.assertEqual(self.submit(body, "empty").status_code, 202)
        episode_downloads.run_pending()
        self.assertEqual(self.status(idempotency_key="empty")["episodes"][0]["reason"], "no_matching_release")
        with patch.object(episode_sources, "search", side_effect=episode_sources.SourceUnavailable):
            self.assertEqual(self.submit(body, "source-problem", route="/retry").status_code, 202)
            episode_downloads.run_pending()
        self.assertEqual(self.status(idempotency_key="source-problem")["episodes"][0]["reason"], "search_unavailable")
        self.source = {("test-12", self.digest)}
        self.assertEqual(self.submit(body, "retry-12", route="/retry").status_code, 202)
        episode_downloads.run_pending()
        self.assertEqual(self.grabs, [{"guid": "test-12", "indexerId": 9}])

    def test_file_appearing_during_search_prevents_grab(self):
        body = self.selection()
        self.assertEqual(self.submit(body, "late").status_code, 202)
        releases = self.releases()
        def late_file():
            self.write_episode(12)
            return releases
        with patch.object(self, "releases", side_effect=late_file):
            episode_downloads.run_pending()
        self.assertEqual(self.status(idempotency_key="late")["episodes"][0]["state"], "owned")
        self.assertEqual(self.grabs, [])

    def test_new_subscription_permission_is_durable_and_cannot_reactivate_after_unsubscribe(self):
        result = self.read()
        body = {"context": result["context"], "episode_ids": [result["episodes"][11]["episode_id"]]}
        saved = self.submit(body, "new")
        self.assertEqual(saved.status_code, 202)
        fixture = Path(__file__).with_name("fixtures") / "m15_episode_downloads.json"
        expected = json.loads(fixture.read_text(encoding="utf-8"))["received"]
        self.assertEqual({**saved.get_json(), "batch_id": expected["batch_id"]}, expected)
        def subscribe(source, choice, *, episode_selection):
            self.assertEqual(choice, {"tvdb_id": self.tvdb, "season": 1, "revision": 3})
            subscriptions._save(self.profile, [{**self.link, "episode_request": episode_selection["marker"]}])
            self.series[:] = [self.target]
        with patch.object(subscriptions, "_subscribe", side_effect=subscribe) as activate:
            episode_downloads.run_pending()
            episode_downloads.run_pending()
        activate.assert_called_once()
        self.assertEqual(len(self.grabs), 1)
        pending = {**self.link, "phase": "inactive"}
        subscriptions._save(self.profile, [pending])
        self.assertEqual(self.submit(body, "stale").status_code, 409)

    def test_confirmation_uses_current_host_and_source(self):
        body = self.selection()
        self.assertEqual(self.client.post(self.submit_route, json=body).status_code, 403)
        self.assertEqual(self.client.post(self.submit_route, json=body, headers={**self.headers, "Idempotency-Key": "lan"},
                                         environ_overrides={"REMOTE_ADDR": "192.168.0.2"}).status_code, 403)
        self.assertEqual(self.submit(body, "gone").status_code, 202)
        self.indexer["enableInteractiveSearch"] = False
        episode_downloads.run_pending()
        self.assertEqual(self.status(idempotency_key="gone")["episodes"][0]["reason"], "search_unsupported")
        self.assertEqual(self.grabs, [])

    def test_replacing_the_saved_series_rejects_previous_episode_selection(self):
        body = self.selection()
        subscriptions._save(self.profile, [{**self.link, "tvdb_id": self.tvdb + 1, "series_id": 9}])
        self.assertEqual(self.submit(body, "replaced-series").status_code, 409)
        self.assertEqual(episode_download_store.pending(self.profile), [])

    def test_archive_selection_includes_the_gap_but_excludes_an_unaired_episode(self):
        (self.season_folder / "Example Show - S01E06.mkv").unlink()
        self.sonarr_rows[5]["hasFile"] = False
        self.sonarr_rows[11]["airDateUtc"] = self.future
        result = self.read(self.save_active())
        self.assertEqual([row["number"] for row in result["episodes"] if row["selectable"]], [6, 11])
        self.assertEqual(result["episodes"][11]["state"], "unaired")

    def test_status_fences_delayed_submission_after_timeout(self):
        body = self.selection()
        response = self.status(idempotency_key="delayed")
        self.assertEqual(response["request_state"], "not_accepted")
        self.assertEqual(self.submit(body, "delayed").status_code, 409)
        self.assertEqual(self.submit(body, "new-key").status_code, 202)
        self.assertEqual(len(episode_download_store.pending(self.profile)), 1)

    def test_open_journal_during_first_initialization(self):
        body = self.selection()
        (self.profile / episode_download_store.FILENAME).touch()
        self.assertEqual(episode_download_store.pending(self.profile), [])
        self.assertEqual(self.submit(body, "initializing").status_code, 202)
        self.assertEqual(self.submit(body, "parallel").status_code, 202)
        self.assertEqual(len(episode_download_store.pending(self.profile)), 1)

    def test_unsubscribe_blocks_new_grabs_but_preserves_uncertain_job(self):
        body = self.selection()
        self.assertEqual(self.submit(body, "accepted").status_code, 202)
        self.fail_response = True
        episode_downloads.run_pending()
        subscriptions._save(self.profile, [{**self.link, "phase": "inactive"}])
        self.history.update(totalRecords=0, records=[])
        episode_downloads.run_pending()
        state = self.status(idempotency_key="accepted")["episodes"][0]
        self.assertEqual((state["state"], state["retryable"]), ("unconfirmed", False))
        self.assertEqual(self.submit(body, "different-tab").status_code, 409)
        self.assertEqual(len(self.grabs), 1)

    def test_foreign_interactive_indexer_disables_grabs(self):
        body = self.selection()
        self.assertEqual(self.submit(body, "foreign").status_code, 202)
        owned = episode_sources._records
        def extra(rows):
            checked = owned(rows)
            if checked and checked[0] is self.indexer:
                return checked + [{"id": 19, "name": "Unmanaged", "enableInteractiveSearch": True}]
            return checked
        with patch.object(episode_sources, "_records", side_effect=extra):
            episode_downloads.run_pending()
        self.assertEqual(self.status(idempotency_key="foreign")["episodes"][0]["reason"], "search_unsupported")
        self.assertEqual(self.grabs, [])

    def record_ready(self):
        body = self.selection()
        receipt = self.submit(body, "first").get_json()
        path = self.write_episode(12)
        with patch.object(scanner, "get_cached_anilist_info", return_value={}):
            self.assertTrue(scanner.sync_all_library(enrich_metadata=False)["ok"])
        file_id = subscriptions._indexed_import_id(path, path.stat())
        self.assertIsNotNone(file_id)
        job, = episode_download_store.pending(self.profile)
        episode_download_store.update(
            self.profile, job, "ready", folder=str(self.folder), episode_path=path.relative_to(self.folder).as_posix(),
            file_id=file_id, anime_name=self.folder.name, download_id=self.digest,
        )
        self.sonarr_rows[11].update(hasFile=True, episodeFileId=991)
        self.files.append({"id": 991, "seriesId": 8, "seasonNumber": 1, "size": path.stat().st_size,
                           "relativePath": path.relative_to(self.folder).as_posix()})
        return body, receipt["batch_id"], path, job

    def test_deleted_ready_file_creates_one_new_reservation_and_rescans_stale_sonarr(self):
        _, batch, path, old_job = self.record_ready()
        ready = self.status(batch_id=batch)["episodes"][0]
        self.assertEqual(ready["state"], "ready")
        self.assertIn("play_url", ready)
        path.unlink()
        gone = self.status(batch_id=batch)["episodes"][0]
        self.assertEqual((gone["state"], gone["reason"]), ("missing", "file_missing"))
        self.assertNotIn("play_url", gone)
        result = self.read(self.save_active())
        episode = result["episodes"][11]
        self.assertTrue(episode["selectable"])
        self.assertEqual(episode["state"], "missing")
        body = {"context": result["context"], "episode_ids": [episode["episode_id"]]}
        app = create_app()
        with ThreadPoolExecutor(2) as tabs:
            replies = list(tabs.map(lambda key: self.submit(body, key, client=app.test_client()), ("new-a", "new-b")))
        self.assertEqual([reply.status_code for reply in replies], [202, 202])
        new_job, = episode_download_store.pending(self.profile)
        self.assertNotEqual(new_job["id"], old_job["id"])
        episode_downloads.run_pending()
        episode_downloads.run_pending()
        self.assertEqual(self.commands, [{"name": "RescanSeries", "seriesId": 8}])
        self.assertEqual(self.grabs, [])
        self.sonarr_rows[11]["hasFile"] = False
        self.history.update(totalRecords=1, records=[{
            "seriesId": 8, "episodeId": 512, "eventType": "grabbed", "downloadId": self.digest,
            "date": self.aired,
        }])
        episode_downloads.run_pending()
        self.assertEqual(self.grabs, [{"guid": "test-12", "indexerId": 9}])
        self.assertEqual(self.status(batch_id=batch)["episodes"][0]["state"], "missing")

    def test_offline_root_and_replacement_volume_hold_redownload_and_play(self):
        body, batch, _, _ = self.record_ready()
        saved = self.save_active()
        mounted = self.library.with_name("detached")
        self.library.rename(mounted)
        try:
            offline = self.read(saved)
            self.assertEqual(offline["storage_state"], "unavailable")
            self.assertFalse(any(row["selectable"] for row in offline["episodes"]))
            for replacement_root in (False, True):
                if replacement_root:
                    self.library.mkdir()
                state = self.status(batch_id=batch)["episodes"][0]
                self.assertEqual(state["state"], "storage_unavailable")
                self.assertNotIn("play_url", state)
                refused = self.submit(body, f"offline-{replacement_root}")
                self.assertEqual(refused.get_json()["error"], "storage_unavailable")
            self.library.rmdir()
        finally:
            mounted.rename(self.library)
        self.assertEqual(self.status(batch_id=batch)["episodes"][0]["state"], "ready")
        self.assertEqual(self.grabs, [])

    def test_replaced_file_does_not_expose_stale_play_url(self):
        _, batch, path, _ = self.record_ready()
        replacement = path.with_suffix(".tmp")
        replacement.write_bytes(b"another file")
        replacement.replace(path)
        row = self.status(batch_id=batch)["episodes"][0]
        self.assertEqual(row["state"], "indexing")
        self.assertNotIn("play_url", row)

    def test_deleted_owned_file_can_be_requested_without_reusing_terminal_job(self):
        body = self.selection()
        batch = self.submit(body, "owned").get_json()["batch_id"]
        path = self.write_episode(12)
        episode_downloads.run_pending()
        self.assertEqual(self.status(batch_id=batch)["episodes"][0]["state"], "owned")
        path.unlink()
        self.assertEqual(self.status(batch_id=batch)["episodes"][0]["state"], "missing")
        self.assertEqual(self.submit(body, "now-missing").get_json()["episodes"][0]["state"], "requested")
        episode_downloads.run_pending()
        self.assertEqual(len(self.grabs), 1)

    def test_rss_continuation_checks_ninth_episode_and_keeps_past_coverage(self):
        saved = self.save_active()
        self.configure_rss_fixture()
        with patch.object(episode_sources, "search", side_effect=lambda *args: {("match", self.digest)} if args[-1] in (2, 12) else set()) as search:
            first = self.read(saved)
            self.assertEqual(first["source_status"], "partial")
            self.assertEqual([row["number"] for row in first["episodes"] if row["selectable"]], [2])
            self.assertEqual(first["episodes"][11]["reason"], "source_not_checked")
            second = self.read({**saved, "source_cursor": first["source_cursor"]})
            self.assertEqual(second["source_status"], "checked")
            self.assertNotIn("source_cursor", second)
            self.assertEqual([row["number"] for row in second["episodes"] if row["selectable"]], [2, 12])
            self.assertEqual(second["episodes"][10]["reason"], "outside_source_scope")
            self.assertEqual([call.args[-1] for call in search.call_args_list], list(range(1, 13)))

    def test_rss_source_failure_preserves_verified_rows_and_distinguishes_unchecked(self):
        saved = self.save_active()
        self.configure_rss_fixture()
        with patch.object(episode_sources, "search", side_effect=[set(), {("match", self.digest)}, episode_sources.SourceUnavailable]):
            result = self.read(saved)
        self.assertEqual((result["source_scope"], result["source_status"]), ("rss_window", "unavailable"))
        self.assertEqual(result["episodes"][0]["reason"], "outside_source_scope")
        self.assertTrue(result["episodes"][1]["selectable"])
        self.assertEqual(result["episodes"][2]["reason"], "search_unavailable")
        self.assertEqual(result["episodes"][3]["reason"], "source_not_checked")

    def test_rss_episode_found_on_later_page_can_be_retried(self):
        saved = self.save_active()
        self.configure_rss_fixture()
        with patch.object(episode_sources, "search", side_effect=lambda *args: self.source if args[-1] == 12 else set()):
            first = self.read(saved)
            later = self.read({**saved, "source_cursor": first["source_cursor"]})
            episode_id = later["episodes"][11]["episode_id"]
            body = {"context": later["context"], "episode_ids": [episode_id]}
            self.assertEqual(self.submit(body, "late-page").status_code, 202)
            with patch.object(episode_sources, "search", side_effect=episode_sources.SourceUnavailable):
                episode_downloads.run_pending()
            failed = self.status(idempotency_key="late-page")["episodes"][0]
            self.assertEqual((failed["reason"], failed["retryable"]), ("search_unavailable", True))
            self.assertEqual(self.grabs, [])
            self.assertEqual(self.submit({**body, "context": first["context"]}, "first-page", route="/retry").status_code, 409)
            self.assertEqual(self.submit(body, "retry-late-page", route="/retry").status_code, 202)
            episode_downloads.run_pending()
            episode_downloads.run_pending()
            self.assertEqual(self.grabs, [{"guid": "test-12", "indexerId": 9}])

    def test_rss_expired_cursor_rechecks_coverage_and_rejects_tampering(self):
        saved = self.save_active()
        self.configure_rss_fixture()
        with patch.object(episode_sources, "search", return_value=set()) as search:
            first = self.read(saved)
            cursor = first["source_cursor"]
            forged = {"subscription": saved["subscription"], "source_cursor": cursor + "x"}
            self.assertEqual(self.client.post(self.route, headers=self.headers, json=forged).status_code, 400)
            with patch("itsdangerous.TimestampSigner.get_timestamp", return_value=int(time.time()) + 121):
                again = self.read({**saved, "source_cursor": cursor})
            self.assertEqual(again["source_status"], "partial")
            self.assertEqual([call.args[-1] for call in search.call_args_list], list(range(1, 9)) * 2)

    def configure_rss_fixture(self):
        (self.profile / episode_sources.FILENAME).write_text(json.dumps(
            {"schema": 1, "url": "http://127.0.0.1:3333/index", "scope": "rss_window"},
        ))
        for file in self.season_folder.iterdir():
            file.unlink()
        for row in self.sonarr_rows:
            row["hasFile"] = False
