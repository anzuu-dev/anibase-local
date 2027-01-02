"""Sonarr-driven, loopback-only adapter for the active release feed."""

import hmac
import os
import threading
import time
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from anibase.desktop import companions, rss_sources
from anibase.integrations.sonarr import series_api
from anibase.utils import safe_provider_get

_PORT = 18983
_LOCK = threading.Lock()
_server = None


def preset(options):
    return next((item for item in rss_sources.MANUAL_PRESETS
                 if item.key == options.get("rss_source") and item.url == options.get("rss_url")), None)


def source_for(options):
    if options.get("rss_source", rss_sources.CUSTOM) == rss_sources.CUSTOM:
        url = rss_sources.custom_url(options)
        if url.startswith("https://"):
            return rss_sources.Source(rss_sources.CUSTOM, "Custom RSS", url)
        return None
    selected = options.get("rss_active", options.get("rss_source"))
    return preset(options) or next((item for item in rss_sources.APPROVED
                                    if item.key == selected and item.url == options.get("rss_url")), None)


def last_issue(profile, options):
    """Read the last source check without making a provider request from the UI."""
    server = _server
    if server is None or server.profile != profile:
        return None
    source, library, issue = server.last_check
    if source and source == source_for(options) and (issue != "matching_failed" or library == options.get("library_path")):
        return issue
    return None


def _path(key, source):
    identifier = f"{source.key}/{source.url}" if source.key == rss_sources.CUSTOM else source.key
    token = hmac.digest(key.encode(), b"AniBase RSS/" + identifier.encode(), "sha256").hex()
    return f"/rss/{token}"


def _download(url):
    from anibase.desktop.rss_matching import MAX_BYTES

    deadline = time.monotonic() + 10
    allowed_hosts = ("subsplease.org",) if any(source.url == url for source in rss_sources.MANUAL_PRESETS) else None
    with safe_provider_get(url, allowed_hosts=allowed_hosts, stream=True, timeout=6,
                           max_redirects=0 if allowed_hosts else 3, deadline=deadline, https_only=True) as response:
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


class _SourceUnavailable(Exception):
    pass


class _SubscriptionsChanged(Exception):
    pass


class _Feed(HTTPServer):
    allow_reuse_address = os.name != "nt"

    def __init__(self, profile, port, key):
        self.profile = profile
        self.port = port
        self.key = key
        self.cache = {}
        self.retry = 0
        self.retry_source = None
        self.retry_issue = None
        self.last_check = (None, None, None)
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
            options = _read_state(self.profile).get("options", {})
            return source_for(options), options.get("library_path")
        return None, None

    def read_items(self, source, adapter):
        now = time.monotonic()
        expires, items = self.cache.get(source, (0, None))
        if now < expires:
            return items
        if source == self.retry_source and now < self.retry:
            raise _SourceUnavailable(self.retry_issue)
        try:
            items = adapter.read_items(_download(source.url))
        except _RateLimited as error:
            self.retry_source, self.retry_issue = source, "rate_limited"
            self.retry = time.monotonic() + error.delay
            raise _SourceUnavailable(self.retry_issue) from error
        except Exception as error:
            self.retry_source, self.retry_issue = source, "unavailable"
            self.retry = time.monotonic() + 60
            raise _SourceUnavailable(self.retry_issue) from error
        if self.retry_source == source:
            self.retry = 0
        self.cache = {source: (time.monotonic() + 300, items)}
        return items

    def render(self, source, library_path):
        from anibase.desktop import custom_rss, rss_matching, subscriptions

        is_preset = source in rss_sources.MANUAL_PRESETS
        adapter = rss_matching if is_preset else custom_rss
        items = self.read_items(source, adapter)
        library = Path(library_path or "")
        eligible = subscriptions.active_in_library(self.profile, library)
        if not eligible:
            return adapter.render(items, [], None)
        from anibase.desktop.import_recovery import remember_matches

        matches = {}
        with series_api(self.port, self.key, self.profile / "sonarr") as call:
            if is_preset:
                data = rss_matching.render(items, eligible, call, resolution=source.resolution, matches=matches)
            else:
                data = custom_rss.render(items, eligible, call)
        if subscriptions.active_in_library(self.profile, library) != eligible:
            raise _SubscriptionsChanged
        if matches:
            remember_matches(self.profile, source, matches)
        return data


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        try:
            source, library_path = self.server.selected()
            if (not source or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
                    or not hmac.compare_digest(self.path.encode(), _path(self.server.key, source).encode())):
                self.send_error(404)
                return
        except Exception:
            self.send_error(503)
            return
        try:
            data = self.server.render(source, library_path)
            if self.server.selected() != (source, library_path):
                self.send_error(404)
                return
        except _SubscriptionsChanged:
            self.send_error(503)
            return
        except _SourceUnavailable as error:
            self.server.last_check = (source, library_path, error.args[0])
            self.send_error(503)
            return
        except Exception:
            self.server.last_check = (source, library_path, "matching_failed")
            self.send_error(503)
            return
        self.server.last_check = (source, library_path, None)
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
            threading.Thread(target=_server.serve_forever, args=(0.1,), name="downloads-rss", daemon=True).start()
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
