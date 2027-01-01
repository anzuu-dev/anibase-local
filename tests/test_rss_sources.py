"""M15.1 source selection, diagnostics and isolated setup regressions."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from anibase.desktop import companions, download_configuration as config, rss_sources as rss
from anibase.integrations import sonarr
from anibase.web import create_app
from tests.test_sonarr import json_reply, sonarr_server


FIRST = rss.Source("first", "First", "https://first.example/feed")
SECOND = rss.Source("second", "Second", "https://second.example/feed")
CUSTOM = "https://user.example/feed"
PRESETS = (FIRST, SECOND)


class SourceSelectionTests(unittest.TestCase):
    def test_custom_only_and_legacy_profile(self):
        with patch.object(rss, "APPROVED", ()), patch.object(rss, "MANUAL_PRESETS", ()):
            self.assertEqual(rss.describe({})["choices"], [{"id": "custom", "label": "Custom RSS"}])
            with self.assertRaises(rss.SourceError):
                rss.selection({"rss_source": "auto"})
        with patch.object(rss, "APPROVED", PRESETS):
            saved = {"rss_url": CUSTOM}
            self.assertEqual(rss.describe({})["selected"], "auto")
            self.assertEqual(rss.describe(saved)["selected"], "custom")
            self.assertEqual(rss.selection(saved), saved)
            self.assertEqual([item.url for item in rss.candidates(saved, {})], [CUSTOM])
            self.assertEqual(rss.candidates({"rss_source": "second"}, saved), [SECOND])
            automatic = {"rss_source": "auto"}
            options = rss.saved_options(SECOND, automatic, saved)
            self.assertEqual(rss.candidates(automatic, options), [SECOND, FIRST])
            self.assertEqual(rss.custom_url(options), CUSTOM)
            self.assertEqual(rss.describe(options)["active"], "Second")
            self.assertNotIn("https:", str(rss.describe(options)))
        with patch.object(rss, "APPROVED", (FIRST,)):
            self.assertTrue(rss.describe(options)["unavailable"])
            self.assertEqual(rss.describe(options)["selected"], "custom")

    def test_preview_requires_explicit_choice_and_never_enters_automatic(self):
        info = rss.describe({})
        self.assertEqual(info["selected"], "")
        self.assertIsNone(info["active"])
        self.assertFalse(info["unavailable"])
        self.assertEqual([item["id"] for item in info["choices"] if item.get("preview")],
                         ["subsplease-all", "subsplease-1080p", "subsplease-720p"])
        self.assertNotIn("https:", str(info))
        for key in ("", "auto", "subsplease"):
            with self.assertRaises(rss.SourceError):
                rss.selection({"rss_source": key})
        previous = {"rss_url": CUSTOM}
        self.assertEqual(rss.describe(previous)["selected"], "custom")
        for source, suffix in zip(rss.MANUAL_PRESETS, ("", "?r=1080", "?r=720")):
            self.assertEqual(source.url, "https://subsplease.org/rss/" + suffix)
            options = rss.selection({"rss_source": source.key})
            self.assertEqual(rss.candidates(options, previous), [source])
            with self.assertRaises(rss.SourceError):
                rss.selection({**options, "rss_url": CUSTOM})
            previous = rss.saved_options(source, options, previous)
            self.assertEqual(rss.custom_url(previous), CUSTOM)
            self.assertEqual(rss.describe(previous)["active"], source.label)
            with patch.object(rss, "APPROVED", PRESETS):
                forged = {**previous, "rss_source": "auto"}
                self.assertTrue(rss.describe(forged)["unavailable"])
                self.assertEqual(rss.candidates({"rss_source": "auto"}, previous), list(PRESETS))
        with patch.object(rss, "MANUAL_PRESETS", ()):
            self.assertTrue(rss.describe(previous)["unavailable"])
            self.assertEqual(rss.describe(previous)["selected"], "custom")

    def test_preset_requests_use_only_server_urls_and_require_host_consent(self):
        path = "/api/subscriptions/enable"
        client = create_app().test_client()
        body = {"library_path": "/anime", "working_path": "/work", "rss_source": "auto",
                "legal_notice_accepted": True}
        headers = {"X-Action-Token": "local"}
        with patch.object(rss, "APPROVED", PRESETS), \
             patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="local"), \
             patch("anibase.web.api.subscription_routes.companion_bundle", return_value=Path(".")), \
             patch("anibase.web.api.subscription_routes.request_setup", return_value=True) as worker:
            self.assertEqual(client.post(path, json=body).status_code, 403)
            self.assertEqual(client.post(path, json=body, headers=headers,
                                         environ_overrides={"REMOTE_ADDR": "192.168.0.15"}).status_code, 403)
            for change in ({"rss_url": CUSTOM}, {"rss_source": "fake"}, {"rss_source": []},
                           {"rss_source": "custom"}, {"legal_notice_accepted": False}):
                response = client.post(path, json={**body, **change}, headers=headers)
                self.assertEqual(response.status_code, 400)
            worker.assert_not_called()
            result = client.post(path, json={**body, "rss_active": "forged"}, headers=headers)
            self.assertEqual(result.status_code, 202)
            worker.assert_called_once_with({"library_path": "/anime", "working_path": "/work", "rss_source": "auto"})
            worker.reset_mock()
            preview = {"rss_source": "subsplease-all", "legal_notice_accepted": True}
            for change in ({"legal_notice_accepted": False}, {"rss_url": CUSTOM}):
                self.assertEqual(client.post(path, json={**preview, **change}, headers=headers).status_code, 400)
            worker.assert_not_called()
            self.assertEqual(client.post(path, json=preview, headers=headers).status_code, 202)
            worker.assert_called_once_with({"rss_source": "subsplease-all"})

    def test_invalid_urls_and_transient_dns_retry(self):
        for value in ("http://example.org", "https://localhost/feed", "https://127.0.0.1",
                      "https://[::1]/", "https://example.org:bad", "https://user:pwd@example.org",
                      "https://example.org/#key", "https://example.org/invalid path"):
            with self.subTest(value=value), self.assertRaises(config.DownloadConfigurationError):
                config._verified_feed(value)
        with patch.object(config, "validate_external_provider_url", side_effect=[
                (True, CUSTOM, ""), (False, "", "dns"), (True, CUSTOM, "")]), \
             patch.object(config, "wait_for_shutdown", return_value=False) as wait:
            self.assertEqual(config._verified_feed(CUSTOM), CUSTOM)
            wait.assert_called_once_with(1)


class SonarrFeedTests(unittest.TestCase):
    def test_automatic_fallback_reuses_indexer_and_keeps_size_checks(self):
        schema = [{"implementation": "TorrentRssIndexer", "fields": [{"name": "baseUrl"}, {"name": "allowZeroSize"}]}]
        current = {"name": "AniBase RSS", "enableRss": True, "id": 42}
        call = Mock(side_effect=[schema, [current]])
        upsert = Mock(side_effect=[sonarr.SonarrDiagnosticError("sonarr_rss_rejected"), 42])
        self.assertEqual(sonarr._configure_rss(call, upsert, 3, FIRST.url, lambda: SECOND.url), 42)
        for attempt, expected in zip(upsert.call_args_list, PRESETS):
            kind, payload, prior = attempt.args
            self.assertEqual(kind, "indexer")
            self.assertIs(prior, current)
            self.assertEqual({f["name"]: f["value"] for f in payload["fields"]},
                             {"baseUrl": expected.url, "allowZeroSize": False})
            self.assertTrue(payload["enableRss"])
            self.assertFalse(payload["enableAutomaticSearch"])

    def test_no_switch_on_uncertain_write_or_conflict(self):
        schema = [{"implementation": "TorrentRssIndexer", "fields": [{"name": "baseUrl"}, {"name": "allowZeroSize"}]}]
        for records in ([], [{"name": "Outside", "enableRss": True}]):
            call = Mock(side_effect=[schema, records])
            upsert = Mock(side_effect=sonarr.SonarrDiagnosticError("sonarr_unreachable"))
            alternate = Mock()
            with self.assertRaises(sonarr.SonarrDiagnosticError):
                sonarr._configure_rss(call, upsert, 3, FIRST.url, alternate)
            self.assertEqual(upsert.call_count, 0 if records else 1)
            alternate.assert_not_called()

    def test_only_indexer_validation_errors_allow_fallback(self):
        for method, path, status, code in [
            ("POST", "indexer/test", 400, "sonarr_rss_rejected"),
            ("POST", "indexer", 400, "sonarr_rss_rejected"),
            ("PUT", "indexer/42", 400, "sonarr_rss_rejected"),
            ("POST", "indexer", 429, "sonarr_api_error"),
            ("POST", "downloadclient", 400, "sonarr_api_error"),
            ("POST", "indexer", 500, "sonarr_api_error"),
        ]:
            with self.subTest(status=status, path=path), sonarr._session("test") as session:
                with patch.object(session, "request") as request:
                    request.return_value.status_code = status
                    with self.assertRaises(sonarr.SonarrDiagnosticError) as error:
                        sonarr._exchange(session, sonarr._origin(18882) + "/" + path, method=method)
                    self.assertEqual(error.exception.code, code)

    def test_retry_is_limited_to_local_reads(self):
        error = sonarr.SonarrDiagnosticError("sonarr_unreachable")
        with patch.object(sonarr, "_exchange", side_effect=[error, [], error]) as exchange, \
             patch.object(sonarr, "wait_for_shutdown", return_value=False) as wait, \
             sonarr._configuration_api(18882, "test", time.monotonic() + 10) as (call, _):
            self.assertEqual(call("indexer"), [])
            with self.assertRaises(sonarr.SonarrDiagnosticError):
                call("indexer", method="POST", data={})
            self.assertEqual(exchange.call_count, 3)
            wait.assert_called_once_with(1)

    def test_health_reads_only_local_sonarr_and_redacts_diagnostics(self):
        profile = Path.cwd()
        identity = {"appName": "Sonarr", "appData": str(profile), "version": "4.0.20.3014"}
        entry = {"name": "AniBase RSS", "implementation": "TorrentRssIndexer", "enableRss": True}
        self.assertEqual(sonarr._rss_health([], []), "missing")
        self.assertEqual(sonarr._rss_health([entry], []), "configured")
        search = {"type": "warning", "source": "IndexerSearchCheck"}
        self.assertEqual(sonarr._rss_health([entry], [search]), "configured")
        self.assertEqual(sonarr._health_counts([search])["warning"], 1)
        checks = [{"type": "warning", "source": "IndexerStatusCheck", "message": "private diagnostic"}]
        self.assertEqual(sonarr._rss_health([entry], [search, *checks]), "warning")
        with sonarr_server([json_reply(value) for value in (identity, checks, [entry])]) as (port, calls):
            result = sonarr.probe_sonarr(port, "key", profile, check_rss=True)
        self.assertEqual(result["rss_state"], "warning")
        self.assertNotIn("private", str(result))
        self.assertEqual([path for path, _ in calls], ["/api/v3/system/status", "/api/v3/health", "/api/v3/indexer"])


class SourcePersistenceTests(unittest.TestCase):
    def test_backup_survives_restart_and_rejected_change_restores_prior_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            profile = root / "automatic-downloads"
            profile.mkdir()
            library, work = root / "anime", root / "work"
            library.mkdir()
            work.mkdir()
            folders = {"library_path": str(library.resolve()), "working_path": str(work.resolve())}
            config._write_state(profile, {"schema": 1, "revision": 1, "configured": True,
                                          "options": {**folders, "rss_url": CUSTOM}})
            (profile / "enabled.json").touch()

            def apply(*args, next_feed):
                self.assertEqual(args[4], "http://127.0.0.1/rss/first")
                self.assertEqual(next_feed(), "http://127.0.0.1/rss/second")
                args[-1]("indexer_id", 42)

            with patch.object(rss, "APPROVED", PRESETS), \
                 patch.object(config, "_STATE", {"state": "idle", "message": ""}), \
                 patch.object(config, "get_user_data_dir", return_value=temp), \
                 patch.object(config, "load_settings", return_value={"library_paths": [str(library)]}), \
                 patch.object(config, "_verified_feed", side_effect=lambda url: url), \
                 patch.object(companions, "claim_setup_profile", return_value=profile), \
                 patch.object(companions, "activate", return_value=True), \
                 patch.object(companions, "setup_connection", return_value=(profile, 18882, "test", 18881, "pw")), \
                 patch.object(companions, "companions_running", return_value=True), \
                 patch.object(config, "_wait_for_sonarr"), patch.object(config, "configure_qbittorrent"), \
                 patch.object(config.rss_bridge, "ensure", side_effect=lambda *args: f"http://127.0.0.1/rss/{args[-1].key}"), \
                 patch.object(config, "configure_sonarr", side_effect=apply) as configure:
                config._configure({**folders, "rss_source": "auto"})
                saved = config._read_state(profile)
                self.assertTrue(saved["configured"])
                self.assertTrue(saved["matched_rss"])
                self.assertEqual(saved["options"]["rss_active"], "second")
                self.assertEqual(saved["options"]["rss_url"], SECOND.url)
                self.assertEqual(saved["resources"]["indexer_id"], 42)
                self.assertEqual(config.configuration_status()["options"]["rss_url"], CUSTOM)
                self.assertEqual(config.configuration_status()["rss"]["active"], "Second")
                configure.side_effect = sonarr.SonarrDiagnosticError("sonarr_rss_rejected")
                config._configure({**folders, "rss_source": "first"})
                self.assertEqual(config._read_state(profile), saved)
                (profile / "enabled.json").unlink()
                with patch.object(companions, "deactivate") as stop:
                    config._configure({**folders, "rss_source": "first"})
                    stop.assert_called_once_with()
                    self.assertEqual(config.configuration_status()["state"], "paused")
                    self.assertEqual(config._read_state(profile), saved)
                with patch.object(rss, "APPROVED", (FIRST,)):
                    with self.assertRaises(companions.CompanionSetupError):
                        config.validate_saved_storage(profile)
