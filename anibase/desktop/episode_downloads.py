"""Execute and reconcile explicit downloads without altering episode monitoring."""

import hashlib
import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from anibase.background import start_background_job
from anibase.desktop import companions, episode_sources, episode_storage, subscriptions
from anibase.desktop import episode_download_store as store
from anibase.desktop import subscription_episodes as preview
from anibase.desktop.download_configuration import (
    DownloadConfigurationError,
    _read_state,
    subscription_operation,
)
from anibase.desktop.download_setup import DownloadPathError, inspect_download_paths
from anibase.integrations.sonarr import (
    SonarrDiagnosticError,
    _records,
    queue_records,
    series_api,
)
from anibase.settings import load_settings
from anibase.utils import app_log, get_user_data_dir, is_shutdown_requested

_TRANSFERS = ("unconfirmed", "accepted", "queued", "paused", "downloading", "importing", "indexing", "blocked")
_BEFORE_GRAB = ("requested", "searching", "storage_unavailable")
_FAILURES = {
    "search_unavailable", "search_unsupported", "no_matching_release", "download_failed",
    "search_rejected", "storage_unavailable", "file_unverified",
}


class SelectionChanged(Exception):
    pass


class StorageUnavailable(Exception):
    pass


def profile_path():
    return companions.profile_path(get_user_data_dir())


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _identity(context):
    return {key: context[key] for key in ("keys", "tvdb_id", "season", "revision", "destination", "subscription", "mode")}


def _marker(context):
    return _digest(_identity(context))


def _current_link(profile, context):
    links = subscriptions._read(profile)
    if context["mode"] == "active":
        return subscriptions._saved_link(links, context["subscription"], allowed_phases={"active"})
    current = subscriptions._link_for(links, context["detail"])
    if current and current.get("episode_request") == _marker(context) and current["phase"] in ("adding", "active"):
        return current
    if current is not None or context["subscription"] is not None:
        if (not current or current["phase"] != "inactive"
                or subscriptions.saved_action_reference(current) != context["subscription"]):
            raise SelectionChanged
    return None


def submit(profile, context, episode_ids, key, *, retry=False):
    fingerprint = _digest([_identity(context), context["provider"], sorted(episode_ids), retry])
    if prior := store.retrieve(profile, key=key):
        if prior[1] != fingerprint:
            raise store.BatchConflict
        schedule()
        return prior

    state = _read_state(profile)
    if not state.get("configured") or state.get("revision") != context["revision"] or not companions.notice_accepted(profile):
        raise SelectionChanged
    if not (profile / "enabled.json").is_file() or not context["provider"]:
        raise SelectionChanged
    root = Path(state["options"]["library_path"])
    if not (marker := episode_storage.volume_key(root)) or (context.get("volume") and context["volume"] != marker):
        raise StorageUnavailable
    _current_link(profile, context)
    allowed = {preview._episode_id(context["tvdb_id"], context["season"], number): number
               for number in context["selectable"]}
    if not set(episode_ids).issubset(allowed):
        raise SelectionChanged
    previous = store.retrieve(profile, context=context)
    jobs = [job for job in (previous[2] if previous else []) if job["episode_id"] in episode_ids]
    if retry:
        current = jobs[0] if jobs else None
        if not current or not retryable(current):
            raise SelectionChanged
        context = {**context, "retry_job": current["id"]}
    replacements = {}
    for job in jobs:
        if job["state"] not in ("ready", "owned"):
            continue
        validated = completion(job, root)
        if validated["state"] == "storage_unavailable":
            raise StorageUnavailable
        if validated["state"] == "missing" or (job["state"] == "owned" and not job["details"]):
            replacements[job["number"]] = job["id"]
    result = store.reserve(
        profile, key, fingerprint, context, {allowed[value]: value for value in episode_ids}, retry, replacements,
    )
    schedule()
    return result


def retryable(job):
    return job["state"] == "failed" and job["details"].get("reason") in _FAILURES


