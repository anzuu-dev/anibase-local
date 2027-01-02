"""Look up TVDB identifiers in Kometa's public MIT-licensed anime mapping."""

import json
import time

import requests

_URL = "https://raw.githubusercontent.com/Kometa-Team/Anime-IDs/master/anime_ids.json"
_MAX_BYTES = 4 * 1024 * 1024
_cache = (0.0, ())


def _records():
    global _cache
    started = time.monotonic()
    if started < _cache[0]:
        return _cache[1]
    rows = _cache[1]
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.get(_URL, timeout=(2, 3), allow_redirects=False, stream=True) as response:
                if response.status_code != 200:
                    raise ValueError("Mapping unavailable")
                payload = bytearray()
                for chunk in response.iter_content(8192):
                    if len(payload) + len(chunk) > _MAX_BYTES or time.monotonic() - started > 5:
                        raise ValueError("Mapping response exceeded its limits")
                    payload.extend(chunk)
                document = json.loads(payload)
        if not isinstance(document, dict):
            raise ValueError("Invalid mapping")
        rows = tuple(row for row in document.values() if isinstance(row, dict))
    except (requests.RequestException, ValueError, RecursionError):
        # Fall back to the last fetched mapping or manual Sonarr lookup.
        _cache = (started + 300, rows)
    else:
        _cache = (started + 86400, rows)
    return rows


def _ids(value):
    if isinstance(value, (str, int)) and len(str(value)) < 200:
        return {part.strip() for part in str(value).split(",") if part.strip().isdigit()}
    return set()


def tvdb_candidates(anilist_id, mal_id):
    """Return mapped series/season pairs and flag disagreements between namespaces."""
    if not (anilist_id or mal_id):
        return set(), False
    candidates = set()
    conflict = False
    for row in _records():
        anilist_ids, mal_ids = (_ids(row.get(field)) for field in ("anilist_id", "mal_id"))
        matches_anilist = str(anilist_id) in anilist_ids
        matches_mal = str(mal_id) in mal_ids
        if not (matches_anilist or matches_mal):
            continue
        tvdb, season = row.get("tvdb_id"), row.get("tvdb_season")
        if type(tvdb) is int and tvdb > 0:
            candidates.add((tvdb, season if type(season) is int and season > 0 else None))
        if (anilist_id and anilist_ids and not matches_anilist) or (mal_id and mal_ids and not matches_mal):
            conflict = True
    return candidates, conflict


def single_anilist_season(tvdb, season, *, anilist_id, mal_id):
    """Resolve a detail to one AniList entry covering the selected TVDB season."""
    candidates, conflict = tvdb_candidates(anilist_id, mal_id)
    if conflict or candidates != {(tvdb, season)}:
        return None

    entries = {
        (frozenset(_ids(row.get("anilist_id"))), frozenset(_ids(row.get("mal_id"))))
        for row in _records()
        if row.get("tvdb_id") == tvdb and row.get("tvdb_season") == season
    }
    if len(entries) != 1:
        return None
    anilist_ids, mal_ids = entries.pop()
    if (len(anilist_ids) != 1 or len(mal_ids) > 1
            or (anilist_id and str(anilist_id) not in anilist_ids)
            or (mal_id and str(mal_id) not in mal_ids)):
        return None
    return int(next(iter(anilist_ids)))
