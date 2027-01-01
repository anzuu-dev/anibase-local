"""Sonarr-driven, loopback-only adapter for the user-selected RSS preset."""

import hmac
import os
import threading
import time
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

from anibase.desktop import companions, rss_sources
from anibase.integrations.sonarr import series_api
from anibase.utils import safe_provider_get

_PORT = 18983
_LOCK = threading.Lock()
_server = None


def preset(options):
    return next((item for item in rss_sources.MANUAL_PRESETS
                 if item.key == options.get("rss_source") and item.url == options.get("rss_url")), None)


def last_issue(profile, options):
    """Read the last preset check without making a provider request from the UI."""
    server = _server
    if server is None or server.profile != profile:
        return None
    source, issue = server.last_check
    return issue if source and source == preset(options) else None


def _path(key, source):
    token = hmac.digest(key.encode(), b"AniBase RSS/" + source.key.encode(), "sha256").hex()
    return f"/rss/{token}"


def _download(url):
    from anibase.desktop.rss_matching import MAX_BYTES

    deadline = time.monotonic() + 10
    with safe_provider_get(url, allowed_hosts=("subsplease.org",), stream=True, timeout=6,
                           max_redirects=0, deadline=deadline) as response:
        if response.status_code == 429:
            raise _RateLimited(response.headers.get("Retry-After", ""))
        if response.status_code != 200:
            raise ValueError("RSS unavailable.")
        data = bytearray()
        for chunk in response.iter_content(chunk_size=16384):
            if time.monotonic() > deadline or len(data) + len(chunk) > MAX_BYTES:
                raise ValueError("RSS exceeded its limits.")
            data.extend(chunk)
        return bytes(data)


class _RateLimited(Exception):
    def __init__(self, value):
        try:
            seconds = int(value) if value.isdecimal() else parsedate_to_datetime(value).timestamp() - time.time()
        except (ValueError, OverflowError, TypeError, OSError):
            seconds = 900
        self.delay = max(900, seconds)


class _Feed(HTTPServer):
    allow_reuse_address = os.name != "nt"

    def __init__(self, profile, port, key):
        self.profile = profile
        self.port = port
        self.key = key
        self.cache = {}
        self.retry = 0
        self.last_check = (None, None)
        super().__init__(("127.0.0.1", _PORT), _Handler)

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(3)
        return sock, address

    def handle_error(self, request, client_address):
        # Never log the private path, upstream content or subscription data.
        pass

    def selected(self):
        from anibase.desktop.download_configuration import _read_state

        if companions._is_enabled(self.profile):
            return preset(_read_state(self.profile).get("options", {}))
        return None

    def render(self, source):
        from anibase.desktop import rss_matching, subscriptions

        now = time.monotonic()
        expires, items = self.cache.get(source.key, (0, None))
        if now >= expires:
            if now < self.retry:
                raise ValueError("RSS temporarily unavailable.")
            self.retry = now + 60
            try:
                items = rss_matching.read_items(_download(source.url))
            except _RateLimited as error:
                self.last_check = (source, "rate_limited")
                self.retry = now + error.delay
                raise
            except Exception:
                self.last_check = (source, "unavailable")
                raise
            self.last_check = (source, None)
            self.cache[source.key] = now + 300, items
            self.retry = 0
        links = subscriptions._read(self.profile)
        if not any(link["phase"] == "active" for link in links):
            return rss_matching.render(items, [], None)
        from anibase.desktop.import_recovery import remember_matches

        matches = {}
        with series_api(self.port, self.key, self.profile / "sonarr") as call:
            data = rss_matching.render(items, links, call, resolution=source.resolution, matches=matches)
        if matches:
            remember_matches(self.profile, source, matches)
        return data


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        try:
            source = self.server.selected()
            if (not source or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
                    or not hmac.compare_digest(self.path.encode(), _path(self.server.key, source).encode())):
                self.send_error(404)
                return
            data = self.server.render(source)
            if self.server.selected() != source:
                self.send_error(404)
                return
        except Exception:
            self.send_error(503)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/rss+xml")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def ensure(profile, port, key, source):
    global _server
    with _LOCK:
        if _server is None:
            try:
                _server = _Feed(profile, port, key)
            except OSError as error:
                raise companions.CompanionSetupError(f"Port {_PORT} is unavailable. Check Automatic Downloads.") from error
            threading.Thread(target=_server.serve_forever, args=(0.1,), name="rss-preset", daemon=True).start()
        if (_server.profile, _server.port, _server.key) != (profile, port, key):
            raise companions.CompanionSetupError("Restart Automatic Downloads before changing profiles.")
        return f"http://127.0.0.1:{_server.server_port}{_path(key, source)}"


def stop():
    global _server
    with _LOCK:
        if _server is not None:
            _server.shutdown()
            _server.server_close()
            _server = None
