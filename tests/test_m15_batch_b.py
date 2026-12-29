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


def synthetic_manifest(platform, files):
    return {"schema": 1, "platform": platform, "files": files,
            "components": {
                name: {"version": "test-1", "source": "local test fixture",
                       "build_recipe": "test fixture", "license_file": f"{name}/LICENSE.txt"}
                for name in ("sonarr", "qbittorrent")}}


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
            self.assertFalse((release / "complete").exists())
            (release / "tools/complete/sonarr/Sonarr").write_bytes(b"tampered")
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

    def test_port_collision_leaves_existing_process_alone(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "edition.json").write_text(json.dumps(
                {"edition": "complete", "platform": "linux-x64", "schema": 1}))
            bundle = root / "tools/complete"
            bundle.mkdir(parents=True)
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

    def test_restart_crashed_companion_and_stop_only_owned_processes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "edition.json").write_text(json.dumps(
                {"edition": "complete", "platform": "linux-x64", "schema": 1}))
            bundle = root / "tools/complete"
            for name in m15_companions.EXECUTABLES["linux-x64"]:
                executable = bundle / name
                executable.parent.mkdir(parents=True, exist_ok=True)
                executable.write_bytes(b"test")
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
    def test_asset_selection_keeps_editions_separate(self):
        assets = [
            {"name": "AniBase-v2-arch-linux-x86_64.zip",
             "browser_download_url": "https://github.com/a/b/releases/download/v2/standard.zip"},
            {"name": "AniBase-v2-complete-arch-linux-x86_64.zip",
             "browser_download_url": "https://github.com/a/b/releases/download/v2/complete.zip"},
        ]
        self.assertEqual(updater.select_release_asset(assets, "linux", "standard")["name"], assets[0]["name"])
        self.assertEqual(updater.select_release_asset(assets, "linux", "complete")["name"], assets[1]["name"])

    def test_complete_update_requires_matching_edition_and_restores_executable_modes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            release = root / "AniBase v2 Complete"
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
            with self.assertRaisesRegex(ValueError, "Standard installation"):
                updater.safe_extract_update_zip(str(archive), str(root / "wrong"),
                                                is_windows=False, expected_edition="standard")
            extracted = updater.safe_extract_update_zip(str(archive), str(root / "right"),
                                                        is_windows=False, expected_edition="complete")
            self.assertTrue((extracted / "tools/complete/sonarr/Sonarr").stat().st_mode & 0o111)


if __name__ == "__main__":
    unittest.main()