def completion(job, root):
    """Revalidate terminal file evidence on every status/preview read."""
    if job["state"] not in ("ready", "owned"):
        return job
    details = job["details"]
    folder, relative = details.get("folder"), details.get("episode_path")
    expected = details.get("volume") or job["context"].get("volume")
    marker = episode_storage.volume_key(root) if root is not None else None
    if root is None or not marker or (expected and expected != marker):
        state = "storage_unavailable"
    elif not folder or not relative:
        state = "unverified"
    else:
        state, _ = episode_storage.episode_file(root, Path(folder), Path(relative), expected)
        if state == "present":
            return job
        state = "missing" if state == "absent" else "storage_unavailable"
    reason = {"missing": "file_missing", "unverified": "file_unverified",
              "storage_unavailable": "storage_unavailable"}[state]
    return {**job, "state": state, "details": {"reason": reason}}


def saved_library(profile):
    root = _read_state(profile).get("options", {}).get("library_path")
    return Path(root) if root else None


def schedule():
    if (profile_path() / store.FILENAME).is_file():
        start_background_job("episode-downloads", "worker", 1, run_pending)


def _queue(call, series_id, episode_id, digest=None):
    target = []
    unknown = False
    for row in queue_records(call, series_id=series_id):
        if row.get("seriesId") != series_id or type(row.get("episodeId")) is not int:
            unknown = True
            continue
        if row["episodeId"] == episode_id and (digest is None or str(row.get("downloadId")).lower() == digest):
            target.append(row)
    return target, not unknown


def _history(call, series_id, episode_id, digest=None):
    query = {"page": 1, "pageSize": 100, "sortKey": "date", "sortDirection": "descending",
             "seriesIds": series_id, "episodeId": episode_id}
    if digest:
        query["downloadId"] = digest.upper()
    response = call("history", query=query)
    if not isinstance(response, dict):
        raise SonarrDiagnosticError("sonarr_invalid_response")
    rows = _records(response.get("records"))
    if type(response.get("totalRecords")) is not int or response["totalRecords"] != len(rows) or len(rows) > 100:
        raise SonarrDiagnosticError("sonarr_invalid_response")
    if any(row.get("seriesId") != series_id or row.get("episodeId") != episode_id for row in rows):
        raise SonarrDiagnosticError("sonarr_invalid_response")
    return [row for row in rows if not digest or str(row.get("downloadId")).lower() == digest]


def _recent_history(history, started):
    if not started:
        return history
    # Companion and AniBase read the same clock. Allow timestamp rounding on Sonarr.
    cutoff = datetime.fromisoformat(started) - timedelta(seconds=1)
    current = []
    for row in history:
        try:
            timestamp = datetime.fromisoformat(row["date"].replace("Z", "+00:00"))
            if timestamp >= cutoff:
                current.append(row)
        except (AttributeError, KeyError, TypeError, ValueError):
            raise SonarrDiagnosticError("sonarr_invalid_response") from None
    return current


def _fail(profile, job, reason):
    store.update(profile, job, "failed", **{**job["details"], "reason": reason})


def _live_series(call, root, link):
    folder = Path(link["path"])
    if not subscriptions.valid_destination(link, root):
        raise DownloadPathError("folder_unavailable", "Check the download library folder.")
    series = subscriptions._existing(call, link["tvdb_id"])
    if series is None:
        raise SelectionChanged
    series_id = subscriptions._owned(series, link)
    return folder, series, series_id


def _imported(call, episode, series_id, season, folder, root, marker):
    if episode.get("hasFile") is not True:
        return None
    identifier = episode.get("episodeFileId")
    if type(identifier) is not int or identifier <= 0:
        return None
    number = episode["episodeNumber"]
    rows = _records(call("episodefile", query={"episodeFileIds": [identifier]}))
    if len(rows) != 1:
        return None
    file = rows[0]
    if file.get("id") != identifier or file.get("seriesId") != series_id or file.get("seasonNumber") != season:
        return None
    relative = Path(file["relativePath"]) if isinstance(file.get("relativePath"), str) else Path()
    if (len(relative.parts) != 2 or relative.parts[0] != f"Season {season:02d}"
            or not relative.stem.endswith(f" - S{season:02d}E{number:02d}")
            or relative.suffix.lower() not in subscriptions.VIDEO_EXTENSIONS):
        return None
    path = folder / relative
    status, info = episode_storage.episode_file(root, folder, relative, marker)
    if status != "present" or info is None:
        return None
    if type(file.get("size")) is not int or not 0 < info.st_size == file["size"]:
        return None
    file_id = subscriptions._indexed_import_id(path, info)
    return {"file_id": file_id, "anime_name": folder.name, "episode_path": relative.as_posix()} if file_id else {}


