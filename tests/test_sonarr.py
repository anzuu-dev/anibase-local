import json
import os
import tempfile
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from anibase.desktop import companions
from anibase.desktop.complete_setup import CompletePathError, inspect_complete_paths
from anibase.integrations.sonarr import SonarrDiagnosticError, probe_sonarr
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
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name) / "sonarr"
        self.profile.mkdir()
        self.status = {"version": "4.0.20.3014", "appName": "Sonarr", "appData": str(self.profile)}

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

    def test_timeout_reports_unreachable_without_request_details(self):
        with patch.object(requests.Session, "get", side_effect=requests.Timeout(_KEY)):
            with self.assertRaises(SonarrDiagnosticError) as caught:
                probe_sonarr(18982, _KEY, self.profile)
        self.assertEqual(caught.exception.code, "sonarr_unreachable")
        self.assertNotIn(_KEY, str(caught.exception))


class CompleteSetupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.library = self.base / "Anime"
        self.working = self.base / "Work"
        self.library.mkdir()
        self.working.mkdir()
        self.settings = {"library_paths": [str(self.library)], "lan_access_enabled": True}

    def test_existing_library_and_working_folders_are_inspected(self):
        result = inspect_complete_paths(self.settings, str(self.library), str(self.working))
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
                with self.assertRaises(CompletePathError) as caught:
                    inspect_complete_paths(self.settings, str(root), str(work))
                self.assertEqual(caught.exception.code, reason)
        self.assertFalse((self.base / "Missing").exists())

    def test_rejects_canonical_overlap_with_movie_or_auto_import(self):
        alias = self.base / "Alias"
        try:
            alias.symlink_to(self.working, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Directory symlinks are unavailable")
        for key in ("movie_path", "auto_import_downloads_path"):
            with self.subTest(key=key), self.assertRaises(CompletePathError) as caught:
                inspect_complete_paths({**self.settings, key: str(alias)}, str(self.library), str(self.working))
            self.assertEqual(caught.exception.code, "folder_overlap")

    def test_no_space_is_a_preflight_error(self):
        with patch("anibase.desktop.complete_setup.shutil.disk_usage", return_value=Mock(free=0)), \
             self.assertRaises(CompletePathError) as caught:
            inspect_complete_paths(self.settings, str(self.library), str(self.working))
        self.assertEqual(caught.exception.code, "disk_full")

    def test_routes_preserve_host_and_action_token_requirements(self):
        app = create_app()
        app.config.update(TESTING=True)
        client = app.test_client()
        with patch("anibase.web.helpers.is_setup_complete", return_value=True), \
             patch("anibase.web.helpers.load_settings", return_value=self.settings), \
             patch("anibase.settings.get_action_token", return_value="local-token"), \
             patch("anibase.web.api.subscription_routes.complete_bundle", return_value=self.base), \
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
                self.assertEqual(status.get_json(), {"ok": True, "sonarr": {"state": "disabled"}})

    def test_status_distinguishes_edition_activation_and_owned_sonarr(self):
        with patch.object(companions, "get_user_data_dir", return_value=str(self.base)), \
             patch.object(companions, "complete_bundle") as bundle, \
             patch.object(companions, "_PROCESSES", {}), \
             patch.object(companions, "_STOP", threading.Event()), \
             patch.object(companions, "start") as start:
            bundle.return_value = None
            self.assertEqual(companions.sonarr_status(), {"state": "standard"})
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
        with patch.object(companions, "complete_bundle", return_value=self.base), \
             patch.object(companions, "_is_enabled", return_value=True), \
             patch.object(companions, "_read_api_key", return_value=_KEY), \
             patch.object(companions, "_PROCESSES", {"sonarr": process}), \
             patch.object(companions, "_STOP", threading.Event()), \
             patch.object(companions, "probe_sonarr") as probe, companions._SONARR_PROBE_LOCK:
            self.assertEqual(companions.sonarr_status(), {"state": "checking"})
        probe.assert_not_called()
