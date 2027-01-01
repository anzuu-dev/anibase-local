"""Resolve subscription candidates from AniBase identity and the Sonarr catalog."""

import re
import unicodedata

from anibase.integrations.anime_ids import tvdb_candidates
from anibase.integrations.sonarr import _records


_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
_SEASON = re.compile(
    r"\b(?:(?:s|season\s*)0*(\d{1,4})|(\d{1,4})(?:st|nd|rd|th) season|("
    + "|".join(_ORDINALS) + r") season)\b"
)
_ROMAN = {"ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6}
_PART = re.compile(
    r"\b(?:part|cour)\s*(?:\d+|[ivx]+)\b|\b(?:\d+(?:st|nd|rd|th)|first|second) (?:part|cour)\b"
    r"|第\s*\d+\s*(?:クール|部)"
)


def _words(title):
    if not isinstance(title, str):
        return ""
    text = unicodedata.normalize("NFKC", title).casefold()
    return " ".join(re.findall(r"[^\W_]+", text))


def _season_words(title):
    def replace(match):
        number = match[1] or match[2] or str(_ORDINALS.index(match[3]) + 1)
        return f"s{int(number)}"

    words = _SEASON.sub(replace, _words(title))
    base, _, last = words.rpartition(" ")
    if base and last in _ROMAN and base.split()[-1] != "act":
        return f"{base} s{_ROMAN[last]}"
    return words


def season_qualified(title):
    return bool(re.search(r"\bs\d+\b", _season_words(title)))


def title_key(title):
    """Keep non-Latin letters and normalize season markers without guessing a TVDB season."""
    return re.sub(r"\bof the\b", "of", _season_words(title)).replace(" ", "")


def split_cour(title):
    return bool(_PART.search(_words(title)))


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
    names = source["titles"]
    if any(split_cour(name) for name in names):
        return False
    # A translated base title must not hide an explicit sequel in another language.
    if season == 1 and any(re.search(r"\bs(?!1\b)\d+\b", _season_words(name)) for name in names):
        return False
    titles = {title_key(name) for name in names} - {""}
    canonical = title_key(series["title"])
    generic = {canonical}
    scoped = {}
    for alias in series.get("alternateTitles") or []:
        if not isinstance(alias, dict):
            continue
        key = title_key(alias.get("title"))
        number = alias.get("seasonNumber")
        if number in (None, -1):
            generic.add(key)
        elif key in titles and type(number) is int:
            scoped.setdefault(number, set()).add(key)
    if scoped and set(scoped) != {season}:
        return False
    if season == 1:
        return bool(source["year"] and source["year"] == series.get("year")
                    and (titles & generic or scoped))
    # Never infer a later TVDB season from the series title or an ordinal alone.
    return bool(scoped.get(season, set()) - generic)


def find_candidates(call, source, query=""):
    mapped, conflict = tvdb_candidates(source["anilist_id"], source["mal_id"]) if not query else (set(), False)
    results = {}
    for tvdb in sorted({pair[0] for pair in mapped})[:3]:
        rows = [row for row in lookup_series(call, f"tvdb:{tvdb}") if row["tvdbId"] == tvdb]
        if len(rows) > 1:
            conflict = True
        if rows:
            results[tvdb] = rows[0]
    expected = source["local_season_number"]

    def eligible(row):
        numbers = seasons(row)
        return [n for n in numbers if expected is None or n == expected]

    if not any(eligible(row) for row in results.values()) or len(mapped) != 1 or conflict:
        # Bounded fallback for a missing English title. Manual searches stay literal.
        terms = [query] if query else source["titles"][:3]
        for term in terms:
            if query.isascii() and query.isdecimal():
                term = f"tvdb:{query}"
            for row in lookup_series(call, term)[:8]:
                if eligible(row):
                    results.setdefault(row["tvdbId"], row)
            if any(eligible(row) for row in results.values()):
                break

    candidates = []
    resolved = None
    for tvdb, series in results.items():
        numbers = eligible(series)
        if not numbers:
            continue
        matches = [n for n in numbers if (tvdb, n) in mapped]
        suggested = matches[0] if len(matches) == 1 and not conflict else None
        candidates.append({"tvdb_id": tvdb, "title": series["title"], "year": series.get("year"),
                           "seasons": numbers, "suggested_season": suggested})
        if len(mapped) == 1 and suggested and _title_matches(source, series, suggested):
            resolved = (tvdb, suggested)
    return candidates, resolved