def _candidate(row, provider, results, series_id, season, episode_id, number):
    mapping = row.get("mappedEpisodeInfo")
    guid, digest = row.get("guid"), row.get("infoHash")
    if not isinstance(guid, str) or not isinstance(digest, str) or not episode_sources.HASH.fullmatch(digest):
        return None
    digest = digest.lower()
    if ((guid, digest) not in results or row.get("indexerId") != provider["indexer_id"]
            or row.get("mappedSeriesId") != series_id or row.get("mappedSeasonNumber") != season
            or row.get("mappedEpisodeNumbers") != [number] or not isinstance(mapping, list) or len(mapping) != 1
            or not isinstance(mapping[0], dict) or mapping[0].get("id") != episode_id
            or mapping[0].get("seasonNumber") != season or mapping[0].get("episodeNumber") != number
            or row.get("fullSeason") is not False or row.get("approved") is not True
            or row.get("downloadAllowed") is not True or row.get("protocol") != "torrent"
            or not episode_sources.local_release(provider, row.get("downloadUrl"))):
        return None
    return {"guid": guid, "indexerId": provider["indexer_id"]}, digest


def _reconcile(profile, call, job, root):
    details = job["details"]
    series_id, episode_id = details["series_id"], details["sonarr_episode_id"]
    digest = details.get("download_id")
    queue, _ = _queue(call, series_id, episode_id, digest)
    history = _recent_history(_history(call, series_id, episode_id, digest), details.get("grab_at")) if digest and not queue else []
    series = subscriptions._existing(call, job["tvdb"])
    link = {"tvdb_id": job["tvdb"], "series_id": series_id, "path": details["folder"]}
    if series and subscriptions._owned(series, link) == series_id:
        episode = call(f"episode/{episode_id}")
        if (isinstance(episode, dict) and episode.get("id") == episode_id and episode.get("seriesId") == series_id
                and episode.get("seasonNumber") == job["season"] and episode.get("episodeNumber") == job["number"]):
            imported = _imported(call, episode, series_id, job["season"], Path(details["folder"]), root, details.get("volume"))
            if imported is not None:
                store.update(profile, job, "ready" if imported else "indexing", **{**details, **imported})
                return
    if queue:
        result = max((subscriptions._queue_status(row, job["number"]) for row in queue), key=subscriptions._queue_priority)
        evidence = {k: v for k, v in details.items() if k not in ("reason", "progress_percent")}
        evidence.update({k: v for k, v in result.items() if k not in ("state", "episode")})
        store.update(profile, job, result["state"], **evidence)
    elif history and history[0].get("eventType") == "downloadFailed":
        store.update(profile, job, "failed", **{**details, "reason": "download_failed"})
    elif history and history[0].get("eventType") == "downloadFolderImported":
        store.update(profile, job, "indexing", **details)
    elif any(row.get("eventType") == "grabbed" for row in history):
        store.update(profile, job, "accepted", **details)
    else:
        store.update(profile, job, job["state"], **details)


def _fresh_episode(call, root, folder, series, series_id, job):
    season, number = job["season"], job["number"]
    rows = preview._sonarr_catalogue(call, series, series_id, season)
    files = {}
    result = preview._read_preview(call, series=series, series_id=series_id, tvdb=job["tvdb"],
                                   season=season, root=root, folder=folder, episode_rows=rows, local_files=files)
    item = next((row for row in result["episodes"] if row["number"] == number), None)
    if not item or item["state"] in ("unverified", "unaired"):
        raise SelectionChanged
    return item, rows[1][number], files.get(number)


