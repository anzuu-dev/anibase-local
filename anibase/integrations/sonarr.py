"""Diagnostics and configuration for the Sonarr instance owned by AniBase."""

import json
import re
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode

import requests

from anibase.utils import is_shutdown_requested, wait_for_shutdown

_MAX_RESPONSE_BYTES = 256 * 1024
_TIMEOUT = (1, 3)
_PASSWORD_MASK = "********"
_HEALTH_LEVELS = ("ok", "notice", "warning", "error")
RELEASE_PROFILE_REVISION = 2
_HD_GROUP_ID = 1000
_PROFILE_NAME = "AniBase 1080p / 720p"
_SUBTITLE_LABEL = r"(?:sub(?:title)?s?|hardsub|softsub)"
_RELEASE_SEPARATOR = r"[ ._\-]*"
_PACK_PATTERN = (
    r"(?i)(?:\b(?:batch|season[ ._-]*pack|complete[ ._-]*season)\b"
    r"|(?<!\d)\d{2,3}\s*[-~–]\s*\d{2,3}(?=\s*[\[(]?(?:720|1080)p\b)"
    r"|[\[(]\s*(?:ep?\.?\s*)?\d{1,4}\s*[-~–]\s*\d{1,4}\s*[\])]"
    r"|\bS\d{1,4}E\d{1,4}(?:E\d{1,4}|[ ._]*-[ ._]*(?:S\d{1,4})?E?\d{1,4})\b)"
)


def _subtitle_release_pattern(language):
    return rf"(?i)\b(?:{_SUBTITLE_LABEL}{_RELEASE_SEPARATOR}{language}|{language}{_RELEASE_SEPARATOR}{_SUBTITLE_LABEL})\b"


_RELEASE_FORMATS = (
    ("AniBase Indonesian Subtitles", "ReleaseTitleSpecification",
     _subtitle_release_pattern(r"(?:indo(?:nesian)?|bahasa(?:[ ._\-]+indonesia)?|id|ind)"), 100),
    ("AniBase English Subtitles", "ReleaseTitleSpecification",
     _subtitle_release_pattern(r"(?:english|eng|en)"), 10),
    ("AniBase 1080p", "ResolutionSpecification", 1080, 1),
    # Even the highest combined subtitle and resolution scores must stay below zero.
    ("AniBase Episode Packs", "ReleaseTitleSpecification", _PACK_PATTERN, -1000),
)
_ERROR_MESSAGES = {
    "sonarr_unreachable": "The managed Sonarr service is not responding.",
    "sonarr_auth_failed": "The managed Sonarr service rejected its API key.",
    "sonarr_api_error": "The managed Sonarr service returned an API error.",
    "sonarr_invalid_response": "The managed Sonarr service returned an invalid diagnostic response.",
    "sonarr_wrong_instance": "The Sonarr API did not identify the managed profile.",
    "sonarr_setup_conflict": "Sonarr has conflicting configuration in the managed profile.",
    "sonarr_setup_timeout": "Sonarr setup was interrupted or timed out.",
    "sonarr_rss_rejected": "Sonarr could not validate the RSS feed. Check the feed URL and retry.",
}


class SonarrDiagnosticError(Exception):
    def __init__(self, code, *, status_code=None):
        self.code = code
        self.status_code = status_code
        super().__init__(_ERROR_MESSAGES[code])


def _exchange(session, url, *, method="GET", data=None, deadline=None, expect_json=True,
              response_limit=_MAX_RESPONSE_BYTES):
    timeout = _TIMEOUT
    if deadline is not None:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or is_shutdown_requested():
            raise SonarrDiagnosticError("sonarr_setup_timeout")
        timeout = (min(2, remaining), min(8, remaining))
    try:
        options = {"timeout": timeout, "allow_redirects": False, "stream": True}
        response = session.get(url, **options) if method == "GET" else session.request(method, url, json=data, **options)
        with response:
            if response.status_code in (401, 403):
                raise SonarrDiagnosticError("sonarr_auth_failed")
            if (response.status_code == 400 and method in ("POST", "PUT")
                    and re.search(r"/api/v3/indexer(?:/test|/\d+)?$", url)):
                raise SonarrDiagnosticError("sonarr_rss_rejected")
            if not 200 <= response.status_code < 300:
                raise SonarrDiagnosticError("sonarr_api_error", status_code=response.status_code)
            if not expect_json:
                return None
            payload = bytearray()
            for chunk in response.iter_content(chunk_size=8192):
                if len(payload) + len(chunk) > response_limit:
                    raise SonarrDiagnosticError("sonarr_invalid_response")
                if deadline is not None and time.monotonic() >= deadline:
                    raise SonarrDiagnosticError("sonarr_setup_timeout")
                payload.extend(chunk)
    except requests.RequestException:
        raise SonarrDiagnosticError("sonarr_unreachable") from None

    try:
        return json.loads(payload)
    except (ValueError, RecursionError):
        raise SonarrDiagnosticError("sonarr_invalid_response") from None


