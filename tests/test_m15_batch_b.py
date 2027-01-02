import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from unittest.mock import Mock

from scripts import m15_companions
from anibase.desktop import companions
from anibase.desktop import updater
from tests.companion_fixtures import install_companions, synthetic_manifest


def add_synthetic_licenses(source, files):
    for component in ("sonarr", "qbittorrent"):
        name = f"{component}/LICENSE.txt"
        path = source / name
        path.write_text("Synthetic test license")
        files[name] = hashlib.sha256(path.read_bytes()).hexdigest()


class PackageTests(unittest.TestCase):
    def test_staging_requires_matching_files_and_keeps_profiles_out(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / "source"
            release = base / "release"
            source.mkdir()
            release.mkdir()
            files = {}
            for name in m15_companions.EXECUTABLES["linux-x64"]:
                path = source / name
                path.parent.mkdir(parents=True)
                path.write_bytes(b"fake binary")
                files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
            add_synthetic_licenses(source, files)
            manifest = base / "manifest.json"
            manifest.write_text(json.dumps(synthetic_manifest("linux-x64", files)))
            m15_companions.stage(manifest, source, release, "linux-x64")
            m15_companions.validate(release, "linux-x64")
            self.assertFalse((release / "edition.json").exists())
            (release / "tools/companions/sonarr/Sonarr").write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "checksum"):
                m15_companions.validate(release, "linux-x64")

    def test_bad_manifest_rejected_before_staging(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            manifest = base / "manifest.json"
            manifest.write_text(json.dumps(synthetic_manifest(
                "linux-x64", {"../settings.json": "0" * 64})))
            with self.assertRaises(ValueError):
                m15_companions.stage(manifest, base, base / "release", "linux-x64")
            self.assertFalse((base / "release").exists())

    def test_manifest_rejects_runtime_database(self):
        with tempfile.TemporaryDirectory() as temp:
            manifest = Path(temp) / "manifest.json"
            payload = synthetic_manifest("linux-x64", {"sonarr/history.db": "0" * 64})
            manifest.write_text(json.dumps(payload))
            with self.assertRaisesRegex(ValueError, "Private runtime file"):
                m15_companions.load_manifest(manifest, "linux-x64")

    def test_windows_manifest_stages_without_native_execution(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / "source"
            release = base / "release"
            source.mkdir()
            release.mkdir()
            files = {}
            for name in m15_companions.EXECUTABLES["win-x64"]:
                path = source / name
                path.parent.mkdir(parents=True)
                path.write_bytes(b"MZ synthetic")
                files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
            add_synthetic_licenses(source, files)
            manifest = base / "manifest.json"
            manifest.write_text(json.dumps(synthetic_manifest("win-x64", files)))
            m15_companions.stage(manifest, source, release, "win-x64")
            m15_companions.validate(release, "win-x64")


class RuntimeTests(unittest.TestCase):
    def tearDown(self):
        companions.stop()
        companions._PROCESSES.clear()

    def test_install_does_not_activate_services_or_create_a_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            install_companions(root)
            with patch.object(companions, "get_application_dir", return_value=root), \
                 patch.object(companions, "get_user_data_dir", return_value=root / "data"), \
                 patch.object(companions, "popen_hidden_subprocess") as spawn:
                self.assertFalse(companions.start())
                self.assertEqual(companions.sonarr_status(), {"state": "disabled"})
                spawn.assert_not_called()
                self.assertFalse((root / "data").exists())
                self.assertEqual(companions._profile_root(), root / "data/automatic-downloads")

    def test_port_collision_leaves_existing_process_alone(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            install_companions(root)
            (root / "data/complete").mkdir(parents=True)
            (root / "data/complete/enabled.json").write_text(
                json.dumps({"schema": 1, "legal_notice_accepted": True}))
            with patch.object(companions, "get_application_dir", return_value=str(root)), \
                 patch.object(companions, "get_user_data_dir", return_value=str(root / "data")), \
                 patch("anibase.crypto._get_vault_key_path", return_value=str(root / "data/.vault_key")), \
                 patch.object(companions, "_available", return_value=False), \
                 patch.object(companions, "popen_hidden_subprocess") as spawn:
                with self.assertRaisesRegex(RuntimeError, "occupied"):
                    companions.start()
                spawn.assert_not_called()
            key_file = root / "data/complete/sonarr-api-key.json"
            self.assertTrue(json.loads(key_file.read_text())["encrypted"])

    def test_legacy_rss_must_be_suspended_before_the_download_client_starts(self):
        from anibase.desktop import download_configuration as config

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            install_companions(root)
            profile = root / "data/complete"
            (profile / "sonarr").mkdir(parents=True)
            (profile / "sonarr/sonarr.db").touch()
            (profile / "enabled.json").write_text(json.dumps({"schema": 1, "legal_notice_accepted": True}))
            options = {"rss_url": "https://example.com/feed"}
            config._write_state(profile, {"schema": 1, "configured": True, "options": options})
            events = []

            def spawn(args, **_kwargs):
                events.append("sonarr" if any(str(arg).startswith("-data=") for arg in args) else "qbittorrent")
                return Mock(**{"poll.return_value": None})

            with patch.object(companions, "get_application_dir", return_value=str(root)), \
                 patch.object(companions, "get_user_data_dir", return_value=str(root / "data")), \
                 patch("anibase.crypto._get_vault_key_path", return_value=str(root / "data/.vault_key")), \
                 patch.object(companions, "_available", return_value=True), \
                 patch.object(companions, "popen_hidden_subprocess", side_effect=spawn), \
                 patch.object(config.rss_bridge, "ensure"), patch.object(config, "resume_pending_setup"), \
                 patch.object(config, "validate_saved_storage", return_value=options), \
                 patch.object(config, "guard_legacy_rss", side_effect=companions.CompanionSetupError("guard failed")) as guard:
                with self.assertRaisesRegex(companions.CompanionSetupError, "guard failed"):
                    companions.start()
                self.assertEqual(events, ["sonarr"])
                guard.side_effect = lambda *_: events.append("guarded")
                self.assertTrue(companions.start())
                self.assertEqual(events, ["sonarr", "sonarr", "guarded", "qbittorrent"])

    def test_restart_crashed_companion_and_stop_only_owned_processes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            install_companions(root)
            profile = root / "data/complete"
            profile.mkdir(parents=True)
            (profile / "enabled.json").write_text(
                json.dumps({"schema": 1, "legal_notice_accepted": True}))
            first_qbit, sonarr, restarted_qbit = (Mock() for _ in range(3))
            first_qbit.poll.return_value = 1
            sonarr.poll.return_value = None
            restarted_qbit.poll.return_value = None
            with patch.object(companions, "get_application_dir", return_value=str(root)), \
                 patch.object(companions, "get_user_data_dir", return_value=str(root / "data")), \
                 patch("anibase.crypto._get_vault_key_path", return_value=str(root / "data/.vault_key")), \
                 patch.object(companions, "_available", return_value=True), \
                 patch.object(companions, "popen_hidden_subprocess",
                              side_effect=[first_qbit, sonarr, restarted_qbit]) as spawn:
                self.assertTrue(companions.start())
                self.assertTrue(companions.start())
                self.assertEqual(spawn.call_count, 3)
                self.assertIn("WebUI\\Address=127.0.0.1",
                              (profile / "qbittorrent/qBittorrent/config/qBittorrent.conf").read_text())
                self.assertIn("--confirm-legal-notice", spawn.call_args_list[0].args[0])
                companions.stop()
                sonarr.terminate.assert_called_once()
                restarted_qbit.terminate.assert_called_once()


class UpdateTests(unittest.TestCase):
    @patch("anibase.utils.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))])
    def test_asset_selection_ignores_old_variants(self, _mock_dns):
        for platform in ("linux", "windows"):
            assets = [
                {"name": f"AniBase-v2-{variant}{platform}-x86_64.zip",
                 "browser_download_url": f"https://github.com/a/b/releases/download/v2/{variant}app.zip"}
                for variant in ("complete-", "standard-", "")
            ]
            self.assertEqual(updater.select_release_asset(assets[:2], platform), {})
            self.assertEqual(updater.select_release_asset(assets, platform)["name"], assets[2]["name"])

    def test_update_rejects_missing_companions(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "empty.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("AniBase", b"launcher")
            with self.assertRaisesRegex(ValueError, "manifest"):
                updater.safe_extract_update_zip(str(archive), temp, is_windows=False)

    def test_update_validates_manifest_and_restores_executable_modes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            release = root / "AniBase v2"
            source.mkdir()
            release.mkdir()
            (release / "AniBase").write_bytes(b"launcher")
            files = {}
            for name in m15_companions.EXECUTABLES["linux-x64"]:
                path = source / name
                path.parent.mkdir(parents=True)
                path.write_bytes(b"synthetic executable")
                files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
            add_synthetic_licenses(source, files)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps(synthetic_manifest("linux-x64", files)))
            m15_companions.stage(manifest, source, release, "linux-x64")
            archive = root / "release.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                for file in release.rglob("*"):
                    if file.is_file():
                        zf.write(file, f"{release.name}/{file.relative_to(release).as_posix()}")
            extracted = updater.safe_extract_update_zip(str(archive), str(root / "right"), is_windows=False)
            for name in m15_companions.EXECUTABLES["linux-x64"]:
                self.assertTrue((extracted / "tools/companions" / name).stat().st_mode & 0o111)


if __name__ == "__main__":
    unittest.main()
