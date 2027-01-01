"""Tiny offline companion bundles shared by packaging and updater tests."""

import hashlib
import json
from pathlib import Path

from anibase.desktop.companion_manifest import BUNDLE_DIR, COMPONENTS, EXECUTABLES


def synthetic_manifest(platform, files):
    return {"schema": 1, "platform": platform, "files": files,
            "components": {
                name: {"version": "test-1", "source": "local test fixture",
                       "build_recipe": "test fixture", "license_file": f"{name}/LICENSE.txt"}
                for name in COMPONENTS}}


def fixture_files(platform):
    files = {path: b"synthetic binary" for path in EXECUTABLES[platform]}
    files.update({f"{name}/LICENSE.txt": b"test license" for name in COMPONENTS})
    hashes = {path: hashlib.sha256(data).hexdigest() for path, data in files.items()}
    files["manifest.json"] = json.dumps(synthetic_manifest(platform, hashes)).encode()
    return files


def install_companions(root, platform="linux-x64"):
    for path, data in fixture_files(platform).items():
        target = Path(root) / BUNDLE_DIR / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def write_windows_companions(archive, root):
    for path, data in fixture_files("win-x64").items():
        archive.writestr(f"{root}/{BUNDLE_DIR.as_posix()}/{path}", data)
