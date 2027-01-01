"""Signed detail context and Sonarr candidate choices for Complete."""

import json
import re
import secrets

from itsdangerous import URLSafeTimedSerializer

from anibase.desktop.companions import complete_bundle
from anibase.metadata import normalize_provider_id
from anibase.web.helpers import is_local_request

_signer = URLSafeTimedSerializer(secrets.token_urlsafe(32))


def detail_context(info, *, anilist_id=None, mal_id=None, local_name=None, local_season=None):
    if not is_local_request():
        return None
    try:
        if complete_bundle() is None:
            return None
    except (OSError, ValueError):
        return None
    info = info or {}
    kind = str(info.get("format") or "").strip().lower()
    if kind and kind not in ("tv", "tv short", "tv_short", "ona", "ova"):
        return None
    anilist_id, mal_id = normalize_provider_id(anilist_id), normalize_provider_id(mal_id)
    keys = [f"{provider}:{value}" for provider, value in (("anilist", anilist_id), ("mal", mal_id)) if value]
    if local_name:
        keys.append("local:" + json.dumps([local_name, local_season], ensure_ascii=False))
    if not keys:
        return None
    names = [info.get(field) for field in ("title_english", "title", "title_romaji", "name")]
    names += [local_name]
    titles = list(dict.fromkeys(value.strip()[:180] for value in names if isinstance(value, str) and value.strip()))
    if not titles:
        return None
    match = re.fullmatch(r"Season ([0-9]{1,4})", local_season or "", flags=re.IGNORECASE)
    return _signer.dumps({"keys": keys, "titles": titles, "year": normalize_provider_id(info.get("year")),
                          "anilist_id": anilist_id, "mal_id": mal_id, "local_name": local_name,
                          "local_season": local_season, "local_season_number": int(match[1]) if match else None},
                         salt="subscription-detail")


def read_detail(token):
    return _signer.loads(token, salt="subscription-detail", max_age=43200)


def sign_choice(source, tvdb_id, seasons, revision):
    return _signer.dumps({"keys": source["keys"], "tvdb_id": tvdb_id, "seasons": seasons, "revision": revision},
                         salt="subscription-choice")


def read_choice(source, token, season):
    choice = _signer.loads(token, salt="subscription-choice", max_age=900)
    if choice["keys"] != source["keys"] or type(season) is not int or season not in choice["seasons"]:
        raise ValueError("Invalid series and season choice")
    return {**choice, "season": season}
