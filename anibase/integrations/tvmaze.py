"""Read public TVmaze episode metadata for an already confirmed TVDB identity."""

import json
import time
from collections import OrderedDict
from threading import Lock

from requests import RequestException

from anibase.utils import safe_provider_get

# Metadata is CC BY-SA, see https://www.tvmaze.com/api#licensing.
_ORIGIN = "https://api.tvmaze.com"
_ATTRIBUTION = {"name": "TVmaze", "url": "https://www.tvmaze.com/", "license": "CC BY-SA"}
_MAX_BYTES = 2 * 1024 * 1024
_CACHE = OrderedDict()
_LOCK = Lock()
_BACKOFF_UNTIL = 0.0


def _read(path, deadline):
    global _BACKOFF_UNTIL
    with safe_provider_get(
        _ORIGIN + path, allowed_hosts=("api.tvmaze.com",), max_redirects=1,
        https_only=True, stream=True, deadline=deadline, headers={"User-Agent": "AniBase Local"},
    ) as response:
        if response.status_code == 429:
            retry = str(response.headers.get("Retry-After", ""))
            delay = min(3600, int(retry)) if retry.isdecimal() and len(retry) <= 4 else 60
            _BACKOFF_UNTIL = time.monotonic() + max(10, delay)
            return None
        if response.status_code != 200:
            return None
        payload = bytearray()
        for part in response.iter_content(chunk_size=16384):
            if len(payload) + len(part) > _MAX_BYTES or time.monotonic() >= deadline:
                return None
            payload.extend(part)
        return json.loads(payload)


def episode_catalog(tvdb_id):
    """Return bounded, attributable display metadata or None for an unverified show."""
    if type(tvdb_id) is not int or tvdb_id <= 0 or not _LOCK.acquire(blocking=False):
        return None
    try:
        now = time.monotonic()
        cached = _CACHE.get(tvdb_id)
        if cached and cached[0] > now:
            _CACHE.move_to_end(tvdb_id)
            return cached[1]
        if now < _BACKOFF_UNTIL:
            return None
        try:
            show = _read(f"/lookup/shows?thetvdb={tvdb_id}", now + 5)
            externals = show.get("externals") if isinstance(show, dict) else None
            show_id = show.get("id") if isinstance(show, dict) else None
            mapped_id = externals.get("thetvdb") if isinstance(externals, dict) else None
            if (type(mapped_id) is not int or mapped_id != tvdb_id
                    or type(show_id) is not int or show_id <= 0):
                result = None
            else:
                rows = _read(f"/shows/{show_id}/episodes", now + 5)
                result = None
                if isinstance(rows, list) and rows:
                    seasons = _read(f"/shows/{show_id}/seasons", now + 5)
                    orders = {}
                    if isinstance(seasons, list):
                        for item in seasons:
                            number = item.get("number") if isinstance(item, dict) else None
                            if type(number) is not int or number in orders:
                                orders.clear()
                                break
                            orders[number] = item.get("episodeOrder")
                    result = rows, orders, _ATTRIBUTION
        except (RequestException, OSError, ValueError, RecursionError):
            result = None
        _CACHE[tvdb_id] = (now + (600 if result else 60), result)
        _CACHE.move_to_end(tvdb_id)
        if len(_CACHE) > 64:
            _CACHE.popitem(last=False)
        return result
    finally:
        _LOCK.release()
