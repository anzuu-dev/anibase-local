"""Lifecycle for AniBase-owned companion processes."""
import json
import os
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from anibase.crypto import decrypt_auth_payload, encrypt_auth_payload
from anibase.desktop.companion_manifest import BUNDLE_DIR, EXECUTABLES, load_manifest
from anibase.integrations.qbittorrent import USERNAME, password_setting
from anibase.integrations.sonarr import SonarrDiagnosticError, probe_sonarr
from anibase.utils import (
    app_log,
    atomic_write_json_file,
    get_application_dir,
    get_user_data_dir,
    popen_hidden_subprocess,
)

_LOCK = threading.RLock()
_SONARR_PROBE_LOCK = threading.Lock()
_PROCESSES = {}
_PORTS = {"sonarr": 18982, "qbittorrent": 18981}
_MONITOR = None
_STOP = threading.Event()
_OWNER_FILE = None


class CompanionSetupError(RuntimeError):
    pass


def companion_bundle():
    """Check installed files without reading every binary on each status poll."""
    bundle = Path(get_application_dir()) / BUNDLE_DIR
    if not bundle.exists():
        return None
    platform = "win-x64" if os.name == "nt" else "linux-x64"
    load_manifest(bundle / "manifest.json", platform)
    for name in EXECUTABLES[platform]:
        if not (bundle / name).is_file():
            raise FileNotFoundError(bundle / name)
    return bundle


def _available(port):
    with socket.socket() as probe:
        if os.name != "nt":
            # A closed WebUI can leave connections in TIME_WAIT after Pause.
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def profile_path(data_dir):
    """Keep existing absolute Sonarr paths and credentials intact during upgrades."""
    root = Path(data_dir)
    profile = root / "automatic-downloads"
    legacy = root / "complete"
    return legacy if not profile.exists() and legacy.is_dir() else profile


def _profile_root():
    root = profile_path(get_user_data_dir())
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def _api_key(root):
    path = root / "sonarr-api-key.json"
    if path.exists():
        return _read_api_key(path)
    key = secrets.token_hex(32)
    atomic_write_json_file(str(path), encrypt_auth_payload({"api_key": key}),
                           "Sonarr API key", private=True)
    return key


def _read_api_key(path):
    payload = decrypt_auth_payload(json.loads(path.read_text(encoding="utf-8")))
    key = payload.get("api_key")
    if not isinstance(key, str) or len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("Invalid Sonarr API key")
    return key


def sonarr_status(*, check_rss=False):
    """Inspect the owned, enabled process without starting it or changing its profile."""
    with _LOCK:
        try:
            if companion_bundle() is None:
                return {"state": "unavailable", "error": "missing_companions",
                        "message": "The Automatic Downloads tools are missing. Reinstall AniBase."}
            profile = profile_path(get_user_data_dir())
            if not _is_enabled(profile):
                return {"state": "disabled"}
            process = _PROCESSES.get("sonarr")
            if _STOP.is_set() or process is None or process.poll() is not None:
                return {"state": "stopped"}
            key = _read_api_key(profile / "sonarr-api-key.json")
        except (OSError, ValueError):
            return {"state": "unavailable", "error": "invalid_companion_profile",
                    "message": "The Automatic Downloads profile could not be read."}

    if not _SONARR_PROBE_LOCK.acquire(blocking=False):
        return {"state": "checking"}
    try:
        diagnostics = probe_sonarr(_PORTS["sonarr"], key, profile / "sonarr", check_rss=check_rss)
    except SonarrDiagnosticError as error:
        diagnostics = {"error": error.code, "message": str(error)}
    finally:
        _SONARR_PROBE_LOCK.release()

    with _LOCK:
        if _STOP.is_set() or _PROCESSES.get("sonarr") is not process or process.poll() is not None:
            return {"state": "stopped"}
    state = "unavailable" if "error" in diagnostics else "connected"
    return {"state": state, **diagnostics}


def activate(*, legal_notice_accepted=False):
    """Explicitly enable Automatic Downloads after its client notice has been accepted."""
    if not legal_notice_accepted:
        raise ValueError("qBittorrent legal notice acceptance is required")
    with _LOCK:
        profile = claim_setup_profile()
        if profile is None:
            return False
        marker = profile / "enabled.json"
        if not marker.exists():
            atomic_write_json_file(str(marker), {"schema": 1, "legal_notice_accepted": True},
                                   "Automatic Downloads activation", private=True)
    return start()


def claim_setup_profile():
    with _LOCK:
        if companion_bundle() is None:
            return None
        profile = _profile_root()
        _claim_profile(profile)
        return profile


def deactivate():
    """Disable automatic startup and stop only this profile's owned services."""
    with _LOCK:
        profile = profile_path(get_user_data_dir())
        if not profile.is_dir():
            return
        _claim_profile(profile)
        # Keep the accepted notice across pauses without authorizing startup.
        marker = profile / "enabled.json"
        if marker.is_file():
            try:
                marker.replace(profile / "notice-accepted.json")
            except OSError:
                # Pausing takes priority if the notice cannot be retained.
                marker.unlink(missing_ok=True)
    stop()


