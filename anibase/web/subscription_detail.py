"""Signed detail context and Sonarr candidate choices for Automatic Downloads."""

import json
import re
import secrets

from itsdangerous import SignatureExpired, URLSafeTimedSerializer

from anibase.metadata import normalize_provider_id
from anibase.web.helpers import is_local_request

_signer = URLSafeTimedSerializer(secrets.token_urlsafe(32))


def detail_context(info, *, anilist_id=None, mal_id=None, local_name=None, local_season=None):
    if not is_local_request():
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
    names = [info.get(field) for field in ("title_english", "title", "title_romaji", "title_native", "name")]
    names.append(local_name)
    synonyms = info.get("synonyms")
    if isinstance(synonyms, list):
        names.extend(synonyms[:6])
    titles = list(dict.fromkeys(value.strip()[:180] for value in names if isinstance(value, str) and value.strip()))
    if not titles:
        return None
    match = re.fullmatch(r"Season ([0-9]{1,4})", local_season or "", flags=re.IGNORECASE)
    data = {"keys": keys, "titles": titles, "year": normalize_provider_id(info.get("year")),
            "anilist_id": anilist_id, "mal_id": mal_id, "local_name": local_name,
            "local_season": local_season, "local_season_number": int(match[1]) if match else None}
    # Preserve the route's 4096-character signed context limit even for long native titles.
    token = _signer.dumps(data, salt="subscription-detail")
    while len(token) > 4096 and len(titles) > 1:
        titles.pop()
        token = _signer.dumps(data, salt="subscription-detail")
    return token if len(token) <= 4096 else None


def read_detail(token):
    return _signer.loads(token, salt="subscription-detail", max_age=43200)


def sign_saved_subscription(reference):
    return _signer.dumps(reference, salt="saved-subscription")


def read_saved_subscription(token):
    if not isinstance(token, str) or len(token) > 4096:
        raise ValueError("Invalid saved subscription")
    return _signer.loads(token, salt="saved-subscription", max_age=43200)


def sign_choice(source, tvdb_id, seasons, revision):
    return _signer.dumps({"keys": source["keys"], "tvdb_id": tvdb_id, "seasons": seasons, "revision": revision},
                         salt="subscription-choice")


def read_choice(source, token, season):
    choice = _signer.loads(token, salt="subscription-choice", max_age=900)
    if choice["keys"] != source["keys"] or type(season) is not int or season not in choice["seasons"]:
        raise ValueError("Invalid series and season choice")
    return {**choice, "season": season}


def sign_episode_preview(source, reference):
    return _signer.dumps({"detail_keys": source["keys"], "subscription": reference},
                         salt="subscription-episode-preview")


def read_episode_preview(source, token):
    if not isinstance(token, str) or len(token) > 4096:
        raise ValueError("Invalid episode preview")
    preview = _signer.loads(token, salt="subscription-episode-preview", max_age=900)
    if preview["detail_keys"] != source["keys"]:
        raise ValueError("The episode preview belongs to a different detail")
    return preview["subscription"]


def sign_episode_context(context):
    return _signer.dumps(context, salt="subscription-episode-selection")


def read_episode_context(token):
    if not isinstance(token, str) or len(token) > 16384:
        raise ValueError("Invalid episode selection context")
    return _signer.loads(token, salt="subscription-episode-selection", max_age=900)


def sign_source_cursor(cursor):
    return _signer.dumps(cursor, salt="subscription-source-cursor")


def read_source_cursor(token):
    if not isinstance(token, str) or len(token) > 16384:
        raise ValueError("Invalid episode source cursor")
    try:
        return _signer.loads(token, salt="subscription-source-cursor", max_age=120)
    except SignatureExpired:
        # An expired snapshot starts a new check with the same verified detail.
        return None