def _adopt(profile, job, local, evidence, queue, history, relative):
    if local["state"] == "owned":
        store.update(profile, job, "owned", **evidence, episode_path=relative.as_posix() if relative else None)
        return True
    if queue:
        known_hashes = {str(row.get("downloadId")).lower() for row in queue}
        known_hashes = {digest for digest in known_hashes if episode_sources.HASH.fullmatch(digest)}
        result = max((subscriptions._queue_status(row, job["number"]) for row in queue), key=subscriptions._queue_priority)
        if len(known_hashes) == 1:
            evidence["download_id"] = next(iter(known_hashes))
        store.update(profile, job, result["state"], **evidence)
        return True
    if history and history[0].get("eventType") == "grabbed":
        digest = str(history[0].get("downloadId")).lower()
        previous = job["details"].get("previous_completion")
        if previous and digest == previous.get("download_id"):
            cutoff = datetime.fromtimestamp(previous["at"], timezone.utc).isoformat()
            if not _recent_history(history[:1], cutoff):
                return False
        if episode_sources.HASH.fullmatch(digest):
            evidence["download_id"] = digest
        store.update(profile, job, "accepted", **evidence)
        return True
    return False


def _process(profile, config, call, job, link):
    context = job["context"]
    options = config["options"]
    try:
        root = Path(inspect_download_paths(load_settings(), options["library_path"], options["working_path"])["library_path"])
    except DownloadPathError as error:
        if error.code == "folder_unavailable":
            raise StorageUnavailable from error
        raise
    folder, series, series_id = _live_series(call, root, link)
    if preview.destination_key(folder) != context["destination"] or config["revision"] != context["revision"]:
        raise SelectionChanged
    if link["phase"] != "active" or series.get("monitored") is not True or not subscriptions._season_flags(series).get(job["season"]):
        raise SelectionChanged
    provider = episode_sources.active(call, profile, config)
    if not provider:
        _fail(profile, job, "search_unsupported")
        return
    if episode_sources.identity(provider) != context["provider"]:
        raise SelectionChanged
    marker = episode_storage.volume_key(root)
    if not marker or (context.get("volume") and context["volume"] != marker):
        raise StorageUnavailable
    local, episode, relative = _fresh_episode(call, root, folder, series, series_id, job)
    episode_id = episode["id"]
    evidence = {"series_id": series_id, "sonarr_episode_id": episode_id, "folder": str(folder), "volume": marker}
    queue, reliable = _queue(call, series_id, episode_id)
    history = _history(call, series_id, episode_id) if reliable and not queue and local["state"] != "owned" else []
    if _adopt(profile, job, local, evidence, queue, history, relative):
        return
    if not reliable or local["state"] != "missing":
        raise SelectionChanged
    if episode["hasFile"]:
        rescan_at = job["details"].get("rescan_at")
        if rescan_at is None:
            call("command", method="POST", data={"name": "RescanSeries", "seriesId": series_id})
            store.update(profile, job, "searching", **{**job["details"], "rescan_at": time.time()})
        elif time.time() - rescan_at > 90:
            _fail(profile, job, "file_unverified")
        return
    search_details = {key: value for key, value in job["details"].items() if key != "reason"}
    if not store.update(profile, job, "searching", **search_details):
        return
    results = episode_sources.search(provider, series["title"], job["season"], job["number"])
    if not results:
        _fail(profile, job, "no_matching_release")
        return
    releases = _records(call("release", query={"episodeId": episode_id}))
    candidates = [result for row in releases if (result := _candidate(
        row, provider, results, series_id, job["season"], episode_id, job["number"],
    ))]
    previous = job["details"].get("previous_completion", {}).get("download_id")
    candidate = next((release for release in candidates if release[1] != previous), candidates[0] if candidates else None)
    if not candidate:
        _fail(profile, job, "search_rejected" if releases else "search_unavailable")
        return

    # Re-read storage and Sonarr state after search, just before the irreversible request.
    folder, series, series_id = _live_series(call, root, link)
    if (episode_sources.active(call, profile, config) != provider or series.get("monitored") is not True
            or not subscriptions._season_flags(series).get(job["season"])):
        raise SelectionChanged
    queue, reliable = _queue(call, series_id, episode_id)
    history = _history(call, series_id, episode_id) if reliable and not queue else []
    if episode_storage.volume_key(root) != marker:
        raise StorageUnavailable
    local, episode, relative = _fresh_episode(call, root, folder, series, series_id, job)
    if episode["id"] != episode_id:
        raise SelectionChanged
    if _adopt(profile, job, local, evidence, queue, history, relative):
        return
    if not reliable or local["state"] != "missing" or episode["hasFile"] or is_shutdown_requested():
        raise SelectionChanged
    body, digest = candidate
    evidence.update(download_id=digest, grab_at=datetime.now(timezone.utc).isoformat())
    if store.update(profile, job, "unconfirmed", **evidence):
        # This is the only submission. Restart and timeout always reconcile this state.
        call("release", method="POST", data=body)
        store.update(profile, job, "accepted", **evidence)
        _reconcile(profile, call, job, root)