def sonarr_connection():
    """Snapshot the owned Sonarr endpoint and its API key."""
    with _LOCK:
        if not companions_running():
            raise RuntimeError("The managed services are not running.")
        profile = profile_path(get_user_data_dir())
        return profile / "sonarr", _PORTS["sonarr"], _read_api_key(profile / "sonarr-api-key.json")


def setup_connection():
    """Snapshot credentials and endpoints for the currently owned processes."""
    with _LOCK:
        sonarr_path, sonarr_port, api_key = sonarr_connection()
        return (
            sonarr_path, sonarr_port, api_key,
            _PORTS["qbittorrent"], _qbittorrent_password(sonarr_path.parent / "qbittorrent"),
        )


def companions_running():
    with _LOCK:
        processes = tuple(_PROCESSES.get(name) for name in ("sonarr", "qbittorrent"))
        return not _STOP.is_set() and all(process is not None and process.poll() is None for process in processes)


def _accepted_notice(marker):
    if not marker.is_file():
        return False
    data = json.loads(marker.read_text(encoding="utf-8"))
    if data != {"schema": 1, "legal_notice_accepted": True} or data["legal_notice_accepted"] is not True:
        raise ValueError("Invalid Automatic Downloads activation state")
    return True


def _is_enabled(profile):
    return _accepted_notice(profile / "enabled.json")


def notice_accepted(profile):
    try:
        return _is_enabled(profile) or _accepted_notice(profile / "notice-accepted.json")
    except (OSError, ValueError):
        return False


def _claim_profile(root):
    global _OWNER_FILE
    if _OWNER_FILE is not None:
        return
    path = root / "owner.lock"
    handle = open(path, "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            if handle.read(1) == b"":
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        handle.close()
        raise CompanionSetupError("Another AniBase process already owns the Automatic Downloads profile.") from error
    _OWNER_FILE = handle


def _release_profile():
    global _OWNER_FILE
    handle = _OWNER_FILE
    _OWNER_FILE = None
    if handle is None:
        return
    if os.name == "nt":
        import msvcrt
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    handle.close()


def _command(name, bundle, profile, key):
    windows = os.name == "nt"
    if name == "sonarr":
        exe = bundle / "sonarr" / ("Sonarr.Console.exe" if windows else "Sonarr")
        args = [str(exe), ("/data=" if windows else "-data=") + str(profile), "/nobrowser" if windows else "-nobrowser"]
        env = {"SONARR__SERVER__BINDADDRESS": "127.0.0.1",
               "SONARR__SERVER__PORT": str(_PORTS[name]),
               "SONARR__AUTH__APIKEY": key,
               "SONARR__UPDATE__AUTOMATICALLY": "false"}
    else:
        exe = bundle / "qbittorrent" / ("qbittorrent-nox.exe" if windows else "qbittorrent-nox")
        args = [str(exe), "--profile=" + str(profile), "--webui-port=" + str(_PORTS[name]),
                "--confirm-legal-notice"]
        env = {}
    if not exe.is_file():
        raise FileNotFoundError(exe)
    return args, env


def _qbittorrent_password(profile, *, create=False):
    vault = profile / "webui-password.json"
    if vault.is_file():
        password = decrypt_auth_payload(json.loads(vault.read_text(encoding="utf-8"))).get("password")
        if isinstance(password, str) and len(password) >= 24:
            return password
        raise ValueError("The qBittorrent credential could not be read.")
    if not create:
        raise FileNotFoundError(vault)
    password = secrets.token_urlsafe(32)
    atomic_write_json_file(str(vault), encrypt_auth_payload({"password": password}),
                           "qBittorrent credential", private=True)
    return password


def _prepare_qbittorrent(profile):
    """Seed the isolated WebUI's loopback address and private login before launch."""
    config_dir = profile / "qBittorrent" / "config"
    config_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    config = config_dir / "qBittorrent.conf"
    content = config.read_text(encoding="utf-8") if config.is_file() else "[Preferences]\n"
    lines = content.splitlines()
    security = {
        "Address": "127.0.0.1",
        "LocalHostAuth": "true",
        "AuthSubnetWhitelistEnabled": "false",
        "UseUPnP": "false",
    }
    stored: dict[str, str] = {}
    section = ""
    for line in lines:
        if line.startswith("[") and line.endswith("]"):
            section = line
        name, separator, value = line.partition("=")
        if not separator:
            continue
        if section == "[Preferences]" and name.startswith("WebUI\\"):
            name = name.removeprefix("WebUI\\")
        elif section != "[WebUI]":
            continue
        if name in stored:
            raise ValueError("The qBittorrent profile has duplicate WebUI settings.")
        stored[name] = value
    if any(name in stored and stored[name] != expected for name, expected in security.items()):
        raise ValueError("The qBittorrent profile is not configured for loopback authentication.")
    password_key = "Password_PBKDF2"
    if password_key in stored:
        if stored.get("Username") != USERNAME or stored.get("Address") != "127.0.0.1":
            raise ValueError("The qBittorrent profile is not managed by AniBase.")
        _qbittorrent_password(profile)
        return
    password = _qbittorrent_password(profile, create=True)
    security.update({"Username": USERNAME, password_key: password_setting(password)})
    target_section = "[WebUI]" if "[WebUI]" in lines else "[Preferences]"
    prefix = "" if target_section == "[WebUI]" else "WebUI\\"
    kept = []
    section = ""
    for line in lines:
        if line.startswith("[") and line.endswith("]"):
            section = line
        key = line.partition("=")[0]
        if section == "[WebUI]" and key in security:
            continue
        if section == "[Preferences]" and key.startswith("WebUI\\") and key.removeprefix("WebUI\\") in security:
            continue
        kept.append(line)
    if target_section not in kept:
        kept.append(target_section)
    insertion = kept.index(target_section) + 1
    kept[insertion:insertion] = [f"{prefix}{name}={value}" for name, value in security.items()]
    staged = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=config_dir, delete=False) as stream:
            staged = Path(stream.name)
            stream.write("\n".join(kept) + "\n")
        os.replace(staged, config)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


