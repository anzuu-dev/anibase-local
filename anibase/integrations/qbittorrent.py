"""Authenticated setup and import recovery for the isolated qBittorrent WebUI."""

import base64
import hashlib
import json
import os
import re
import secrets
import stat
import time
from contextlib import contextmanager
from pathlib import Path

import requests

from anibase.utils import is_shutdown_requested, wait_for_shutdown

CATEGORY = "anibase"
USERNAME = "anibase"
_MAX_BYTES = 256 * 1024


class QBittorrentSetupError(Exception):
    pass


class QBittorrentUnreachable(QBittorrentSetupError):
    pass


def password_setting(password: str) -> str:
    """Encode a newly generated password in qBittorrent's WebUI config format."""
    salt = secrets.token_bytes(16)
    key = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, 100_000, dklen=64)
    salt_b64, key_b64 = (base64.b64encode(value).decode("ascii") for value in (salt, key))
    return f'"@ByteArray({salt_b64}:{key_b64})"'


def _request(session, origin, method, path, deadline, *, fields=None):
    remaining = deadline - time.monotonic()
    if is_shutdown_requested() or remaining <= 0:
        raise QBittorrentSetupError("qBittorrent setup was interrupted or timed out.")
    try:
        with session.request(
            method, f"{origin}/api/v2/{path}", data=fields, stream=True, allow_redirects=False,
            timeout=(min(2, remaining), min(6, remaining)),
        ) as response:
            if response.status_code == 403:
                raise QBittorrentSetupError("qBittorrent rejected the managed login.")
            if not 200 <= response.status_code < 300:
                raise QBittorrentSetupError("qBittorrent could not apply the managed settings.")
            body = bytearray()
            for chunk in response.iter_content(8192):
                if len(body) + len(chunk) > _MAX_BYTES or time.monotonic() >= deadline:
                    raise QBittorrentSetupError("qBittorrent returned an incomplete or oversized response.")
                body.extend(chunk)
            return bytes(body)
    except requests.RequestException:
        raise QBittorrentUnreachable("The managed qBittorrent WebUI is unreachable.") from None


def _object(body):
    try:
        value = json.loads(body)
    except (ValueError, RecursionError):
        raise QBittorrentSetupError("qBittorrent returned an invalid response.") from None
    if not isinstance(value, dict):
        raise QBittorrentSetupError("qBittorrent returned an invalid response.")
    return value


@contextmanager
def _authenticated_api(port, password, deadline, *, wait_for_startup=False):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid managed qBittorrent port")
    origin = f"http://127.0.0.1:{port}"
    with requests.Session() as session:
        session.trust_env = False
        session.headers.update({"Origin": origin, "Referer": origin + "/"})
        credentials = {"username": USERNAME, "password": password}
        login_deadline = min(deadline, time.monotonic() + 10) if wait_for_startup else deadline
        while True:
            try:
                logged_in = _request(session, origin, "POST", "auth/login", login_deadline, fields=credentials)
                break
            except QBittorrentUnreachable:
                if not wait_for_startup or time.monotonic() >= login_deadline or wait_for_shutdown(0.25):
                    raise
        if logged_in.strip() not in (b"", b"Ok.") or not session.cookies:
            raise QBittorrentSetupError("qBittorrent rejected the managed login.")
        if not _request(session, origin, "GET", "app/version", deadline).strip().startswith(b"v5."):
            raise QBittorrentSetupError("AniBase requires qBittorrent 5.")

        def call(path, *, fields=None):
            method = "POST" if fields is not None else "GET"
            return _request(session, origin, method, path, deadline, fields=fields)

        current = _object(call("app/preferences"))
        if current.get("web_ui_address") != "127.0.0.1" or current.get("bypass_local_auth") is not False:
            raise QBittorrentSetupError("The managed qBittorrent WebUI must use loopback authentication.")
        yield call, current


