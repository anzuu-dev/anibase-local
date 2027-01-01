import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from anibase import constants
from anibase.desktop import updater
from anibase.web import create_app, helpers, routes_api, routes_pages
from anibase.web.api import tracking_routes


class InternalAPIContractTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.start_patch(patch.object(constants, "SETTINGS_FILE", str(self.root / "settings.json")))
        self.start_patch(patch.object(constants, "SETUP_SYNC_STATE", {
            "running": False, "done": False, "stage": "idle", "error": "",
            "current": 0, "total": 0, "anime_count": 0,
        }))
        self.start_patch(patch.object(helpers, "is_setup_complete", return_value=True))
        app = create_app()
        app.config["TESTING"] = True
        self.client = app.test_client()
        self.headers = {"X-Action-Token": helpers.get_action_token()}

    def start_patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_host_only_routes_reject_lan_even_with_valid_token(self):
        with patch.object(helpers, "load_settings", return_value={"lan_access_enabled": True}):
            for method, path in (
                ("GET", "/setup/sync"), ("POST", "/setup/sync"),
                ("POST", "/api/mal/resync-pending"), ("GET", "/api/desktop/check-update"),
                ("POST", "/api/desktop/update/install"), ("GET", "/api/desktop/update/status"),
            ):
                with self.subTest(method=method, path=path):
                    response = self.client.open(
                        path, method=method, headers=self.headers,
                        environ_overrides={"REMOTE_ADDR": "192.168.0.20"},
                    )
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.json["error"], "host_only")

    def test_mutations_and_setup_poll_require_action_token(self):
        for method, path in (
            ("GET", "/setup/sync"), ("POST", "/setup/sync"),
            ("POST", "/api/mal/resync-pending"), ("POST", "/api/desktop/check-update"),
            ("POST", "/api/desktop/update/install"),
        ):
            for headers in ({}, {"X-AniBase-Action-Token": "invalid"}):
                with self.subTest(method=method, path=path, headers=headers):
                    response = self.client.open(path, method=method, headers=headers)
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.json["error"], "invalid_action_token")

    def test_setup_save_error_displays_form_without_applying_settings(self):
        with patch.object(routes_pages, "save_settings", side_effect=OSError("storage unavailable")) as save, \
             patch.object(routes_pages, "apply_settings") as apply:
            missing_paths = self.client.post("/setup", headers=self.headers)
            self.assertIn("Add at least one anime library folder", missing_paths.get_data(as_text=True))
            save.assert_not_called()

            response = self.client.post("/setup", headers=self.headers, data={"library_paths": str(self.root)})
        self.assertEqual(response.status_code, 500)
        self.assertIn("Could not save your setup settings", response.get_data(as_text=True))
        apply.assert_not_called()

    def test_setup_sync_busy_allows_retry_and_preserves_error_shape(self):
        conflict = {"ok": False, "reason": "sync_in_progress", "message": "A scan is already running."}
        with patch.object(routes_api, "sync_all_library", return_value=conflict) as scan:
            for _ in range(2):
                response = self.client.post("/setup/sync", headers=self.headers)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json, {
                    "ok": False, "error": "sync_in_progress", "message": conflict["message"],
                })
            self.assertEqual(scan.call_count, 2)

    def test_setup_sync_reports_unavailable_paths_and_terminal_poll_message(self):
        with patch.object(routes_api, "sync_all_library", return_value={
            "ok": True, "skipped": True, "reason": "no_valid_library_paths",
        }), patch.object(routes_api, "run_setup_metadata_job") as metadata:
            response = self.client.post("/setup/sync", headers=self.headers)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json["error"], "no_valid_library_paths")
        metadata.assert_not_called()
        poll = self.client.get("/setup/sync", headers=self.headers)
        self.assertEqual(poll.status_code, 200)
        self.assertEqual(poll.json["stage"], "error")
        self.assertEqual(poll.json["error"], response.json["message"])
        self.assertEqual(poll.json["message"], response.json["message"])
        self.assertFalse(poll.json["ok"])
        self.assertFalse(poll.json["running"])
        self.assertTrue(poll.json["done"])

    def test_mal_resync_invalid_background_never_flushes_queue(self):
        path = "/api/mal/resync-pending"
        with patch.object(routes_api, "is_mal_authenticated", return_value=True), \
             patch.object(routes_api, "flush_pending_scrobbles") as flush:
            for query in ("background=invalid", "background=1&background=0"):
                with self.subTest(query=query):
                    response = self.client.post(path + "?" + query, headers=self.headers)
                    self.assertEqual(response.status_code, 400)
                    self.assertIsInstance(response.json["error"], str)
            flush.assert_not_called()
            flush.return_value = {"remaining": 0}
            for query in ("", "?background=0"):
                response = self.client.post(path + query, headers=self.headers)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json, {"ok": True, "result": {"remaining": 0}})

    def test_mal_resync_preserves_job_and_terminal_error_contract(self):
        path = "/api/mal/resync-pending"
        session = SimpleNamespace(owner_id=1)
        other_session = SimpleNamespace(owner_id=2)
        result = {"remaining": 1, "reason": "storage_unavailable"}
        with patch.object(routes_api, "is_mal_authenticated", return_value=True), \
             patch.object(tracking_routes, "_RESYNC_JOB", None), \
             patch.object(tracking_routes.mal, "get_mal_session", return_value=session) as get_session, \
             patch.object(tracking_routes, "start_background_job", return_value=True) as start, \
             patch.object(routes_api, "flush_pending_scrobbles", return_value=result):
            first = self.client.post(path + "?background=1", headers=self.headers)
            self.assertEqual(first.status_code, 202)
            job_path = path + "?job=" + first.json["job"]
            self.assertEqual(self.client.post(job_path, headers=self.headers).json, first.json)
            self.assertEqual(self.client.post(path + "?background=1", headers=self.headers).json, first.json)
            get_session.return_value = other_session
            self.assertEqual(self.client.post(path + "?background=1", headers=self.headers).status_code, 409)
            self.assertEqual(self.client.post(job_path, headers=self.headers).status_code, 404)
            get_session.return_value = session

            worker, *worker_args = start.call_args.args[3:]
            worker(*worker_args)
            terminal = self.client.post(job_path, headers=self.headers)
            self.assertEqual(terminal.status_code, 503)
            self.assertEqual(terminal.json, {
                "ok": False, "error": "Could not read or save the sync queue. Try again.", "result": result,
            })

    def test_updater_get_checks_release_without_notifying_and_post_accepts_token(self):
        with patch.object(updater, "check_github_release", return_value={"update_available": False}) as check:
            response = self.client.get("/api/desktop/check-update")
            self.assertEqual(response.json, {"update_available": False})
            check.assert_called_once_with(force=False, notify=False)
            response = self.client.post("/api/desktop/check-update", headers=self.headers)
            self.assertEqual(response.status_code, 200)
            check.assert_called_with(force=True, notify=True)

    def mock_install(self):
        self.start_patch(patch.dict(updater._AUTO_UPDATE_STATE, state="idle"))
        self.start_patch(patch.object(updater, "detect_install_directory", return_value=(str(self.root), True, "")))
        self.start_patch(patch.object(updater, "get_user_data_dir", return_value=str(self.root)))
        self.start_patch(patch.object(updater, "get_cached_update_status", return_value={
            "update_available": True, "download_asset_url": "https://github.com/example/release.zip",
            "download_asset_sha256": "a" * 64, "download_asset_name": "update.zip", "latest_version": "2.99.0",
        }))
        # Patching threading.Thread globally also intercepts concurrent metadata workers.
        return self.start_patch(patch.object(updater, "threading", spec=updater.threading)).Thread

    def test_updater_worker_start_failure_has_retryable_terminal_state(self):
        thread = self.mock_install()
        thread.return_value.start.side_effect = RuntimeError("thread unavailable")
        response = self.client.post("/api/desktop/update/install", headers=self.headers)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json["error"], "auto_update_failed")
        state = self.client.get("/api/desktop/update/status")
        self.assertEqual(state.json["state"], "error")
        self.assertEqual(state.json["error"], response.json["message"])
        thread.return_value.start.side_effect = None
        self.assertEqual(self.client.post("/api/desktop/update/install", headers=self.headers).status_code, 200)

    def test_updater_workspace_failure_is_visible_after_start_and_busy_responses(self):
        thread = self.mock_install()
        (self.root / "updates").touch()
        path = "/api/desktop/update/install"
        started = self.client.post(path, headers=self.headers)
        self.assertEqual(started.status_code, 200)
        self.assertEqual(started.json["state"], "downloading")
        busy = self.client.post(path, headers=self.headers)
        self.assertEqual(busy.status_code, 200)
        self.assertTrue(busy.json["already_running"])
        thread.assert_called_once()
        thread.call_args.kwargs["target"]()
        terminal = self.client.get("/api/desktop/update/status")
        self.assertEqual(terminal.status_code, 200)
        self.assertTrue(terminal.json["ok"])
        self.assertEqual(terminal.json["state"], "error")
        self.assertTrue(terminal.json["error"])
