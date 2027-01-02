import json
import os
import re
import socket
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from anibase.background import join_background_jobs
from anibase.desktop import companions, subscriptions
from anibase.desktop import download_configuration as configuration
from anibase.desktop.download_setup import DownloadPathError, inspect_download_paths, plan_download_paths
from anibase.desktop.rss_sources import Source
from anibase.integrations import qbittorrent
from anibase.integrations.qbittorrent import (
    QBittorrentSetupError,
    configure_qbittorrent,
)
from anibase.integrations.sonarr import (
    RELEASE_PROFILE_REVISION,
    SonarrDiagnosticError,
    _RELEASE_FORMATS,
    _configuration_matches,
    _managed_record,
    probe_sonarr,
    queue_records,
    series_api,
)
from anibase.web import create_app

_KEY = "a" * 64


@contextmanager
def sonarr_server(responses):
    calls = []
    replies = iter(responses)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            calls.append((self.path, self.headers.get("X-Api-Key")))
            status, headers, data = next(replies, (500, {}, b""))
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield server.server_port, calls
        finally:
            server.shutdown()
            thread.join(timeout=2)


def json_reply(data):
    return 200, {"Content-Type": "application/json"}, json.dumps(data).encode()


class SonarrDiagnosticsTests(unittest.TestCase):
    def test_queue_rejects_partial_changed_or_repeated_pages(self):
        first = {"page": 1, "totalRecords": 101, "records": [{"id": i} for i in range(100)]}
        second = {"page": 2, "totalRecords": 101, "records": [{"id": 100}]}
        for change in ({"page": 1}, {"totalRecords": 102}, {"records": []},
                       {"records": [{"id": 0}]}, {"records": [{}]}):
            with self.subTest(change=change), self.assertRaises(SonarrDiagnosticError):
                queue_records(Mock(side_effect=[first, {**second, **change}]))
        for change in ({"totalRecords": 1001}, {"records": first["records"][:-1]}):
            with self.assertRaises(SonarrDiagnosticError):
                queue_records(Mock(side_effect=[{**first, **change}]))
        call = Mock(side_effect=[first, second])
        self.assertEqual(len(queue_records(call, series_id=7)), 101)
        self.assertEqual([item.kwargs["query"] for item in call.call_args_list],
                         [{"page": page, "pageSize": 100, "seriesIds": 7} for page in (1, 2)])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name) / "sonarr"
        self.profile.mkdir()
        self.status = {"version": "4.0.20.3014", "appName": "Sonarr", "appData": str(self.profile)}

    def test_provider_readback_accepts_sonarr_password_mask_only_for_password(self):
        expected = {"fields": [{"name": "password", "value": "fixture"}, {"name": "host", "value": "127.0.0.1"}]}
        stored = {"fields": [{"name": "password", "value": "********"}, expected["fields"][1]]}
        self.assertTrue(_configuration_matches(stored, expected))
        stored["fields"][1] = {"name": "host", "value": "********"}
        self.assertFalse(_configuration_matches(stored, expected))

    def test_release_title_scores_indonesian_then_english_and_keeps_unlabeled_fallback(self):
        def score(title, resolution):
            return sum(points for _, implementation, value, points in _RELEASE_FORMATS
                       if (resolution == value if implementation == "ResolutionSpecification" else re.search(value, title)))

        self.assertGreater(score("Show S01E01 720p SubIndo", 720), score("Show S01E01 1080p EngSub", 1080))
        self.assertGreater(score("Show S01E01 720p English Subs", 720), score("Show S01E01 1080p", 1080))
        self.assertEqual(score("Show S01E01 720p English Audio", 720), 0)
        for marker in ("[Batch]", "Season Pack", "Complete Season", "(01-12)", "[01~24]",
                       "S01E01-E12", "S01E01E02", "S01E01-02", "01-12"):
            with self.subTest(marker=marker):
                self.assertLess(score(f"Show {marker} (1080p) Sub Indo Eng Sub", 1080), 0)
        for single in ("Show S01E01 - 1080p", "Show - 1225 (1080p)", "Show - 12v2 (1080p)"):
            self.assertEqual(score(single, 1080), 1)

    def test_checks_identity_and_health_over_loopback(self):
        checks = [{"type": "warning", "message": "private diagnostic"}, {"type": "error"}]
        with sonarr_server([json_reply(self.status), json_reply(checks)]) as (port, calls), \
             patch.dict(os.environ, HTTP_PROXY="http://127.0.0.1:1", NO_PROXY=""):
            result = probe_sonarr(port, _KEY, self.profile)
        self.assertEqual(calls, [("/api/v3/system/status", _KEY), ("/api/v3/health", _KEY)])
        self.assertEqual(result, {"version": "4.0.20.3014", "health": {"ok": 0, "notice": 0, "warning": 1, "error": 1}})

    def test_does_not_read_health_from_another_profile(self):
        for status in (dict(self.status, appData=str(self.profile.parent)), dict(self.status, version="3.1.0")):
            with self.subTest(status=status), sonarr_server([json_reply(status)]) as (port, calls):
                with self.assertRaises(SonarrDiagnosticError) as caught:
                    probe_sonarr(port, _KEY, self.profile)
                self.assertEqual(caught.exception.code, "sonarr_wrong_instance")
                self.assertEqual(len(calls), 1)

    def test_rejects_redirects_auth_failures_and_unreadable_responses(self):
        cases = (
            ((302, {"Location": "/redirect"}, b""), "sonarr_api_error"),
            ((401, {}, b""), "sonarr_auth_failed"),
            ((429, {}, b""), "sonarr_api_error"),
            ((200, {}, b"not JSON"), "sonarr_invalid_response"),
            ((200, {}, b" " * (257 * 1024)), "sonarr_invalid_response"),
        )
        for response, expected in cases:
            with self.subTest(expected=expected), sonarr_server([response]) as (port, calls):
                with self.assertRaises(SonarrDiagnosticError) as caught:
                    probe_sonarr(port, _KEY, self.profile)
                self.assertEqual(caught.exception.code, expected)
                self.assertEqual(len(calls), 1)

    def test_episode_lookup_preserves_not_found_and_service_error_status(self):
        replies = [json_reply(self.status), (404, {}, b""), (503, {}, b"")]
        with sonarr_server(replies) as (port, calls), series_api(port, _KEY, self.profile) as call:
            for status in (404, 503):
                with self.assertRaises(SonarrDiagnosticError) as caught:
                    call("episode/11")
                self.assertEqual(caught.exception.code, "sonarr_api_error")
                self.assertEqual(caught.exception.status_code, status)
        self.assertEqual([path for path, _ in calls],
                         ["/api/v3/system/status", "/api/v3/episode/11", "/api/v3/episode/11"])

    def test_timeout_reports_unreachable_without_request_details(self):
        with patch.object(requests.Session, "get", side_effect=requests.Timeout(_KEY)):
            with self.assertRaises(SonarrDiagnosticError) as caught:
                probe_sonarr(18982, _KEY, self.profile)
        self.assertEqual(caught.exception.code, "sonarr_unreachable")
        self.assertNotIn(_KEY, str(caught.exception))


class DownloadSetupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.library = self.base / "Anime"
        self.working = self.base / "Work"
        self.library.mkdir()
        self.working.mkdir()
        self.settings = {"library_paths": [str(self.library)], "lan_access_enabled": True}
        self.profile = self.base / "automatic-downloads"
        self.work_default = self.base / "AniBase Downloads"

    def test_preflight_plans_one_library_without_creating_anything(self):
        with patch.object(configuration, "get_user_data_dir", return_value=str(self.base)):
            result = configuration.preflight_setup(self.settings, {})
        self.assertEqual(result["library_path"], str(self.library.resolve()))
        self.assertEqual(result["working_path"], str(self.work_default.resolve()))
        self.assertTrue(result["create_working_folder"])
        self.assertTrue(result["same_volume"])
        self.assertFalse(self.profile.exists())
        self.assertFalse(self.work_default.exists())

    def test_setup_requires_selection_for_multiple_libraries_and_preserves_saved_paths(self):
        paths = [str(self.library), str(self.working)]
        for roots in ([], paths):
            with self.assertRaises(DownloadPathError) as caught:
                plan_download_paths({"library_paths": roots}, {}, {})
            self.assertEqual(caught.exception.code, "library_required")
        options = {"library_path": paths[1]}
        result = plan_download_paths({"library_paths": paths}, options, {})
        self.assertEqual(result["library_path"], str(self.working.resolve()))
        self.assertFalse(self.work_default.exists())
        old = {"library_path": paths[0], "working_path": paths[1]}
        retained = plan_download_paths(self.settings, {}, old)
        self.assertEqual(retained["working_path"], str(self.working.resolve()))
        self.assertFalse(retained["create_working_folder"])

    def test_default_folder_protects_other_roots_disk_and_existing_content(self):
        for key in ("movie_path", "auto_import_downloads_path"):
            with self.subTest(key=key), self.assertRaises(DownloadPathError) as caught:
                plan_download_paths({**self.settings, key: str(self.work_default / "other")}, {}, {})
            self.assertEqual(caught.exception.code, "folder_overlap")
        with patch("anibase.desktop.download_setup.shutil.disk_usage", return_value=Mock(free=0)), \
             self.assertRaises(DownloadPathError) as caught:
            plan_download_paths(self.settings, {}, {})
        self.assertEqual(caught.exception.code, "disk_full")
        self.assertFalse(self.work_default.exists())
        self.work_default.mkdir()
        (self.work_default / "mine").touch()
        with self.assertRaises(DownloadPathError) as caught:
            plan_download_paths(self.settings, {}, {})
        self.assertEqual(caught.exception.code, "folder_taken")
        self.assertEqual(list(self.work_default.iterdir()), [self.work_default / "mine"])

    def test_auto_working_folder_refuses_symlinks(self):
        try:
            self.work_default.symlink_to(self.working, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Directory symlinks are unavailable")
        with self.assertRaises(DownloadPathError):
            plan_download_paths(self.settings, {}, {})
        self.assertEqual(list(self.working.iterdir()), [])

    def test_worker_creates_once_and_retry_reuses_folder_and_revision(self):
        self.profile.mkdir()
        feed = Source("custom", "Custom RSS", "https://example.com/feed")
        with patch.object(configuration, "load_settings", return_value=self.settings):
            _, work, state = configuration._prepare_configuration(self.profile, {}, feed)
            self.assertEqual(work, self.work_default.resolve())
            self.assertTrue((work / "complete").is_dir())
            self.assertTrue((work / "incomplete").is_dir())
            existing = work / "incomplete" / "partial"
            existing.touch()
            state["resources"]["working_folder"] = True
            configuration._write_state(self.profile, state)
            _, again, retry = configuration._prepare_configuration(self.profile, {}, feed)
            self.assertEqual((again, retry["revision"]), (work, state["revision"]))
            with self.assertRaises(DownloadPathError) as caught:
                configuration._prepare_configuration(self.profile, {"working_path": str(self.working)}, feed)
            self.assertEqual(caught.exception.code, "folder_locked")
            self.assertTrue(existing.is_file())

    def test_library_switch_preserves_subscription_paths_and_rechecks_before_writing(self):
        self.profile.mkdir()
        other = self.base / "Other"
        other.mkdir()
        settings = {"library_paths": [str(self.library), str(other)]}
        source = Source("custom", "Custom RSS", "https://example.com/feed")
        options = {"library_path": str(self.library), "working_path": str(self.working), "rss_url": source.url}
        saved = {"schema": 1, "revision": 4, "configured": True, "matched_rss": True,
                 "options": options, "resources": {"quality_profile_id": 8}}
        configuration._write_state(self.profile, saved)
        link = {"keys": ["anilist:12"], "title": "Example", "tvdb_id": 123, "season": 1,
                "series_id": 11, "path": str(self.library / "Example")}
        change = {**options, "library_path": str(other), "legal_notice_accepted": True}
        headers = {"X-Action-Token": "host"}
        with patch.object(configuration, "get_user_data_dir", return_value=str(self.base)), \
             patch.object(configuration, "load_settings", return_value=settings), \
             patch("anibase.web.api.subscription_routes.load_settings", return_value=settings), \
             patch("anibase.web.api.subscription_routes.companion_bundle", return_value=self.base), \
             patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="host"), \
             patch.object(configuration, "_enqueue") as enqueue, \
             patch.object(subscriptions, "pending_changes", threading.Event()):
            client = create_app().test_client()
            for phase in ("active", "adding", "removing"):
                subscriptions._save(self.profile, [{**link, "phase": phase}])
                for action in ("preflight", "enable", "retry"):
                    with self.subTest(phase=phase, action=action):
                        response = client.post("/api/subscriptions/" + action, headers=headers, json=change)
                        self.assertEqual(response.status_code, 400)
                        self.assertEqual(response.json["error"], "library_in_use")
                with self.assertRaisesRegex(DownloadPathError, "original library"):
                    configuration._prepare_configuration(self.profile, change, source)
                self.assertEqual(configuration._read_state(self.profile), saved)
                self.assertEqual(configuration.preflight_setup(settings, {})["library_path"], str(self.library))
            enqueue.assert_not_called()
            self.assertEqual(list(self.working.iterdir()), [])
            inactive = {**link, "phase": "inactive"}
            subscriptions._save(self.profile, [inactive])
            _, work, updated = configuration._prepare_configuration(self.profile, change, source)
            self.assertEqual(work, self.working)
            self.assertEqual(updated["revision"], 5)
            self.assertEqual(updated["options"]["library_path"], str(other))
            self.assertEqual(subscriptions._read(self.profile), [inactive])

    def test_pause_remembers_notice_without_granting_startup(self):
        self.profile.mkdir()
        configuration._write_state(self.profile, {"schema": 1, "configured": True, "options": {
            "library_path": str(self.library), "working_path": str(self.working),
        }})
        with patch.object(configuration, "get_user_data_dir", return_value=str(self.base)), \
             patch.object(companions, "get_user_data_dir", return_value=str(self.base)), \
             patch.object(companions, "_claim_profile"), patch.object(companions, "stop") as stop, \
             patch.object(companions, "companion_bundle", return_value=self.base), \
             patch.object(configuration, "_STATE", {"state": "idle", "message": ""}):
            self.assertFalse(configuration.configuration_status()["notice_accepted"])
            (self.profile / "enabled.json").write_text(json.dumps({"schema": 1, "legal_notice_accepted": True}))
            companions.deactivate()
            stop.assert_called_once_with()
            status = configuration.configuration_status()
            self.assertEqual(status["state"], "paused")
            self.assertTrue(status["notice_accepted"])
            self.assertTrue(status["working_locked"])
            self.assertFalse(status["enabled"])
            self.assertFalse(companions.start())
            (self.profile / "notice-accepted.json").write_text('{"schema":1,"legal_notice_accepted":1}')
            self.assertFalse(configuration.configuration_status()["notice_accepted"])

    def test_quick_setup_api_requires_consent_and_ignores_client_folder_creation_flags(self):
        client = create_app().test_client()
        headers = {"X-Action-Token": "host"}
        payload = {"rss_url": "https://example.com/feed", "create_working_folder": True}
        with patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="host"), \
             patch("anibase.web.api.subscription_routes.load_settings", return_value=self.settings), \
             patch("anibase.web.api.subscription_routes.companion_bundle", return_value=self.base), \
             patch.object(configuration, "get_user_data_dir", return_value=str(self.base)), \
             patch("anibase.web.api.subscription_routes.request_setup", return_value=True) as schedule:
            preview = client.post("/api/subscriptions/preflight", headers=headers, json={})
            self.assertEqual(preview.get_json()["folders"]["working_path"], str(self.work_default.resolve()))
            path = "/api/subscriptions/enable"
            self.assertEqual(client.post(path, headers=headers, json=payload).status_code, 400)
            payload["legal_notice_accepted"] = True
            self.assertEqual(client.post(path, headers=headers, json={**payload, "working_path": []}).status_code, 400)
            schedule.assert_not_called()
            self.assertEqual(client.post(path, headers=headers, json=payload).status_code, 202)
            schedule.assert_called_once_with({"rss_url": payload["rss_url"]})
            self.assertFalse(self.work_default.exists())
            self.assertFalse(self.profile.exists())

    def test_existing_library_and_working_folders_are_inspected(self):
        result = inspect_download_paths(self.settings, str(self.library), str(self.working))
        self.assertEqual(result["working_path"], str(self.working.resolve()))
        self.assertTrue(result["same_volume"])
        self.assertGreater(result["library_free_bytes"], 0)
        self.assertEqual(list(self.working.iterdir()), [])

    def test_rejects_missing_unconfigured_and_nested_folders(self):
        nested = self.library / "Nested"
        nested.mkdir()
        cases = (
            (self.working, self.library, "library_not_configured"),
            (self.library, self.base / "Missing", "folder_unavailable"),
            (self.library, nested, "folder_overlap"),
            (self.library, self.base, "folder_overlap"),
            (self.library, "relative", "invalid_path"),
        )
        for root, work, reason in cases:
            with self.subTest(root=root, work=work):
                with self.assertRaises(DownloadPathError) as caught:
                    inspect_download_paths(self.settings, str(root), str(work))
                self.assertEqual(caught.exception.code, reason)
        self.assertFalse((self.base / "Missing").exists())

    def test_rejects_canonical_overlap_with_movie_or_auto_import(self):
        alias = self.base / "Alias"
        try:
            alias.symlink_to(self.working, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Directory symlinks are unavailable")
        for key in ("movie_path", "auto_import_downloads_path"):
            with self.subTest(key=key), self.assertRaises(DownloadPathError) as caught:
                inspect_download_paths({**self.settings, key: str(alias)}, str(self.library), str(self.working))
            self.assertEqual(caught.exception.code, "folder_overlap")

    def test_no_space_is_a_preflight_error(self):
        with patch("anibase.desktop.download_setup.shutil.disk_usage", return_value=Mock(free=0)), \
             self.assertRaises(DownloadPathError) as caught:
            inspect_download_paths(self.settings, str(self.library), str(self.working))
        self.assertEqual(caught.exception.code, "disk_full")

    def test_preferences_and_startup_agree_on_active_library_overlaps(self):
        options = {"library_path": str(self.library), "working_path": str(self.working)}
        configuration._write_state(self.profile, {"schema": 1, "options": options})
        (self.profile / "enabled.json").touch()
        nested = self.library / "Nested"
        nested.mkdir()
        extra, movies, inbox = [self.base / name for name in ("Extra", "Movies", "Inbox")]
        for folder in (extra, movies, inbox):
            folder.mkdir()
        valid = {
            "library_paths": [str(self.library), str(extra)],
            "movie_path": str(movies),
            "auto_import_downloads_path": str(inbox),
        }
        client = create_app().test_client()
        with patch.object(configuration, "get_user_data_dir", return_value=str(self.base)), \
             patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.settings.get_action_token", return_value="host"), \
             patch("anibase.web.routes_api.load_settings", return_value=self.settings), \
             patch("anibase.web.routes_api.save_settings") as save, \
             patch("anibase.web.routes_api.apply_settings"), \
             patch("anibase.web.routes_api.reconfigure_library_observer"), \
             patch("anibase.web.routes_api.start_auto_import_worker"), \
             patch("anibase.web.api.settings_routes.queue_settings_library_sync"):
            cases = (
                ("movie_path", str(nested), "Movie"),
                ("auto_import_downloads_path", str(nested), "Auto Import"),
                ("library_paths", [str(self.library), str(nested)], "another library root"),
            )
            for key, value, label in cases:
                with self.subTest(key=key):
                    conflict = {**valid, key: value}
                    with patch.object(configuration, "load_settings", return_value=conflict):
                        with self.assertRaisesRegex(companions.CompanionSetupError, label):
                            configuration.validate_saved_storage(self.profile)
                    response = client.post("/settings", data=conflict, headers={"X-Action-Token": "host"})
                    self.assertEqual(response.status_code, 302)
                    self.assertIn("storage_error=", response.location)
                    save.assert_not_called()
            with patch.object(configuration, "load_settings", return_value=valid):
                self.assertEqual(configuration.validate_saved_storage(self.profile), options)
            self.assertEqual(client.post("/settings", data=valid, headers={"X-Action-Token": "host"}).location,
                             "/settings?saved=1")
            save.assert_called_once()

    def test_routes_preserve_host_and_action_token_requirements(self):
        app = create_app()
        app.config.update(TESTING=True)
        client = app.test_client()
        with patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch.object(configuration, "get_user_data_dir", return_value=str(self.base)), \
             patch("anibase.web.helpers.load_settings", return_value=self.settings), \
             patch("anibase.settings.get_action_token", return_value="local-token"), \
             patch("anibase.web.api.subscription_routes.companion_bundle", return_value=self.base), \
             patch("anibase.web.api.subscription_routes.load_settings", return_value=self.settings):
            headers = {"X-Action-Token": "local-token"}
            request = {"library_path": str(self.library), "working_path": str(self.working)}
            for operation in ("status", "preflight"):
                path = f"/api/subscriptions/{operation}"
                blocked = client.post(path, json=request, headers=headers, environ_overrides={"REMOTE_ADDR": "192.168.1.9"})
                self.assertEqual(blocked.status_code, 403)
                self.assertEqual(blocked.get_json()["error"], "host_only")
                self.assertEqual(blocked.headers["Cache-Control"], "no-store")
                self.assertEqual(client.post(path, json=request).get_json()["error"], "invalid_action_token")
                self.assertEqual(client.post(path, json=[], headers=headers).status_code, 400)
                self.assertEqual(client.get(path).status_code, 405)
            response = client.post("/api/subscriptions/preflight", json=request, headers=headers)
            self.assertTrue(response.get_json()["ok"])
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            with patch("anibase.web.api.subscription_routes.sonarr_status", return_value={"state": "disabled"}):
                status = client.post("/api/subscriptions/status", json={}, headers=headers)
                self.assertEqual(status.get_json()["sonarr"], {"state": "disabled"})
                self.assertIn("setup", status.get_json())

    def test_managed_entries_reuse_previous_ids_and_reject_duplicates(self):
        for suffix in ("RSS", "qBittorrent", "1080p / 720p"):
            current = {"id": 7, "name": f"AniBase {suffix}"}
            legacy = {"id": 5, "name": f"AniBase Complete {suffix}"}
            self.assertIs(_managed_record([legacy], current["name"]), legacy)
            self.assertIs(_managed_record([current], current["name"]), current)
            with self.assertRaises(SonarrDiagnosticError):
                _managed_record([current, legacy], current["name"])

    def test_status_distinguishes_availability_activation_and_owned_sonarr(self):
        with patch.object(companions, "get_user_data_dir", return_value=str(self.base)), \
             patch.object(companions, "companion_bundle") as bundle, \
             patch.object(companions, "_PROCESSES", {}), \
             patch.object(companions, "_STOP", threading.Event()), \
             patch.object(companions, "start") as start:
            bundle.return_value = None
            self.assertEqual(companions.sonarr_status()["error"], "missing_companions")
            bundle.return_value = self.base
            self.assertEqual(companions.sonarr_status(), {"state": "disabled"})
            self.assertFalse((self.base / "complete").exists())
            profile = self.base / "complete"
            profile.mkdir()
            (profile / "enabled.json").write_text('{"schema": 1, "legal_notice_accepted": true}', encoding="utf-8")
            self.assertEqual(companions.sonarr_status(), {"state": "stopped"})
            companions._PROCESSES["sonarr"] = Mock(**{"poll.return_value": None})
            (profile / "sonarr-api-key.json").write_text(json.dumps({"api_key": _KEY}), encoding="utf-8")
            status = {"appName": "Sonarr", "appData": str(profile / "sonarr"), "version": "4.0.20.3014"}
            with sonarr_server([json_reply(status), json_reply([])]) as (port, _), \
                 patch.dict(companions._PORTS, sonarr=port):
                result = companions.sonarr_status()
            self.assertEqual(result["state"], "connected")
            self.assertNotIn(_KEY, json.dumps(result))
            start.assert_not_called()

    def test_status_skips_an_already_active_probe(self):
        process = Mock(**{"poll.return_value": None})
        with patch.object(companions, "companion_bundle", return_value=self.base), \
             patch.object(companions, "_is_enabled", return_value=True), \
             patch.object(companions, "_read_api_key", return_value=_KEY), \
             patch.object(companions, "_PROCESSES", {"sonarr": process}), \
             patch.object(companions, "_STOP", threading.Event()), \
             patch.object(companions, "probe_sonarr") as probe, companions._SONARR_PROBE_LOCK:
            self.assertEqual(companions.sonarr_status(), {"state": "checking"})
        probe.assert_not_called()

    def test_activation_requires_consent_and_queues_only_expected_inputs(self):
        client = create_app().test_client()
        values: dict[str, str | bool] = {
            "library_path": str(self.library), "working_path": str(self.working),
            "rss_url": "https://example.com/feed", "legal_notice_accepted": "false", "password": "ignored",
        }
        headers = {"X-Action-Token": "local-token"}
        with patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.web.helpers.load_settings", return_value=self.settings), \
             patch("anibase.settings.get_action_token", return_value="local-token"), \
             patch("anibase.web.api.subscription_routes.companion_bundle", return_value=self.base), \
             patch("anibase.web.api.subscription_routes.request_setup", return_value=True) as schedule, \
             patch("anibase.web.api.subscription_routes.request_pause", return_value=True) as pause:
            blocked = client.post("/api/subscriptions/enable", json=values, headers=headers)
            self.assertEqual(blocked.get_json()["error"], "acceptance_required")
            schedule.assert_not_called()
            values["legal_notice_accepted"] = True
            enabled = client.post("/api/subscriptions/enable", json=values, headers=headers)
            self.assertEqual(enabled.status_code, 202)
            schedule.assert_called_once_with({key: values[key] for key in ("library_path", "working_path", "rss_url")})
            self.assertEqual(client.post("/api/subscriptions/retry", json=values, headers=headers).status_code, 202)
            self.assertEqual(client.post("/api/subscriptions/disable", json={}, headers=headers).status_code, 202)
            pause.assert_called_once()
            for path in ("enable", "retry", "disable"):
                denied = client.post(f"/api/subscriptions/{path}", json=values, headers=headers,
                                     environ_overrides={"REMOTE_ADDR": "192.168.1.20"})
                self.assertEqual(denied.status_code, 403)

    def test_worker_persists_partial_progress_and_reconciles_on_retry(self):
        from time import monotonic

        profile = self.base / "complete"
        profile.mkdir()
        options = {"library_path": str(self.library.resolve()), "working_path": str(self.working.resolve()),
                   "rss_url": "https://example.com/feed"}

        def provision(*args, next_feed=None):
            self.assertIsNone(next_feed)
            self.assertEqual(args[4], "http://127.0.0.1/rss/fixture")
            progress = args[-1]
            progress("root_folder_id", 7)
            if sonarr.call_count == 1:
                raise SonarrDiagnosticError("sonarr_rss_rejected")
            for name, identifier in (("quality_profile_id", 9), ("download_client_id", 12), ("indexer_id", 21)):
                progress(name, identifier)
            return {"version": "4.0.20.3014", "health": {}}

        with patch.object(configuration, "_STATE", {"state": "idle", "message": ""}), \
             patch.object(configuration, "get_user_data_dir", return_value=str(self.base)), \
             patch.object(configuration, "load_settings", return_value=self.settings), \
             patch.object(configuration, "validate_external_provider_url", return_value=(True, options["rss_url"], "")), \
             patch.object(companions, "claim_setup_profile", return_value=profile), \
             patch.object(companions, "activate", return_value=True), \
             patch.object(companions, "setup_connection", return_value=(profile / "sonarr", 18982, _KEY, 18981, "secret")), \
             patch.object(companions, "companions_running", return_value=True), \
             patch.object(configuration, "_wait_for_sonarr"), \
             patch.object(configuration, "configure_qbittorrent") as qbit, \
             patch.object(configuration.rss_bridge, "ensure", return_value="http://127.0.0.1/rss/fixture"), \
             patch.object(configuration, "configure_sonarr", side_effect=provision) as sonarr:
            self.assertTrue(configuration.request_setup(options))
            self.assertTrue(join_background_jobs(monotonic() + 4))
            saved = configuration._read_state(profile)
            self.assertFalse(saved["configured"])
            self.assertEqual(saved["resources"]["root_folder_id"], 7)
            self.assertEqual(configuration.configuration_status()["state"], "error")
            self.assertTrue(configuration.auto_import_conflicts(str(self.working / "complete")))
            self.assertTrue(configuration.request_setup(options))
            self.assertTrue(join_background_jobs(monotonic() + 4))
            complete = configuration._read_state(profile)
            self.assertTrue(complete["configured"])
            self.assertEqual(complete["revision"], saved["revision"])
            self.assertEqual(complete["resources"]["indexer_id"], 21)
            self.assertNotIn("secret", (profile / configuration._STATE_FILE).read_text())
            self.assertEqual(qbit.call_count, 2)
            self.assertTrue((self.working / "complete").is_dir())
            self.assertTrue((self.working / "incomplete").is_dir())

    def test_existing_profile_upgrades_in_background_and_preserves_configuration(self):
        from time import monotonic

        profile = self.base / "complete"
        profile.mkdir()
        saved = {"schema": 1, "options": {"rss_url": "https://example.com/feed"}, "configured": True, "matched_rss": True,
                 "release_profile_revision": 1,
                 "revision": 3, "resources": {"quality_profile_id": 7, "download_client_id": 9}}
        configuration._write_state(profile, saved)
        with patch.object(configuration, "_STATE", {"state": "idle", "message": ""}), \
             patch.object(configuration, "_RESUME_ATTEMPTED", False), \
             patch.object(companions, "sonarr_connection", return_value=(profile / "sonarr", 18982, _KEY)), \
             patch.object(configuration, "_wait_for_sonarr"), \
             patch.object(configuration, "update_release_profile") as update, \
             patch.object(configuration, "configure_sonarr") as full_setup:
            configuration.resume_pending_setup(profile)
            self.assertTrue(join_background_jobs(monotonic() + 4))
            self.assertEqual(configuration._read_state(profile), {**saved, "release_profile_revision": RELEASE_PROFILE_REVISION})
            self.assertEqual(update.call_args.args[:4], (18982, _KEY, profile / "sonarr", 7))
            full_setup.assert_not_called()
            configuration.resume_pending_setup(profile)
            self.assertEqual(update.call_count, 1)

    def test_qbittorrent_reuses_migrated_secure_profile(self):
        profile = self.base / "qbittorrent"
        conf = profile / "qBittorrent" / "config" / "qBittorrent.conf"
        conf.parent.mkdir(parents=True)
        content = ("[WebUI]\nAddress=127.0.0.1\nUsername=anibase\nLocalHostAuth=true\n"
                   "Password_PBKDF2=fixture\n")
        conf.write_text(content, encoding="utf-8")
        with patch.object(companions, "_qbittorrent_password") as password:
            companions._prepare_qbittorrent(profile)
        password.assert_called_once_with(profile)
        self.assertEqual(conf.read_text(encoding="utf-8"), content)
        conf.write_text(content.replace("127.0.0.1", "0.0.0.0"), encoding="utf-8")
        with self.assertRaises(ValueError):
            companions._prepare_qbittorrent(profile)

    def test_qbittorrent_requires_cookie_for_empty_login_response(self):
        with patch("anibase.integrations.qbittorrent._request", return_value=b"") as request:
            with self.assertRaisesRegex(QBittorrentSetupError, "rejected the managed login"):
                configure_qbittorrent(18981, "fixture", self.working, 100)
        request.assert_called_once()

    def test_qbittorrent_setup_waits_for_webui_before_authenticating(self):
        replies = [qbittorrent.QBittorrentUnreachable("WebUI starting"), b"Ok.", b"v5.3.1",
                   b'{"web_ui_address":"127.0.0.1","bypass_local_auth":false}']
        with patch.object(qbittorrent, "_request", side_effect=replies) as request, \
                patch.object(qbittorrent, "wait_for_shutdown", return_value=False), \
                patch.object(requests, "Session") as session:
            session.return_value.__enter__.return_value.cookies = {"SID": "fixture"}
            with qbittorrent._authenticated_api(18981, "fixture", time.monotonic() + 15, wait_for_startup=True):
                pass

        self.assertEqual([call.args[3] for call in request.call_args_list],
                         ["auth/login", "auth/login", "app/version", "app/preferences"])

    @unittest.skipIf(os.name == "nt", "Unix socket port reuse")
    def test_companion_port_can_reopen_after_webui_connections_close(self):
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            listener.listen()
            self.assertFalse(companions._available(port))
            with socket.create_connection(("127.0.0.1", port), timeout=2) as client:
                connection, _ = listener.accept()
                connection.close()
                self.assertEqual(client.recv(1), b"")
        self.assertTrue(companions._available(port))

    def test_preferences_protect_managed_storage_when_enabled_or_paused(self):
        profile = self.base / "complete"
        options = {"library_path": str(self.library), "working_path": str(self.working)}
        configuration._write_state(profile, {"schema": 1, "options": options})
        marker = profile / "enabled.json"
        marker.touch()
        with patch.object(configuration, "get_user_data_dir", return_value=str(self.base)):
            configuration.validate_settings_storage(self.settings)
            with self.assertRaisesRegex(configuration.DownloadConfigurationError, "Pause Automatic Downloads"):
                configuration.validate_settings_storage({"library_paths": []})
            marker.unlink()
            configuration.validate_settings_storage({"library_paths": []})
            for name, value in (
                ("library_paths", [str(self.working)]),
                ("movie_path", str(self.working.parent)),
                ("auto_import_downloads_path", str(self.working / "complete")),
            ):
                with self.subTest(setting=name), self.assertRaisesRegex(
                    configuration.DownloadConfigurationError, "must stay separate",
                ):
                    configuration.validate_settings_storage({**self.settings, name: value})