def _monitor():
    from anibase.background import start_background_job
    from anibase.desktop import episode_downloads, import_recovery, subscriptions

    subscriptions.pending_changes.set()
    next_check = 0
    delay = 5
    while not _STOP.wait(delay):
        try:
            if start() and not _STOP.is_set():
                if subscriptions.pending_changes.is_set():
                    start_background_job("subscriptions", "pending", 1, subscriptions.resume_pending)
                episode_downloads.schedule()
                if time.monotonic() >= next_check:
                    start_background_job("import-recovery", "queue", 1, import_recovery.check_pending)
                    next_check = time.monotonic() + import_recovery.CHECK_INTERVAL
            delay = 5
        except Exception as error:
            app_log(f"Download service retry failed: {error}", "WARNING")
            delay = min(delay * 2, 60)


def start():
    """Start only owned processes; refuse ports already held by other programs."""
    from anibase.desktop import rss_bridge
    from anibase.desktop.download_configuration import (
        guard_legacy_rss,
        legacy_rss_needs_guard,
        resume_pending_setup,
        validate_saved_storage,
    )

    with _LOCK:
        bundle = companion_bundle()
        if bundle is None:
            return False
        profile = profile_path(get_user_data_dir())
        if not _is_enabled(profile):
            return False
        _claim_profile(profile)
        key = _api_key(profile)
        global _MONITOR
        if _MONITOR is None or not _MONITOR.is_alive():
            _STOP.clear()
            _MONITOR = threading.Thread(target=_monitor, name="downloads-monitor", daemon=True)
            _MONITOR.start()
        started = []
        try:
            guard_rss = False
            if not companions_running():
                options = validate_saved_storage(profile)
                if source := rss_bridge.source_for(options or {}):
                    rss_bridge.ensure(profile, _PORTS["sonarr"], key, source)
                    guard_rss = legacy_rss_needs_guard(profile)
            order = ("sonarr", "qbittorrent") if guard_rss else ("qbittorrent", "sonarr")
            for name in order:
                if guard_rss and name == "qbittorrent":
                    guard_legacy_rss(profile / "sonarr", _PORTS["sonarr"], key)
                old = _PROCESSES.get(name)
                if old is not None and old.poll() is None:
                    continue
                if not _available(_PORTS[name]):
                    raise CompanionSetupError(f"Port {_PORTS[name]} is occupied. Free it and retry setup.")
                component_profile = profile / name
                component_profile.mkdir(parents=True, exist_ok=True, mode=0o700)
                if name == "qbittorrent":
                    _prepare_qbittorrent(component_profile)
                args, variables = _command(name, bundle, component_profile, key)
                environment = dict(os.environ, **variables)
                log_dir = profile / "logs"
                log_dir.mkdir(exist_ok=True)
                log_fd = os.open(log_dir / f"{name}.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                log = os.fdopen(log_fd, "ab")
                try:
                    _PROCESSES[name] = popen_hidden_subprocess(
                        args, env=environment, stdout=log, stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL, cwd=str(bundle / name),
                    )
                    started.append(name)
                finally:
                    log.close()
        except Exception:
            rss_bridge.stop()
            for name in reversed(started):
                process = _PROCESSES.pop(name)
                process.terminate()
                process.wait(timeout=8)
            raise
    resume_pending_setup(profile)
    return True


def stop():
    from anibase.desktop import rss_bridge

    _STOP.set()
    with _LOCK:
        rss_bridge.stop()
        for name in ("sonarr", "qbittorrent"):
            process = _PROCESSES.pop(name, None)
            if process is None or process.poll() is not None:
                continue
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
    global _MONITOR
    monitor = _MONITOR
    if monitor is not None and monitor is not threading.current_thread():
        monitor.join(timeout=3)
    _MONITOR = None
    with _LOCK:
        _release_profile()
