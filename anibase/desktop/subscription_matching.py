"""Resolve subscription candidates from AniBase identity and the Sonarr catalog."""

from anibase.integrations.anime_ids import tvdb_candidates
from anibase.integrations.sonarr import _records
from anibase.metadata import extract_season_part_signature, normalize_season_match_title


def seasons(series):
    return sorted({
        item["seasonNumber"] for item in (series.get("seasons") or [])
        if isinstance(item, dict) and type(item.get("seasonNumber")) is int and item["seasonNumber"] > 0
    })


def lookup_series(call, term):
    return [
        item for item in _records(call("series/lookup", query={"term": term}))
        if type(item.get("tvdbId")) is int and item["tvdbId"] > 0
        and isinstance(item.get("title"), str) and item["title"].strip()
    ]


def _title_matches(source, series, season):
    titles = {normalize_season_match_title(title) for title in source["titles"]}
    canonical = normalize_season_match_title(series["title"])
    if season == 1:
        return bool(source["year"] and source["year"] == series.get("year") and canonical in titles)
    # A later season requires an alias scoped to that season. A series title
    # alone could match any installment or cour.
    return any(
        alias.get("seasonNumber") == season and normalize_season_match_title(alias.get("title")) in titles
        for alias in (series.get("alternateTitles") or []) if isinstance(alias, dict) and alias.get("title")
    )


def find_candidates(call, source, query=""):
    mapped, conflict = tvdb_candidates(source["anilist_id"], source["mal_id"]) if not query else (set(), False)
    results = {}
    for tvdb in sorted({pair[0] for pair in mapped})[:3]:
        results.update((row["tvdbId"], row) for row in lookup_series(call, f"tvdb:{tvdb}") if row["tvdbId"] == tvdb)
    if not results or len(mapped) != 1 or conflict:
        term = query or source["titles"][0]
        if query.isascii() and query.isdecimal():
            term = f"tvdb:{query}"
        results.update((row["tvdbId"], row) for row in lookup_series(call, term)[:8])

    expected = source["local_season_number"]
    candidates = []
    resolved = None
    for tvdb, series in results.items():
        numbers = seasons(series)
        if expected:
            numbers = [n for n in numbers if n == expected]
        if not numbers:
            continue
        matches = [n for n in numbers if (tvdb, n) in mapped]
        candidates.append({"tvdb_id": tvdb, "title": series["title"], "year": series.get("year"),
                           "seasons": numbers, "suggested_season": matches[0] if len(matches) == 1 else None})
        if len(mapped) != 1 or conflict or len(matches) != 1:
            continue
        season = matches[0]
        has_part = any(extract_season_part_signature(title)[1] for title in source["titles"])
        if not has_part and _title_matches(source, series, season):
            resolved = (tvdb, season)
    return candidates, resolved