def configure_qbittorrent(port: int, password: str, work: Path, deadline: float):
    """Apply preferences and confirm one managed category through the WebUI."""
    completed, incomplete = (str(work / name) for name in ("complete", "incomplete"))
    preferences = {
        "save_path": completed,
        "temp_path": incomplete,
        "temp_path_enabled": True,
        "max_ratio_enabled": True,
        "max_ratio": 0,
        "max_ratio_act": 0,
        "max_seeding_time_enabled": False,
        "upnp": False,
        "web_ui_upnp": False,
    }
    with _authenticated_api(port, password, deadline, wait_for_startup=True) as (call, current):
        def read(path):
            return _object(call(path))

        categories = read("torrents/categories")
        if CATEGORY in categories:
            category = categories[CATEGORY]
            if not isinstance(category, dict) or not isinstance(category.get("savePath"), str):
                raise QBittorrentSetupError("qBittorrent returned an invalid category.")
            if Path(category["savePath"]) != Path(completed):
                raise QBittorrentSetupError("The managed download folder differs from the existing qBittorrent category.")
        if not _matches_preferences(current, preferences):
            call("app/setPreferences", fields={"json": json.dumps(preferences)})
            if not _matches_preferences(read("app/preferences"), preferences):
                raise QBittorrentSetupError("qBittorrent did not confirm the new download preferences.")
        if CATEGORY not in categories:
            call("torrents/createCategory", fields={
                "category": CATEGORY, "savePath": completed,
            })
            category = read("torrents/categories").get(CATEGORY)
            if not isinstance(category, dict) or Path(category.get("savePath") or "") != Path(completed):
                raise QBittorrentSetupError("qBittorrent did not confirm the managed download category.")


def _matches_preferences(actual, expected):
    for name, value in expected.items():
        previous = actual.get(name)
        if name in ("save_path", "temp_path"):
            if not isinstance(previous, str) or Path(previous) != Path(value):
                return False
        elif previous != value:
            return False
    return True


def rename_completed_file(port, password, folder, info_hash, size, original, canonical):
    """Rename only a stopped, single-file transfer using qBittorrent's own API."""
    if not re.fullmatch(r"[0-9a-f]{40}", info_hash) or type(size) is not int or size <= 0:
        return False
    for name in (original, canonical):
        if (not name.endswith(".mkv") or len(name.encode()) > 255
                or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)):
            return False
    if original.casefold() == canonical.casefold():
        return False
    source, target = folder / original, folder / canonical
    if not folder.is_absolute() or folder.resolve(strict=True) != folder or not folder.is_dir():
        return False

    deadline = time.monotonic() + 8
    with _authenticated_api(port, password, deadline) as (call, prefs):
        def single(path):
            rows = json.loads(call(path))
            return rows[0] if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict) else {}

        torrent = single(f"torrents/info?hashes={info_hash}")
        if (Path(prefs["save_path"]) != folder or torrent.get("hash") != info_hash
                or torrent.get("category") != CATEGORY or torrent.get("state") != "stoppedUP"
                or torrent.get("progress") != 1 or torrent.get("amount_left") != 0
                or torrent.get("completed") != size or torrent.get("total_size") != size
                or Path(torrent["save_path"]) != folder or Path(torrent["content_path"]) != source):
            return False
        inventory = f"torrents/files?hash={info_hash}"
        entry = single(inventory)
        if (entry.get("name") != original or entry.get("size") != size
                or entry.get("progress") != 1 or entry.get("index") != 0):
            return False
        before = source.lstat()
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size != size
                or source.resolve(strict=True) != source
                or any(child.name.casefold() == canonical.casefold() for child in folder.iterdir())):
            return False
        # A disconnected WebUI can lose the reply after accepting the rename.
        # Only repeat reads, using the same session and deadline as the write.
        try:
            call("torrents/renameFile", fields={"hash": info_hash, "oldPath": original, "newPath": canonical})
        except QBittorrentSetupError:
            if is_shutdown_requested() or time.monotonic() >= deadline:
                raise
        for _ in range(6):
            updated = single(inventory)
            if (updated.get("name") == canonical and updated.get("size") == size
                    and updated.get("progress") == 1 and updated.get("index") == 0):
                return (not os.path.lexists(source) and target.resolve(strict=True) == target
                        and os.path.samestat(before, target.lstat()) and target.stat().st_size == size
                        and target.stat().st_nlink == 1)
            time.sleep(0.1)
    return False