def _prepare_series(profile, job):
    context = job["context"]
    if context["mode"] != "subscribe":
        return
    root = _read_state(profile).get("options", {}).get("library_path")
    marker = episode_storage.volume_key(root) if root else None
    if not marker or (context.get("volume") and marker != context["volume"]):
        raise StorageUnavailable
    if link := _current_link(profile, context):
        if link["phase"] == "adding":
            subscriptions.resume_pending()
        return
    source = context["detail"]
    choice = {key: context[key] for key in ("tvdb_id", "season", "revision")}
    subscriptions._subscribe(source, choice, episode_selection={**context, "marker": _marker(context)})


def _work_one(profile, job):
    transfer = job["state"] in _TRANSFERS
    try:
        if not transfer:
            try:
                _prepare_series(profile, job)
            except SonarrDiagnosticError:
                store.update(profile, job, "requested")
                return
        with subscription_operation() as (current_profile, config, connection):
            if current_profile != profile:
                raise SelectionChanged
            if transfer:
                root = Path(config["options"]["library_path"])
                with series_api(*connection) as call:
                    _reconcile(profile, call, job, root)
                return
            link = _current_link(profile, job["context"])
            if not link or link["phase"] != "active":
                store.update(profile, job, "requested")
                return
            with series_api(*connection) as call:
                _process(profile, config, call, job, link)
    except (SelectionChanged, subscriptions.StaleSavedSubscription):
        store.update(profile, job, "cancelled", reason="selection_changed")
    except (SonarrDiagnosticError, episode_sources.SourceUnavailable):
        if job["state"] in _BEFORE_GRAB:
            _fail(profile, job, "search_unavailable")
        else:
            store.update(profile, job, job["state"], **job["details"])
    except StorageUnavailable:
        details = job["details"]
        if job["state"] in _BEFORE_GRAB:
            store.update(profile, job, "storage_unavailable", **{**details, "reason": "storage_unavailable"})
        else:
            store.update(profile, job, job["state"], **details)
    except (DownloadPathError, subscriptions.SubscriptionError, OSError):
        if job["state"] in _BEFORE_GRAB:
            _fail(profile, job, "storage_unavailable")
        else:
            store.update(profile, job, job["state"], **job["details"])
    except DownloadConfigurationError:
        # Pause or another mutation takes precedence. Keep the persisted state.
        store.update(profile, job, job["state"], **job["details"])


def run_pending():
    profile = profile_path()
    try:
        jobs = store.pending(profile)
        if not jobs:
            if (profile / store.FILENAME).is_file():
                store.prune(profile)
            return
        for job in jobs:
            if is_shutdown_requested():
                return
            _work_one(profile, job)
        store.prune(profile)
    except (sqlite3.Error, OSError, ValueError, KeyError, RuntimeError):
        app_log("Episode download status could not be updated. Check Automatic Downloads.", "WARN")