def _origin(port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid managed Sonarr port")
    return f"http://127.0.0.1:{port}/api/v3"


def _session(api_key):
    session = requests.Session()
    session.trust_env = False
    session.headers.update({"X-Api-Key": api_key, "Accept": "application/json"})
    return session


def _verify_identity(status, profile):
    if not isinstance(status, dict):
        raise SonarrDiagnosticError("sonarr_invalid_response")
    version = status.get("version")
    app_data = status.get("appData")
    if not isinstance(version, str) or not isinstance(app_data, str):
        raise SonarrDiagnosticError("sonarr_invalid_response")
    try:
        reported_profile = Path(app_data)
        same_profile = reported_profile.is_absolute() and reported_profile.resolve() == profile.resolve()
    except (OSError, RuntimeError, ValueError):
        same_profile = False
    if status.get("appName") != "Sonarr" or not re.fullmatch(r"4\.\d+\.\d+(?:\.\d+)?", version) or not same_profile:
        raise SonarrDiagnosticError("sonarr_wrong_instance")
    return version


def _health_counts(checks):
    if not isinstance(checks, list):
        raise SonarrDiagnosticError("sonarr_invalid_response")
    health = dict.fromkeys(_HEALTH_LEVELS, 0)
    for check in checks:
        level = check.get("type") if isinstance(check, dict) else None
        if level not in _HEALTH_LEVELS:
            raise SonarrDiagnosticError("sonarr_invalid_response")
        health[level] += 1
    return health


def _rss_health(indexers, checks):
    """Use Sonarr's local diagnostics without polling the external feed again."""
    enabled = [item for item in _records(indexers) if item.get("enableRss")]
    if (len(enabled) != 1 or enabled[0].get("implementation") != "TorrentRssIndexer"
            or not _managed_record(enabled, "AniBase RSS")):
        return "missing"
    for check in checks:
        # Torrent RSS monitors new releases only. Sonarr independently warns
        # about the absence of a search provider even when RSS is healthy.
        source = str(check.get("source", "")).lower()
        if source == "indexersearchcheck" and check.get("type") == "warning":
            continue
        if check.get("type") in ("warning", "error") and "indexer" in source:
            return "warning"
    return "configured"


def probe_sonarr(port: int, api_key: str, profile: Path, *, check_rss=False) -> dict:
    """Verify Sonarr v4 and its app data directory before reading health checks."""
    origin = _origin(port)
    with _session(api_key) as session:
        version = _verify_identity(_exchange(session, f"{origin}/system/status"), profile)
        checks = _exchange(session, f"{origin}/health")
        result = {"version": version, "health": _health_counts(checks)}
        if check_rss:
            result["rss_state"] = _rss_health(_exchange(session, f"{origin}/indexer"), checks)
        return result


@contextmanager
def series_api(port, api_key, profile):
    """Provide one bounded session after confirming the owned Sonarr instance."""
    origin = _origin(port)
    deadline = time.monotonic() + 25
    with _session(api_key) as session:
        def call(path, *, query=None, method="GET", data=None):
            suffix = "?" + urlencode(query, doseq=True) if query else ""
            return _exchange(session, f"{origin}/{path}{suffix}", method=method, data=data,
                             deadline=deadline, expect_json=method == "GET", response_limit=2 * 1024 * 1024)

        _verify_identity(call("system/status"), profile)
        yield call


def queue_records(call, *, series_id=None):
    """Read a bounded queue. A partial or shifting result cannot establish uniqueness."""
    query = {"pageSize": 100}
    if series_id is not None:
        query["seriesIds"] = series_id
    rows = []
    total = None
    seen = set()
    for page in range(1, 11):
        response = call("queue", query={**query, "page": page})
        if not isinstance(response, dict):
            raise SonarrDiagnosticError("sonarr_invalid_response")
        count = response.get("totalRecords")
        batch = _records(response.get("records"))
        if (type(count) is not int or count < 0 or count > 1000
                or (total is not None and count != total) or response.get("page", page) != page
                or len(batch) != min(query["pageSize"], count - len(rows))):
            raise SonarrDiagnosticError("sonarr_invalid_response")
        total = count
        if page > 1 or count > len(batch):
            for row in batch:
                identifier = row.get("id")
                if type(identifier) is not int or identifier in seen:
                    raise SonarrDiagnosticError("sonarr_invalid_response")
                seen.add(identifier)
        rows.extend(batch)
        if len(rows) == count:
            return rows
    raise SonarrDiagnosticError("sonarr_invalid_response")


def _record_id(resource):
    value = resource.get("id") if isinstance(resource, dict) else None
    if type(value) is not int or value <= 0:
        raise SonarrDiagnosticError("sonarr_invalid_response")
    return value


def _records(result):
    if not isinstance(result, list) or any(not isinstance(record, dict) for record in result):
        raise SonarrDiagnosticError("sonarr_invalid_response")
    return result


def _one(records, field, value):
    matches = [item for item in records if item.get(field) == value]
    if len(matches) > 1:
        raise SonarrDiagnosticError("sonarr_setup_conflict")
    return matches[0] if matches else None


def _managed_record(records, name):
    """Reuse an older managed entry by ID when renaming it during setup."""
    legacy_name = name.replace("AniBase ", "AniBase Complete ", 1)
    matches = [item for item in records if item.get("name") in (name, legacy_name)]
    if len(matches) > 1:
        raise SonarrDiagnosticError("sonarr_setup_conflict")
    return matches[0] if matches else None


def _provider_payload(schema, implementation, fields, **options):
    template = _one(_records(schema), "implementation", implementation)
    if template is None or not isinstance(template.get("fields"), list):
        raise SonarrDiagnosticError("sonarr_invalid_response")
    entries = _records(template["fields"])
    if not fields.keys() <= {entry.get("name") for entry in entries}:
        raise SonarrDiagnosticError("sonarr_invalid_response")
    return {
        **{key: template[key] for key in ("implementation", "configContract", "protocol") if key in template},
        "fields": [{**entry, "value": fields[entry["name"]]} if entry.get("name") in fields else entry
                   for entry in entries],
        "tags": [],
        **options,
    }


def _quality_profile(schema, scores):
    if not isinstance(schema, dict):
        raise SonarrDiagnosticError("sonarr_invalid_response")
    items = []
    for item in _records(schema.get("items")):
        items.extend(_records(item["items"]) if item.get("items") else [item])
    allowed = {720: [], 1080: []}
    disabled = []
    for item in items:
        quality = item.get("quality")
        if not isinstance(quality, dict):
            raise SonarrDiagnosticError("sonarr_invalid_response")
        resolution = quality.get("resolution")
        enabled = resolution in (720, 1080)
        row = {"quality": quality, "items": [], "allowed": enabled}
        (allowed[resolution] if enabled else disabled).append(row)
    if not all(allowed.values()):
        raise SonarrDiagnosticError("sonarr_invalid_response")
    formats = _records(schema.get("formatItems"))
    if not scores.keys() <= {row.get("format") for row in formats}:
        raise SonarrDiagnosticError("sonarr_invalid_response")
    return {
        **schema, "name": _PROFILE_NAME, "upgradeAllowed": False,
        "cutoff": _HD_GROUP_ID, "minFormatScore": 0,
        "items": disabled + [{"id": _HD_GROUP_ID, "name": "AniBase HD", "quality": None,
                              "items": allowed[720] + allowed[1080], "allowed": True}],
        "formatItems": [{**row, "score": scores.get(row["format"], 0)} for row in formats],
    }


@contextmanager
def _configuration_api(port, api_key, deadline):
    origin = _origin(port)
    with _session(api_key) as session:
        def call(path, *, method="GET", data=None, expect_json=True):
            try:
                return _exchange(session, f"{origin}/{path}", method=method, data=data, deadline=deadline,
                                 expect_json=expect_json)
            except SonarrDiagnosticError as error:
                if (error.code != "sonarr_unreachable" or method != "GET" or not path.startswith("indexer")
                        or deadline - time.monotonic() <= 2 or wait_for_shutdown(1)):
                    raise
                return _exchange(session, f"{origin}/{path}", deadline=deadline)

        def upsert(path, payload, current):
            if current is None:
                identifier = _record_id(call(path, method="POST", data=payload))
            else:
                identifier = _record_id(current)
                if "implementation" in payload and current.get("implementation") != payload["implementation"]:
                    raise SonarrDiagnosticError("sonarr_setup_conflict")
                if _configuration_matches(current, payload):
                    if path not in ("downloadclient", "indexer"):
                        return identifier
                    try:
                        # Sonarr resolves masked fields from this stored provider by ID.
                        call(f"{path}/test", method="POST", data=current, expect_json=False)
                        return identifier
                    except SonarrDiagnosticError as error:
                        if path != "downloadclient" or error.code != "sonarr_api_error":
                            raise
                call(f"{path}/{identifier}", method="PUT", data={**payload, "id": identifier}, expect_json=False)
            confirmed = call(f"{path}/{identifier}")
            if not isinstance(confirmed, dict) or not _configuration_matches(confirmed, payload):
                raise SonarrDiagnosticError("sonarr_invalid_response")
            return identifier

        yield call, upsert


def _release_profile(call, upsert, profile_id=None):
    current = _managed_record(_records(call("qualityprofile")), _PROFILE_NAME)
    if profile_id is not None and (current is None or _record_id(current) != profile_id):
        raise SonarrDiagnosticError("sonarr_setup_conflict")

    templates = _records(call("customformat/schema"))
    existing = _records(call("customformat"))
    scores = {}
    for name, implementation, value, score in _RELEASE_FORMATS:
        template = _one(templates, "implementation", implementation)
        if template is None or _one(_records(template.get("fields")), "name", "value") is None:
            raise SonarrDiagnosticError("sonarr_invalid_response")
        specification = {
            **template, "name": name, "negate": False, "required": True,
            "fields": [{**field, "value": value} if field["name"] == "value" else field
                       for field in template["fields"]],
        }
        found = _one(existing, "name", name)
        if found is not None:
            found = call(f"customformat/{_record_id(found)}")
        identifier = upsert("customformat", {"name": name, "includeCustomFormatWhenRenaming": False,
                                             "specifications": [specification]}, found)
        scores[identifier] = score

    quality = _quality_profile(call("qualityprofile/schema"), scores)
    quality.pop("id", None)
    return upsert("qualityprofile", quality, current)


def _update_configuration(call, path, changes):
    current = call(path)
    identifier = _record_id(current)
    if any(current.get(key) != value for key, value in changes.items()):
        call(f"{path}/{identifier}", method="PUT", data={**current, **changes}, expect_json=False)
        confirmed = call(f"{path}/{identifier}")
        if not isinstance(confirmed, dict) or not _configuration_matches(confirmed, changes):
            raise SonarrDiagnosticError("sonarr_invalid_response")


def update_release_profile(port, api_key, profile, profile_id, deadline):
    """Upgrade an installed quality profile in place, preserving its series assignments."""
    with _configuration_api(port, api_key, deadline) as (call, upsert):
        _verify_identity(call("system/status"), profile)
        _release_profile(call, upsert, profile_id)
        _update_configuration(call, "config/mediamanagement", {"downloadPropersAndRepacks": "doNotPrefer"})


def suspend_legacy_rss(port, api_key, profile, deadline, *, episode_source=None, episode_indexer_id=None, client_id=None):
    """Disable the previous managed indexer before the download client starts."""
    from anibase.desktop import episode_sources

    flags = ("enableRss", "enableAutomaticSearch", "enableInteractiveSearch")
    with _configuration_api(port, api_key, deadline) as (call, _):
        _verify_identity(call("system/status"), profile)
        indexers = _records(call("indexer"))
        current = _managed_record(indexers, "AniBase RSS")
        if any(row is not current and any(row.get(flag) for flag in flags) and not (
            row.get("id") == episode_indexer_id and episode_sources.owned_indexer(row, episode_source, client_id)
            and tuple(row.get(flag) for flag in flags) == (False, False, True)
        ) for row in indexers):
            raise SonarrDiagnosticError("sonarr_setup_conflict")
        if not current or not any(current.get(flag) for flag in flags):
            return
        if current.get("implementation") != "TorrentRssIndexer":
            raise SonarrDiagnosticError("sonarr_setup_conflict")
        endpoint = f"indexer/{_record_id(current)}"
        call(endpoint, method="PUT", data={**current, **dict.fromkeys(flags, False)}, expect_json=False)
        confirmed = call(endpoint)
        if not isinstance(confirmed, dict) or any(confirmed.get(flag) is not False for flag in flags):
            raise SonarrDiagnosticError("sonarr_invalid_response")


def configure_sonarr(port, api_key, profile, folders, rss_url, qbit_port, qbit_username,
                     qbit_password, category, deadline, record_progress, *, next_feed=None, episode_source=None):
    """Reconcile owned entries. An uncertain write is discovered by the next attempt."""
    with _configuration_api(port, api_key, deadline) as (call, upsert):
        version = _verify_identity(call("system/status"), profile)
        library = Path(folders["library_path"])
        roots = _records(call("rootfolder"))
        matching = [root for root in roots if isinstance(root.get("path"), str) and Path(root["path"]).resolve() == library]
        if len(matching) > 1:
            raise SonarrDiagnosticError("sonarr_setup_conflict")
        root = matching[0] if matching else call("rootfolder", method="POST", data={"path": str(library)})
        root_id = _record_id(root)
        if isinstance(root, dict) and root.get("accessible") is False:
            raise SonarrDiagnosticError("sonarr_setup_conflict")
        record_progress("root_folder_id", root_id)

        record_progress("quality_profile_id", _release_profile(call, upsert))

        _update_configuration(call, "config/naming", {
            "renameEpisodes": True, "replaceIllegalCharacters": True,
            "animeEpisodeFormat": "{Series Title} - S{season:00}E{episode:00}",
            "seasonFolderFormat": "Season {season:00}",
        })
        _update_configuration(call, "config/mediamanagement", {
            "copyUsingHardlinks": folders["same_volume"], "importExtraFiles": True,
            "extraFileExtensions": "srt,ass,ssa", "skipFreeSpaceCheckWhenImporting": False,
            "downloadPropersAndRepacks": "doNotPrefer",
        })
        _update_configuration(call, "config/downloadclient", {"enableCompletedDownloadHandling": True})

        client = _provider_payload(call("downloadclient/schema"), "QBittorrent", {
            "host": "127.0.0.1", "port": qbit_port, "useSsl": False, "username": qbit_username,
            "password": qbit_password, "tvCategory": category,
        }, name="AniBase qBittorrent", enable=True, removeCompletedDownloads=False,
            removeFailedDownloads=False, priority=1)
        current = _managed_record(_records(call("downloadclient")), client["name"])
        client_id = upsert("downloadclient", client, current)
        record_progress("download_client_id", client_id)

        indexer_id = _configure_rss(call, upsert, client_id, rss_url, next_feed)
        record_progress("indexer_id", indexer_id)
        if episode_source:
            from anibase.desktop import episode_sources

            record_progress("episode_indexer_id", episode_sources.install(call, upsert, episode_source, client_id))
        return {"version": version, "health": _health_counts(call("health"))}


def _configure_rss(call, upsert, client_id, url, next_feed=None):
    schema = call("indexer/schema")
    indexers = _records(call("indexer"))
    current = _managed_record(indexers, "AniBase RSS")
    if any(item.get("enableRss") and item is not current for item in indexers):
        raise SonarrDiagnosticError("sonarr_setup_conflict")
    while True:
        rss = _provider_payload(schema, "TorrentRssIndexer", {
            "baseUrl": url, "allowZeroSize": False,
        }, name="AniBase RSS", enableRss=True, enableAutomaticSearch=False,
            enableInteractiveSearch=False, downloadClientId=client_id, priority=25)
        try:
            return upsert("indexer", rss, current)
        except SonarrDiagnosticError as error:
            # Only an explicit rejection permits another source. A timeout may
            # mean Sonarr accepted the write and only the response was lost.
            if error.code != "sonarr_rss_rejected" or next_feed is None:
                raise
            url = next_feed()


def _configuration_matches(current, payload):
    """Provider schema contains UI metadata. Compare only persisted settings."""
    if "fields" in payload:
        actual_fields = {field.get("name"): field.get("value") for field in _records(current.get("fields"))}
        for field in payload["fields"]:
            name = field.get("name")
            actual = actual_fields.get(name)
            if name == "password" and actual == _PASSWORD_MASK and field.get("value"):
                continue
            if actual != field.get("value"):
                return False
    if "specifications" in payload:
        actual = _records(current.get("specifications"))
        desired = payload["specifications"]
        if len(actual) != len(desired) or any(
            not _configuration_matches(found, {key: expected[key] for key in (
                "name", "implementation", "negate", "required", "fields")})
            for found, expected in zip(actual, desired)
        ):
            return False
    if "items" in payload:
        def quality_items(items):
            return [(row.get("id", 0), row.get("name") or "", (row.get("quality") or {}).get("id"),
                     row.get("allowed"), quality_items(row.get("items", []))) for row in _records(items)]

        def format_scores(rows):
            return {row["format"]: row["score"] for row in _records(rows)}

        if (quality_items(current.get("items")) != quality_items(payload["items"])
                or format_scores(current.get("formatItems")) != format_scores(payload["formatItems"])):
            return False
    return all(current.get(key) == value for key, value in payload.items()
               if key not in ("fields", "specifications", "items", "formatItems"))
