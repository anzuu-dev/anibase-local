"""Lifecycle for AniBase-owned Complete companion processes."""
import json
import os
import secrets
import socket
import subprocess
import threading
from pathlib import Path

from anibase.crypto import decrypt_auth_payload, encrypt_auth_payload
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


def complete_bundle():
    root = Path(get_application_dir())
    marker = root / "edition.json"
    if not marker.is_file():
        return None
    data = json.loads(marker.read_text(encoding="utf-8"))
    platform = "win-x64" if os.name == "nt" else "linux-x64"
    if data != {"edition": "complete", "platform": platform, "schema": 1}:
        raise ValueError("Invalid AniBase edition marker")
    bundle = root / "tools" / "complete"
    if not bundle.is_dir():
        raise FileNotFoundError(bundle)
    return bundle


def _available(port):
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _profile_root():
    root = Path(get_user_data_dir()) / "complete"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def _api_key(root):
    path = root / "sonarr-api-key.json"
    if path.exists():
        return _read_api_key(path)
    key = secrets.token_hex(32)
    atomic_write_json_file(str(path), encrypt_auth_payload({"api_key": key}),
                           "Complete Sonarr API key", private=True)
    return key


def _read_api_key(path):
    payload = decrypt_auth_payload(json.loads(path.read_text(encoding="utf-8")))
    key = payload.get("api_key")
    if not isinstance(key, str) or len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("Invalid Sonarr API key")
    return key


def sonarr_status():
    """Inspect the owned, enabled process without starting it or changing its profile."""
    with _LOCK:
        try:
            if complete_bundle() is None:
                return {"state": "standard"}
            profile = Path(get_user_data_dir()) / "complete"
            if not _is_enabled(profile):
                return {"state": "disabled"}
            process = _PROCESSES.get("sonarr")
            if _STOP.is_set() or process is None or process.poll() is not None:
                return {"state": "stopped"}
            key = _read_api_key(profile / "sonarr-api-key.json")
        except (OSError, ValueError):
            return {"state": "unavailable", "error": "invalid_companion_profile",
                    "message": "The AniBase Complete companion profile could not be read."}

    if not _SONARR_PROBE_LOCK.acquire(blocking=False):
        return {"state": "checking"}
    try:
        diagnostics = probe_sonarr(_PORTS["sonarr"], key, profile / "sonarr")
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
    """Explicitly enable Complete after its client notice has been accepted."""
    if not legal_notice_accepted:
        raise ValueError("qBittorrent legal notice acceptance is required")
    profile = _profile_root()
    marker = profile / "enabled.json"
    if not marker.exists():
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"schema": 1, "legal_notice_accepted": True}, stream)
            stream.write("\n")
    return start()


def _is_enabled(profile):
    marker = profile / "enabled.json"
    if not marker.is_file():
        return False
    data = json.loads(marker.read_text(encoding="utf-8"))
    if data != {"schema": 1, "legal_notice_accepted": True}:
        raise ValueError("Invalid Complete activation state")
    return True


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
        raise RuntimeError("Complete profile is already owned by another process") from error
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


def _prepare_qbittorrent(profile):
    """Seed a private profile with a loopback WebUI before the first launch."""
    config_dir = profile / "qBittorrent" / "config"
    config_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    config = config_dir / "qBittorrent.conf"
    if config.exists():
        content = config.read_text(encoding="utf-8")
        if "WebUI\\Address=127.0.0.1" not in content:
            raise ValueError("qBittorrent WebUI address is not bound to loopback")
        return
    fd = os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write("[Preferences]\nWebUI\\Address=127.0.0.1\n")


def _monitor():
    delay = 5
    while not _STOP.wait(delay):
        try:
            start()
            delay = 5
        except Exception as error:
            app_log(f"Complete companion retry failed: {error}", "WARNING")
            delay = min(delay * 2, 60)


def start():
    """Start only owned processes; refuse ports already held by other programs."""
    with _LOCK:
        bundle = complete_bundle()
        if bundle is None:
            return False
        profile = _profile_root()
        if not _is_enabled(profile):
            return False
        _claim_profile(profile)
        key = _api_key(profile)
        global _MONITOR
        if _MONITOR is None or not _MONITOR.is_alive():
            _STOP.clear()
            _MONITOR = threading.Thread(target=_monitor, name="complete-monitor", daemon=True)
            _MONITOR.start()
        started = []
        try:
            for name in ("qbittorrent", "sonarr"):
                old = _PROCESSES.get(name)
                if old is not None and old.poll() is None:
                    continue
                if not _available(_PORTS[name]):
                    raise RuntimeError(f"Companion port is already occupied: {_PORTS[name]}")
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
            for name in reversed(started):
                process = _PROCESSES.pop(name)
                process.terminate()
                process.wait(timeout=8)
            raise
        return True


def stop():
    _STOP.set()
    with _LOCK:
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
