"""Validated, explicitly provisioned loopback Torznab sources for episode requests."""

import hashlib
import json
import re
import time
from urllib.parse import urlsplit
from xml.etree import ElementTree

import requests

from anibase.integrations.sonarr import (
    SonarrDiagnosticError,
    _managed_record,
    _provider_payload,
    _record_id,
    _records,
)

NAME = "AniBase Episode Search"
FILENAME = "episode-source.json"
FLAGS = ("enableRss", "enableAutomaticSearch", "enableInteractiveSearch")
HASH = re.compile(r"[0-9a-fA-F]{40}")
_MAX = 1024 * 1024
_TORZNAB = "{http://torznab.com/schemas/2015/feed}attr"
_BASE = re.compile(r"http://127\.0\.0\.1:([0-9]{1,5})(?:/[A-Za-z0-9_-]+)*")


class SourceUnavailable(Exception):
    pass


def identity(source):
    if source is not None:
        return hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()


def configured(profile):
    """Accept only an explicitly configured, credential-free local adapter."""
    try:
        with (profile / FILENAME).open("rb") as stream:
            data = json.loads(stream.read(4097))
        if not isinstance(data, dict) or set(data) != {"schema", "scope", "url"} or data["schema"] != 1:
            return None
        match = _BASE.fullmatch(data["url"]) if isinstance(data["url"], str) else None
        if data["scope"] in ("archive", "rss_window") and match and 0 < int(match[1]) < 65536:
            return data
    except (OSError, ValueError, RecursionError):
        pass
    return None


def owned_indexer(row, source, client_id):
    if not row or not source or type(client_id) is not int or client_id <= 0:
        return False
    fields = row.get("fields")
    if not isinstance(fields, list) or any(not isinstance(field, dict) for field in fields):
        return False
    values = {field.get("name"): field.get("value") for field in fields if isinstance(field.get("name"), str)}
    return (row.get("name") == NAME and row.get("implementation") == "Torznab"
            and row.get("downloadClientId") == client_id and row.get("tags") == []
            and values.get("baseUrl") == source["url"] and values.get("apiPath") == "/api"
            and not values.get("apiKey") and values.get("categories") == [5070]
            and values.get("animeCategories") == [5070])


def _xml(source, **query):
    deadline = time.monotonic() + 4
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.get(source["url"] + "/api", params=query, timeout=(1, 2),
                             allow_redirects=False, stream=True) as response:
                if response.status_code != 200:
                    raise SourceUnavailable
                data = bytearray()
                for chunk in response.iter_content(16384):
                    if len(data) + len(chunk) > _MAX or time.monotonic() >= deadline:
                        raise SourceUnavailable
                    data.extend(chunk)
        if b"\0" in data or b"<!" in data or b"\xef\xbb\xbf" in data:
            raise SourceUnavailable
        return ElementTree.fromstring(data.decode("utf-8"))
    except (requests.RequestException, ValueError, ElementTree.ParseError) as error:
        raise SourceUnavailable from error


def _caps(source):
    root = _xml(source, t="caps")
    rule = root.find("searching/tv-search")
    if (root.tag != "caps" or rule is None or rule.get("available") != "yes"
            or not {"q", "season", "ep"}.issubset(rule.get("supportedParams", "").split(","))):
        raise SourceUnavailable


def install(call, upsert, source, client_id):
    indexers = _records(call("indexer"))
    current = _managed_record(indexers, NAME)
    rss = _managed_record(indexers, "AniBase RSS")
    if any(any(row.get(flag) for flag in FLAGS) and row is not rss and row is not current for row in indexers):
        raise SonarrDiagnosticError("sonarr_setup_conflict")
    if current and not owned_indexer(current, source, client_id):
        raise SonarrDiagnosticError("sonarr_setup_conflict")
    try:
        _caps(source)
    except SourceUnavailable as error:
        raise SonarrDiagnosticError("sonarr_api_error") from error
    payload = _provider_payload(call("indexer/schema"), "Torznab", {
        "baseUrl": source["url"], "apiPath": "/api", "apiKey": "", "categories": [5070], "animeCategories": [5070],
    }, name=NAME, enableRss=False, enableAutomaticSearch=False, enableInteractiveSearch=True,
        downloadClientId=client_id, tags=[], priority=10)
    return upsert("indexer", payload, current)


def active(call, profile, config):
    source = configured(profile)
    if not source:
        return None
    indexers = _records(call("indexer"))
    resources = config.get("resources", {})
    current = _managed_record(indexers, NAME)
    rss = _managed_record(indexers, "AniBase RSS")
    if (current is None or not owned_indexer(current, source, resources.get("download_client_id"))
            or _record_id(current) != resources.get("episode_indexer_id")
            or tuple(current.get(flag) for flag in FLAGS) != (False, False, True)
            or (rss and (rss.get("enableInteractiveSearch") or rss.get("enableAutomaticSearch")))
            or any(any(row.get(flag) for flag in FLAGS) and row is not rss and row is not current for row in indexers)):
        return None
    return {**source, "indexer_id": current["id"]}


def search(source, title, season, number):
    """Independently confirm source results; Sonarr alone conflates error and empty."""
    root = _xml(source, t="tvsearch", q=title, season=season, ep=number, cat=5070)
    channel = root.find("channel")
    if root.tag != "rss" or channel is None or root.find(".//error") is not None:
        raise SourceUnavailable
    items = channel.findall("item")
    if len(items) > 200:
        raise SourceUnavailable
    for metadata in channel:
        if metadata.tag.rsplit("}", 1)[-1] == "response":
            if metadata.get("offset") != "0" or metadata.get("total") != str(len(items)):
                raise SourceUnavailable
    results = set()
    for item in items:
        guid = item.findtext("guid", "").strip()
        digest = next((attr.get("value") for attr in item.findall(_TORZNAB) if attr.get("name") == "infohash"), None)
        if not guid or len(guid) > 512 or not isinstance(digest, str) or not HASH.fullmatch(digest):
            raise SourceUnavailable
        results.add((guid, digest.lower()))
    return results


def local_release(source, url):
    if not isinstance(url, str):
        return False
    try:
        target, base = urlsplit(url), urlsplit(source["url"])
        return target.scheme == base.scheme and target.netloc == base.netloc
    except ValueError:
        return False
