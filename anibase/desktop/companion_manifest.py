"""Stage pinned AniBase Complete companions from a local, verified manifest."""
import hashlib
import json
import shutil
import stat
from pathlib import Path, PurePosixPath

COMPONENTS = ("sonarr", "qbittorrent")
PLATFORMS = ("linux-x64", "win-x64")
EXECUTABLES = {
    "linux-x64": ("sonarr/Sonarr", "qbittorrent/qbittorrent-nox"),
    "win-x64": ("sonarr/Sonarr.Console.exe", "qbittorrent/qbittorrent-nox.exe"),
}
PRIVATE_NAMES = {"config.xml", "qbittorrent.conf", "enabled.json", "owner.lock",
                 "sonarr-api-key.json", "settings.json"}
PRIVATE_SUFFIXES = (".db", ".sqlite", ".torrent", ".log")


def _digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _relative(name):
    if (not isinstance(name, str) or "\\" in name or "//" in name
            or any(ord(char) < 32 for char in name)):
        raise ValueError(f"Unsafe companion path: {name}")
    path = PurePosixPath(name)
    if (path.is_absolute() or not path.parts or path.as_posix() != name
            or any(part in ("", ".", "..") for part in path.parts)):
        raise ValueError(f"Unsafe companion path: {name}")
    return path


def _has_symlink_component(path, root):
    current = root
    for part in path.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def load_manifest(path, platform):
    if platform not in PLATFORMS:
        raise ValueError(f"Unsupported companion platform: {platform}")
    manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    if manifest.get("schema") != 1 or manifest.get("platform") != platform:
        raise ValueError("Companion manifest schema or platform differs")
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("Companion manifest has no files")
    components = manifest.get("components")
    if not isinstance(components, dict) or set(components) != set(COMPONENTS):
        raise ValueError("Companion provenance is incomplete")
    for name, checksum in files.items():
        relative = _relative(name)
        if relative.name.lower() in PRIVATE_NAMES or relative.name.lower().endswith(PRIVATE_SUFFIXES):
            raise ValueError(f"Private runtime file in companion manifest: {name}")
        if relative.parts[0] not in COMPONENTS or not isinstance(checksum, str) or len(checksum) != 64:
            raise ValueError(f"Invalid companion entry: {name}")
        int(checksum, 16)
    if not set(EXECUTABLES[platform]) <= set(files):
        raise ValueError("Companion executables missing from manifest")
    for component, details in components.items():
        if not isinstance(details, dict):
            raise ValueError(f"Invalid companion provenance: {component}")
        for field in ("version", "source", "build_recipe", "license_file"):
            if not isinstance(details.get(field), str) or not details[field].strip():
                raise ValueError(f"Missing {component} {field}")
        license_path = details["license_file"]
        if license_path not in files or _relative(license_path).parts[0] != component:
            raise ValueError(f"Companion license not included: {component}")
    return manifest


def validate_sources(manifest_path, source_dir, platform):
    """Validate every source file before beginning an expensive release build."""
    manifest = load_manifest(manifest_path, platform)
    source = Path(source_dir).resolve()
    for name, checksum in manifest["files"].items():
        file = source / name
        if (_has_symlink_component(file, source) or not file.is_file()
                or not file.resolve().is_relative_to(source)):
            raise ValueError(f"Companion source is missing or unsafe: {name}")
        if _digest(file) != checksum:
            raise ValueError(f"Companion checksum differs: {name}")
    return manifest


def stage(manifest_path, source_dir, release_dir, platform):
    """Validate every source file before copying anything into the release."""
    manifest = validate_sources(manifest_path, source_dir, platform)
    source = Path(source_dir).resolve()
    destination = Path(release_dir) / "tools" / "complete"
    if destination.exists():
        raise FileExistsError(destination)
    for name in manifest["files"]:
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, target)
    for name in EXECUTABLES[platform]:
        target = destination / name
        if platform == "linux-x64":
            target.chmod(target.stat().st_mode | stat.S_IXUSR)
    (Path(release_dir) / "edition.json").write_text(
        json.dumps({"edition": "complete", "platform": platform, "schema": 1}, indent=2) + "\n",
        encoding="utf-8",
    )
    shutil.copy2(manifest_path, destination / "manifest.json")
    validate(release_dir, platform)


def validate(release_dir, platform):
    root = Path(release_dir)
    edition = json.loads((root / "edition.json").read_text(encoding="utf-8"))
    if edition != {"edition": "complete", "platform": platform, "schema": 1}:
        raise ValueError("Complete edition marker differs")
    bundle = root / "tools" / "complete"
    manifest = load_manifest(bundle / "manifest.json", platform)
    actual = {path.relative_to(bundle).as_posix() for path in bundle.rglob("*") if path.is_file()}
    if actual != set(manifest["files"]) | {"manifest.json"}:
        raise ValueError("Unexpected or missing companion files")
    for name, checksum in manifest["files"].items():
        file = bundle / name
        if (_has_symlink_component(file, bundle) or not file.is_file() or _digest(file) != checksum):
            raise ValueError(f"Packaged companion checksum differs: {name}")
