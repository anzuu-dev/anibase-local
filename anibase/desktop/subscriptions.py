"""Manage per-season subscription links inside the AniBase profile."""

import json
import os
import re
import sqlite3
import threading
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from anibase.constants import VIDEO_EXTENSIONS
from anibase.db import db_connection
from anibase.desktop import companions, rss_bridge
from anibase.desktop.download_configuration import (
    DownloadConfigurationError,
    subscription_operation,
    subscription_read,
)
from anibase.desktop.download_setup import DownloadPathError, inspect_download_paths
from anibase.desktop.subscription_matching import (
    find_candidates,
    lookup_series,
    seasons,
    title_key,
)
from anibase.integrations.sonarr import (
    SonarrDiagnosticError,
    _record_id,
    _records,
    queue_records,
    series_api,
)
from anibase.library_identity import file_stat_key, matches_indexed_file
from anibase.scanner import find_anime_path, get_valid_anime_paths
from anibase.settings import load_settings
from anibase.utils import (
    app_log,
    atomic_write_json_file,
    get_user_data_dir,
    is_shutdown_requested,
)

_FILENAME = "subscriptions.json"
_PHASES = {"adding", "active", "removing", "inactive"}
pending_changes = threading.Event()


class SubscriptionError(Exception):
    pass


class StaleSavedSubscription(SubscriptionError):
    """The saved subscription or its expected phase changed."""


class MonitoringUnconfirmed(SubscriptionError):
    """Sonarr has not confirmed the requested change yet."""


def _valid_monitoring_episode_ids(value):
    return isinstance(value, dict) and all(
        isinstance(ids, list) and all(type(episode_id) is int and episode_id > 0 for episode_id in ids)
        for ids in value.values()
    )


def _read(profile):
    try:
        document = json.loads((profile / _FILENAME).read_text(encoding="utf-8"))
        if isinstance(document, dict) and document.get("schema") == 1:
            links = document.get("links")
            if isinstance(links, list) and all(
                isinstance(row, dict) and row.get("phase") in _PHASES and isinstance(row.get("keys"), list)
                and all(isinstance(key, str) for key in row["keys"])
                and isinstance(row.get("path"), str) and isinstance(row.get("title"), str)
                and type(row.get("tvdb_id")) is int and type(row.get("season")) is int
                and _valid_monitoring_episode_ids(row.get("monitoring_episode_ids", {}))
                for row in links
            ):
                return links
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError):
        pass
    raise SubscriptionError("Could not read the saved subscriptions.")


def _save(profile, links):
    atomic_write_json_file(str(profile / _FILENAME), {"schema": 1, "links": links},
                           "AniBase subscriptions", private=True)
    if any(link["phase"] in ("adding", "removing") for link in links):
        pending_changes.set()
    else:
        pending_changes.clear()


def _link_for(links, source):
    # Keep replaced links for ownership checks and previously imported files.
    links = [row for row in links if not row.get("superseded")]
    # A local season folder wins over a provider alias shared with another folder.
    local_key = next((key for key in source["keys"] if key.startswith("local:")), None)
    local_links = [row for row in links if local_key and local_key in row["keys"]]
    matches = [
        row for row in links if source["local_season_number"] in (None, row["season"])
        and (set(source["keys"]).intersection(row["keys"]) or (
            source["local_name"] and source["local_season_number"] == row["season"]
            and os.path.normcase(Path(row["path"]).name) == os.path.normcase(source["local_name"])
        ))
    ]
    if source["local_name"]:
        matches = [row for row in matches
                   if os.path.normcase(Path(row["path"]).name) == os.path.normcase(source["local_name"])]
    matches = local_links or matches
    active = [row for row in matches if row["phase"] != "inactive"]
    matches = active or matches
    if len(matches) > 1:
        raise SubscriptionError("More than one subscription matches this detail page.")
    if not matches:
        return None
    link = matches[0]
    for prefix in ("anilist:", "mal:"):
        saved = {key for key in link["keys"] if key.startswith(prefix)}
        current = {key for key in source["keys"] if key.startswith(prefix)}
        if saved and current and saved != current:
            raise SubscriptionError("The saved subscription conflicts with this anime's metadata. Check the match.")
    return link


def _show(link, state=None, **extra):
    return {"state": state or link["phase"], "title": link["title"], "tvdb_id": link["tvdb_id"],
            "season": link["season"], **extra}


def link_reference(link):
    return {**{name: link[name] for name in ("keys", "tvdb_id", "season")}, "since": link.get("since")}


def saved_action_reference(link):
    return {**link_reference(link), "phase": link["phase"]}


def _saved_result(link, result):
    return {**result, "phase": link["phase"], "saved_reference": saved_action_reference(link)}


def saved_links():
    links = _read(companions.profile_path(get_user_data_dir()))
    return sorted((link for link in links if link["phase"] != "inactive"),
                  key=lambda link: (link["title"].casefold(), link["season"], link["tvdb_id"]))


def _saved_link(links, reference, *, allowed_phases=None):
    identity = {key: value for key, value in reference.items() if key != "phase"}
    matches = [link for link in links if not link.get("superseded") and link_reference(link) == identity]
    if len(matches) != 1 or (
        allowed_phases is not None
        and (matches[0]["phase"] != reference.get("phase") or matches[0]["phase"] not in allowed_phases)
    ):
        raise StaleSavedSubscription("The saved subscription changed. Refresh the list and try again.")
    return matches[0]


def _existing(call, tvdb):
    rows = _records(call("series", query={"tvdbId": tvdb}))
    if len(rows) > 1 or any(row.get("tvdbId") != tvdb for row in rows):
        raise SubscriptionError("Sonarr returned conflicting identities for this series.")
    return rows[0] if rows else None


def _owned(series, link):
    if (not series or series.get("tvdbId") != link["tvdb_id"] or series.get("seriesType") != "anime"
            or series.get("seasonFolder") is not True or not isinstance(series.get("path"), str)
            or Path(series["path"]).resolve() != Path(link["path"])
            or Path(link["path"]).resolve() != Path(link["path"])
            or (link.get("series_id") is not None and series.get("id") != link["series_id"])):
        raise SubscriptionError("This Sonarr series differs from the series managed by AniBase.")
    return _record_id(series)


def valid_destination(link, library):
    """Sonarr may create missing directories, but must not follow a redirected season."""
    folder = Path(link["path"])
    if not library.is_absolute() or library not in folder.parents:
        return False
    season = folder / f'Season {link["season"]:02d}'
    try:
        return (library.is_dir() and season.resolve() == season
                and (not folder.exists() or folder.is_dir())
                and (not season.exists() or season.is_dir()))
    except (OSError, RuntimeError, ValueError):
        return False


def _recovery_links(links, link, library):
    related = [row for row in links if row["tvdb_id"] == link["tvdb_id"]]
    folder = Path(link["path"])
    if any(row.get("phase") != "inactive" and (
        Path(row["path"]) != folder or not valid_destination(row, library)
    ) for row in related):
        raise SubscriptionError("The subscriptions for this Sonarr series use different or unavailable folders.")
    return [row for row in related if Path(row["path"]) == folder]


def _recovery_tag_id(call, label):
    tags = [row for row in _records(call("tag")) if row.get("label") == label]
    if len(tags) > 1:
        raise SubscriptionError("Sonarr returned conflicting tags for this series recovery.")
    return _record_id(tags[0]) if tags else None


def _bind_recovered_series(call, profile, links, link, series, library, quality):
    identifier = _owned(series, {**link, "series_id": None})
    tag_id = _recovery_tag_id(call, link["series_recovery_tag"])
    if (series.get("qualityProfileId") != quality or tag_id is None
            or not isinstance(series.get("tags"), list) or tag_id not in series["tags"]):
        raise SubscriptionError("This Sonarr series was not created by the AniBase recovery.")
    related = _recovery_links(links, link, library)
    _rebind_series_references(profile, links, link, related, identifier)


def _rebind_series_references(profile, links, link, related, identifier):
    replacements = {id(row): dict(row) for row in related}
    for updated in replacements.values():
        if updated.get("series_id") != identifier:
            updated["series_id"] = identifier
            updated.pop("monitoring_episode_ids", None)
            updated.pop("monitoring_started", None)
    recovered = replacements[id(link)]
    recovered.pop("series_recovery_tag", None)
    recovered["monitoring_started"] = True
    recovered["series_rebuilt"] = True
    # A worker may continue to another series after a save failure. Keep the
    # shared records unchanged until the replacement has been saved.
    _save(profile, [replacements.get(id(row), row) for row in links])
    for row in related:
        row.clear()
        row.update(replacements[id(row)])


def _repair_stale_series_references(profile, links, link, series, library):
    """Repair a legacy mixed-ID group only if a saved reference already owns the series."""
    related = _recovery_links(links, link, library)
    identifier = _record_id(series)
    if not any(row.get("series_id") != identifier for row in related):
        return
    owner = next((row for row in related if row.get("series_id") == identifier), None)
    if owner is not None:
        _owned(series, owner)
        _rebind_series_references(profile, links, link, related, identifier)


def active_in_library(profile, library):
    return [link for link in _read(profile) if link["phase"] == "active" and valid_destination(link, library)]


def _series_path(root, source, target, season):
    if source["local_name"]:
        name = source["local_name"]
        found = find_anime_path(name)
        path = Path(found) if found else None
        if (path is None or path.name != name or not path.is_dir()
                or not valid_destination({"path": path, "season": season}, root)):
            raise SubscriptionError("Check that the local anime folder is inside the library selected in Settings.")
        expected = f"Season {season:02d}"
        if source["local_season"] and source["local_season"] != expected:
            raise SubscriptionError(f"This season folder must use the Sonarr name {expected}.")
        for entry in path.iterdir():
            # Keep loose episodes in place. Sonarr imports future episodes into Season NN.
            if entry.is_symlink() and (entry.is_dir() or entry.suffix.lower() in VIDEO_EXTENSIONS):
                raise SubscriptionError("Check the series and season folders before subscribing.")
            if not entry.is_dir():
                continue
            files = [file for file in entry.iterdir() if file.is_file() and file.suffix.lower() in VIDEO_EXTENSIONS]
            if not files and entry.name != expected:
                continue
            season_match = re.fullmatch(r"Season ([0-9]{2,})", entry.name)
            if entry.name == "Specials" and entry.resolve() == entry:
                continue
            if not season_match or entry.resolve() != entry or (
                entry.name != f"Season {int(season_match[1]):02d}"
            ):
                raise SubscriptionError("Use Sonarr-compatible season folders for this existing anime.")
            if any(file.is_symlink() or not re.search(
                rf"(?i)(?<![A-Za-z0-9])S{season_match[1]}E[0-9]+", file.stem
            ) for file in files):
                raise SubscriptionError("Existing episodes must use SxxEyy numbering before this folder can be linked.")
        return path

    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", target["title"]).strip(" .")[:110].strip(" .")
    if not title:
        raise SubscriptionError("Sonarr did not provide a usable folder name.")
    path = root / f'{title} [{target["tvdbId"]}]'
    names = {title_key(t) for t in [*source["titles"], target["title"],
                                    f'{target["title"]} {target.get("year", "")}']} - {""}
    if path.exists() or path.is_symlink() or any(
        title_key(item.name) in names for item in root.iterdir() if item.is_dir()
    ):
        raise SubscriptionError("A matching library folder already exists. Subscribe from its local detail page.")
    return path


def _season_flags(series):
    if not isinstance(series, dict):
        raise SonarrDiagnosticError("sonarr_invalid_response")
    items = _records(series.get("seasons"))
    if any(type(item.get("seasonNumber")) is not int for item in items):
        raise SonarrDiagnosticError("sonarr_invalid_response")
    return {item["seasonNumber"]: item.get("monitored") is True for item in items}


def _set_series(call, series, monitored, selected):
    identifier = _record_id(series)
    flags = {number: number in selected for number in _season_flags(series)}
    if series.get("monitored") is monitored and _season_flags(series) == flags and series.get("monitorNewItems") == "none":
        return series
    data = {**series, "monitored": monitored, "monitorNewItems": "none",
            "seasons": [{**item, "monitored": flags[item["seasonNumber"]]} for item in series["seasons"]]}
    call(f"series/{identifier}", method="PUT", data=data)
    confirmed = call(f"series/{identifier}")
    if (_season_flags(confirmed) != flags or confirmed.get("monitored") is not monitored
            or confirmed.get("monitorNewItems") != "none"):
        raise MonitoringUnconfirmed("Sonarr did not confirm the series monitoring settings.")
    return confirmed


def _episodes(call, identifier, season):
    rows = _records(call("episode", query={"seriesId": identifier, "seasonNumber": season}))
    seen_ids = set()
    seen_numbers = set()
    for row in rows:
        if (type(row.get("seriesId")) is not int or row["seriesId"] != identifier
                or type(row.get("seasonNumber")) is not int or row["seasonNumber"] != season):
            raise SubscriptionError("Sonarr returned episodes from a different series or season.")
        episode_id = _record_id(row)
        number = row.get("episodeNumber")
        if type(number) is not int or number <= 0 or number in seen_numbers or episode_id in seen_ids:
            raise SubscriptionError("Sonarr returned conflicting episode numbers. Check the subscription to retry.")
        seen_numbers.add(number)
        seen_ids.add(episode_id)
    return rows


def _deleted_episode_ids(call, missing):
    deleted = set()
    # Bound the number of lookups per retry, so a long season can make
    # progress without spending the entire Sonarr session on deleted IDs.
    for episode_id in sorted(missing)[:16]:
        try:
            call(f"episode/{episode_id}")
        except SonarrDiagnosticError as error:
            if error.code == "sonarr_api_error" and error.status_code == 404:
                deleted.add(episode_id)
    return deleted


def _airtime(episode):
    try:
        date = datetime.fromisoformat(episode.get("airDateUtc", "").replace("Z", "+00:00"))
        return date if date.tzinfo is not None else None
    except (AttributeError, ValueError):
        return None


def _future(episode, cutoff):
    if not episode.get("airDateUtc"):
        return not episode.get("airDate")
    date = _airtime(episode)
    return date is not None and date >= cutoff


def _set_episodes(call, cutoff, read_episodes):
    rows = read_episodes()
    for _ in range(3):
        desired = {row["id"]: cutoff is not None and not row.get("hasFile") and _future(row, cutoff)
                   for row in rows}
        for value in (False, True):
            ids = [row["id"] for row in rows if desired[row["id"]] is value and row.get("monitored") is not value]
            for start in range(0, len(ids), 200):
                call("episode/monitor", method="PUT", data={"episodeIds": ids[start:start + 200], "monitored": value})
        rows = read_episodes()
        confirmed = {_record_id(row): row.get("monitored") for row in rows}
        if confirmed == desired:
            return
    raise MonitoringUnconfirmed("Sonarr did not confirm episode monitoring. Check the subscription to retry.")


def _subscription_cutoff(link):
    try:
        cutoff = datetime.fromisoformat(link.get("since", ""))
    except (ValueError, TypeError):
        raise SubscriptionError("Check the saved subscription start date.") from None
    if cutoff.tzinfo is None:
        raise SubscriptionError("Check the saved subscription start date.")
    return cutoff


def _reconcile(call, profile, links, link, series):
    adding = link["phase"] == "adding"
    if not series:
        if adding:
            return _show(link, "adding")
        link["phase"] = "inactive"
        link.pop("monitoring_started", None)
        link.pop("monitoring_episode_ids", None)
        link.pop("series_recovery_tag", None)
        link.pop("series_rebuilt", None)
        _save(profile, links)
        return _show(link)
    identifier = _owned(series, link)
    if link.get("series_id") != identifier:
        link["series_id"] = identifier
        _save(profile, links)
    # Sonarr applies AddOptions after rescanning the series, even after
    # episodes are visible in the API. Wait until that write is complete.
    if series.get("addOptions") is not None:
        return _show(link)
    season = link["season"]
    siblings = [row for row in links if row is not link and row["tvdb_id"] == link["tvdb_id"]
                and row["phase"] == "active"]
    other = {row["season"] for row in siblings}
    prior = {number for number, enabled in _season_flags(series).items() if enabled}
    restore_siblings = not adding and link.get("series_rebuilt")
    # Unsubscribe keeps the other seasons' current flags. Re-enabling a season
    # would also enable its old episodes, even if Sonarr cannot list them.
    selected = set(other)
    if adding:
        selected.add(season)
    elif not restore_siblings:
        selected &= prior
    if (season not in other or prior != selected or bool(series.get("monitored")) != bool(selected)
            or link.get("monitoring_started")):
        if not selected <= set(seasons(series)):
            raise SubscriptionError("This season is no longer listed in Sonarr.")
        cutoffs = {}
        for row in siblings + ([link] if adding else []):
            _owned(series, row)
            if adding or restore_siblings:
                number = row["season"]
                cutoff = _subscription_cutoff(row)
                cutoffs[number] = min(cutoffs.get(number, cutoff), cutoff)
        affected_seasons = set(cutoffs)
        if not adding and season not in other:
            affected_seasons.add(season)

        def read_episodes(number):
            rows = _episodes(call, identifier, number)
            seen = {row["id"] for row in rows}
            saved_ids = link.get("monitoring_episode_ids", {})
            known = set(saved_ids.get(str(number), ()))
            # A season listing may be partial. Remove an ID only when the
            # direct episode endpoint confirms that it no longer exists.
            expected = (known | seen) - _deleted_episode_ids(call, known - seen)
            if expected != known:
                link["monitoring_episode_ids"] = {**saved_ids, str(number): sorted(expected)}
                _save(profile, links)
            if not expected <= seen or (number in cutoffs and not rows):
                raise MonitoringUnconfirmed("Sonarr did not confirm episode monitoring. Check the subscription to retry.")
            return rows

        affected_seasons = sorted(affected_seasons)
        try:
            for number in affected_seasons:
                read_episodes(number)
        except MonitoringUnconfirmed:
            if link.get("monitoring_started") and series.get("monitored"):
                _set_series(call, series, False, prior)
            return _show(link)
        # Changing a season flag in Sonarr also changes all its episode flags.
        # Record the in-flight mutation before pausing so it can finish after a
        # restart or a feed change with the same owned series and destination.
        if not link.get("monitoring_started"):
            link["monitoring_started"] = True
            _save(profile, links)
        series = _set_series(call, series, False, prior)
        series = _set_series(call, series, False, selected)
        for number in affected_seasons:
            _set_episodes(call, cutoffs.get(number), lambda: read_episodes(number))
        _set_series(call, series, bool(selected), selected)
    link["phase"] = "active" if adding else "inactive"
    link.pop("monitoring_started", None)
    link.pop("monitoring_episode_ids", None)
    link.pop("series_recovery_tag", None)
    link.pop("series_rebuilt", None)
    _save(profile, links)
    return _show(link, also_monitored=not adding and bool(other), same_season=not adding and season in other)


def resume_pending():
    """Finish confirmed changes after the detail dialog closes or the app restarts.

    Never add a series from the background. Sonarr must already have returned
    its local ID, and the current library and quality profile must still match.
    """
    try:
        with subscription_operation() as (profile, config, connection):
            links = _read(profile)
            pending = [link for link in links if link["phase"] in ("adding", "removing")]
            eligible = [link for link in pending
                        if ((type(link.get("series_id")) is int and link["series_id"] > 0)
                            or link.get("series_recovery_tag"))
                        and sum(other["tvdb_id"] == link["tvdb_id"] for other in pending) == 1]
            quality = config["resources"].get("quality_profile_id")
            if not eligible or type(quality) is not int or quality <= 0:
                pending_changes.clear()
                return
            options = config["options"]
            paths = inspect_download_paths(load_settings(), options["library_path"], options["working_path"])
            retry = False
            with series_api(*connection) as call:
                for link in eligible:
                    if is_shutdown_requested():
                        return
                    if not valid_destination(link, Path(paths["library_path"])):
                        continue
                    try:
                        series = _existing(call, link["tvdb_id"])
                        if not series:
                            if link.get("series_recovery_tag"):
                                retry = True
                            continue
                        if series.get("qualityProfileId") != quality:
                            continue
                        if link.get("series_recovery_tag"):
                            _bind_recovered_series(call, profile, links, link, series, Path(paths["library_path"]), quality)
                        elif link["phase"] == "adding":
                            _repair_stale_series_references(profile, links, link, series, Path(paths["library_path"]))
                        if series.get("id") != link["series_id"]:
                            continue
                        # Older profiles did not record the start of mutations.
                        # A paused series with another active link can be left
                        # behind by an interrupted write on those profiles.
                        if (link.get("revision") != config["revision"] and link.get("monitoring_started") is not True
                                and (series.get("monitored") is not False or not any(
                                    row is not link and row["tvdb_id"] == link["tvdb_id"]
                                    and row["phase"] == "active" for row in links
                                ))):
                            continue
                        _reconcile(call, profile, links, link, series)
                        if link["phase"] in ("adding", "removing"):
                            retry = True
                    except (MonitoringUnconfirmed, SonarrDiagnosticError):
                        retry = True
                    except (SubscriptionError, OSError, ValueError, RuntimeError):
                        # A changed series or invalid folder needs a manual check.
                        continue
            if not retry:
                pending_changes.clear()
    except DownloadConfigurationError:
        # A foreground action or Pause takes priority.
        return
    except (SubscriptionError, SonarrDiagnosticError, DownloadPathError, OSError, ValueError, RuntimeError, KeyError, TypeError):
        app_log("Could not finish a pending subscription. Check Automatic Downloads.", "WARN")


def _queue_status(row, episode):
    """Expose only the state and measured progress of this episode, never raw queue details."""
    total, left = row.get("size"), row.get("sizeleft")
    status = row.get("status")
    tracked = row.get("trackedDownloadState")
    health = row.get("trackedDownloadStatus")
    # A torrent waiting for peers can briefly report "warning" while Sonarr
    # still tracks a healthy transfer. Keep polling it, including its progress.
    waiting_for_peers = status == "warning" and tracked == "downloading" and health == "ok"
    if (status == "failed" or health == "error" or (status == "warning" and not waiting_for_peers)
            or tracked in ("importBlocked", "importFailed")
            or (tracked == "importPending" and health in ("warning", "error"))):
        reason = ("import_blocked" if tracked in ("importBlocked", "importFailed", "importPending")
                  else "download_failed" if status == "failed" else "download_warning")
        return {"state": "blocked", "episode": episode, "reason": reason}
    # A magnet awaiting metadata reports both sizes as zero.
    known_size = type(total) in (int, float) and 0 < total < 2**63
    if (type(left) in (int, float) and left == 0
            and (tracked == "importPending" or (known_size and status != "paused"))):
        return {"state": "importing", "episode": episode}
    state = status if status in ("paused", "downloading") else "queued"
    result = {"state": state, "episode": episode}
    if waiting_for_peers:
        result["reason"] = "transfer_waiting"
    if known_size and type(left) in (int, float) and 0 < left <= total:
        result["progress_percent"] = min(99, int(100 * (total - left) / total))
    return result


_QUEUE_STATES = ("blocked", "queued", "paused", "downloading", "importing")


def _queue_priority(item):
    return (_QUEUE_STATES.index(item["state"]), item.get("progress_percent", -1),
            item.get("reason") == "import_blocked", item.get("reason", ""))


def _queue_by_episode(call, series_id, episodes, latest):
    pending = {}
    for row in queue_records(call, series_id=series_id):
        episode = episodes.get(row["episodeId"]) if type(row.get("episodeId")) is int else None
        if row.get("seriesId") != series_id or not episode:
            continue
        number = episode["episodeNumber"]
        if latest and number <= latest["episode"] and episode.get("hasFile") is True:
            continue
        item = _queue_status(row, number)
        # A failed attempt must not hide a replacement already making progress.
        if number not in pending or _queue_priority(item) > _queue_priority(pending[number]):
            pending[number] = item
    return pending


def _indexed_import_id(path, info):
    target = os.path.normcase(os.fspath(path))
    roots = {os.path.normcase(os.path.realpath(root)) for root in get_valid_anime_paths()}
    key = file_stat_key(info)
    with db_connection() as conn:
        candidates = conn.execute("""
            SELECT id, root, relative_path, signature, sample FROM library_files
            WHERE file_key = ? AND available = 1 AND retired = 0
        """, (key,)).fetchall()
    for file_id, root, relative, signature, sample in candidates:
        if (os.path.normcase(root) in roots and signature
                and os.path.normcase(os.path.join(root, *relative.split("/"))) == target
                and matches_indexed_file(root, relative, info, key, signature, sample)):
            return file_id
    return None


def _import_status(call, link, series_id, library_path):
    root = Path(library_path)
    folder = Path(link["path"])
    if root not in folder.parents:
        return {"state": "library_mismatch"}
    if not valid_destination(link, root):
        return {"state": "library_unavailable"}

    since = datetime.fromisoformat(link["since"])
    episodes = {row["id"]: row for row in _episodes(call, series_id, link["season"]) if _future(row, since)}
    with_file = sorted((row for row in episodes.values() if row.get("hasFile") is True
                        and type(row.get("episodeFileId")) is int and row["episodeFileId"] > 0),
                       key=lambda row: row["episodeNumber"], reverse=True)[:24]
    available = indexing = None
    if with_file:
        identifiers = sorted({row["episodeFileId"] for row in with_file})
        files = {row.get("id"): row for row in _records(call("episodefile", query={
            "episodeFileIds": identifiers,
        })) if type(row.get("id")) is int}
        for episode in with_file:
            file = files.get(episode["episodeFileId"])
            if not file or file.get("seriesId") != series_id or file.get("seasonNumber") != link["season"]:
                continue
            try:
                added = datetime.fromisoformat(file["dateAdded"].replace("Z", "+00:00"))
                relative = Path(file["relativePath"])
                path = folder / relative
                if (added >= since and len(relative.parts) == 2
                        and relative.parts[0] == f'Season {link["season"]:02d}'
                        and relative.stem.endswith(f' - S{link["season"]:02d}E{episode["episodeNumber"]:02d}')
                        and path.suffix.lower() in VIDEO_EXTENSIONS and path.resolve() == path
                        and path.is_file() and type(file.get("size")) is int and file["size"] > 0):
                    info = path.stat()
                    if info.st_size != file["size"]:
                        continue
                    file_id = _indexed_import_id(path, info)
                    if file_id:
                        available = {"state": "available", "episode": episode["episodeNumber"], "file_id": file_id,
                                     "anime_name": folder.name, "episode_path": relative.as_posix()}
                        break
                    if indexing is None:
                        indexing = {"state": "indexing", "episode": episode["episodeNumber"]}
            except (KeyError, TypeError, AttributeError, ValueError, OSError, RuntimeError):
                continue

    latest = indexing or available
    now = datetime.now(timezone.utc)
    try:
        pending = _queue_by_episode(call, series_id, episodes, latest)
        if pending:
            number = max(pending)
            result = indexing if indexing and indexing["episode"] > number else pending[number]
            blocked = max((n for n, item in pending.items()
                           if item["state"] == "blocked" and n != result["episode"]), default=None)
            if blocked is not None:
                result["queue_warning"] = pending[blocked]
            if available:
                result["latest_available"] = available
            return result
    except SonarrDiagnosticError:
        if not latest:
            raise
    else:
        if not indexing:
            aired = max((row["episodeNumber"] for row in episodes.values()
                         if row.get("monitored") is True and not row.get("hasFile")
                         and (not available or row["episodeNumber"] > available["episode"])
                         and (date := _airtime(row)) and date <= now), default=None)
            if aired is not None:
                result = {"state": "waiting", "aired_episode": aired}
                if available:
                    result["latest_available"] = available
                return result
    if indexing and available:
        indexing["latest_available"] = available
    if latest:
        return latest
    upcoming = None
    for row in episodes.values():
        if row.get("monitored") is not True or row.get("hasFile"):
            continue
        date = _airtime(row)
        if date is None or date <= now:
            continue
        candidate = (date, row["episodeNumber"])
        if upcoming is None or candidate < upcoming:
            upcoming = candidate
    if upcoming is not None:
        date, number = upcoming
        return {"state": "waiting", "next_episode": number, "airs_at": date.isoformat()}
    return {"state": "waiting"}


def status(source, *, include_import=False):
    return _status_for(lambda links: _link_for(links, source), include_import)


def saved_status(reference, *, check_sonarr=True):
    return _status_for(lambda links: _saved_link(links, reference), True, saved=True, check_sonarr=check_sonarr)


def _status_for(select, include_import, *, saved=False, check_sonarr=True):
    profile = companions.profile_path(get_user_data_dir())
    link = select(_read(profile))
    if not link:
        return {"state": "idle"}
    if check_sonarr and (saved or link["phase"] == "active"):
        with subscription_read() as (current, config, connection):
            link = select(_read(current))
            if not link:
                return {"state": "idle"}
            if link["phase"] == "active":
                with series_api(*connection) as call:
                    result = _read_active_status(call, link, current, config, include_import)
            else:
                result = _show(link)
    else:
        result = _show(link)
    return _saved_result(link, result) if saved else result


def _read_active_status(call, link, current, config, include_import):
    series = _existing(call, link["tvdb_id"])
    if not series:
        return _show(link, "needs_attention")
    identifier = _owned(series, link)
    monitored = series.get("monitored") and _season_flags(series).get(link["season"])
    result = _show(link, "active" if monitored else "needs_attention")
    if monitored and include_import:
        library_path = config.get("options", {}).get("library_path")
        if isinstance(library_path, str) and library_path and link.get("since"):
            try:
                result["import_status"] = _import_status(call, link, identifier, library_path)
            except (SubscriptionError, SonarrDiagnosticError, OSError, ValueError, RuntimeError, sqlite3.Error):
                result["import_status"] = {"state": "unavailable"}
            if issue := rss_bridge.last_issue(current, config["options"]):
                result["feed_issue"] = issue
    return result


def managed_season_paths():
    """Include previously subscribed seasons so imported episodes keep their preferences."""
    profile = companions.profile_path(get_user_data_dir())
    try:
        return {Path(link["path"]) / f'Season {link["season"]:02d}' for link in _read(profile) if link.get("series_id")}
    except SubscriptionError:
        return set()


def uses_managed_subtitles(video_path):
    return Path(video_path).parent in managed_season_paths()


def lookup(source, query="", *, include_preview=False):
    with subscription_read() as (profile, config, connection):
        link = _link_for(_read(profile), source)
        if link and not query:
            result = {"saved": _show(link), "revision": config["revision"]}
            if include_preview and link["phase"] in ("active", "inactive"):
                result["preview_reference"] = saved_action_reference(link)
            return result
        with series_api(*connection) as call:
            candidates, resolved = find_candidates(call, source, query)
        return {"candidates": candidates, "resolved": resolved, "revision": config["revision"]}


def subscribe(source, choice):
    return _subscribe(source, choice)


def retry_subscribe_saved(reference):
    return _subscribe(None, None, reference=reference)


def _subscribe(source, choice, *, reference=None, episode_selection=None):
    with subscription_operation() as (profile, config, connection), ExitStack() as stack:
        links = _read(profile)
        if reference is not None:
            link = _saved_link(links, reference, allowed_phases={"adding"})
        else:
            link = _link_for(links, source)
        if episode_selection is not None:
            expected = episode_selection["subscription"]
            marker = episode_selection["marker"]
            if link and link.get("episode_request") == marker and link["phase"] in ("adding", "active"):
                return _show(link)
            if (link is not None or expected is not None) and (
                link is None or saved_action_reference(link) != expected or link["phase"] != "inactive"
            ):
                raise StaleSavedSubscription("The saved subscription changed. Check the season again.")
        if choice is not None and choice["revision"] != config["revision"]:
            raise SubscriptionError("Download settings changed. Look up the series again.")
        if link and link["phase"] == "removing":
            raise SubscriptionError("Finish unsubscribing before starting a new subscription.")
        replaced = None
        if link and choice and (link["tvdb_id"], link["season"]) != (choice["tvdb_id"], choice["season"]):
            if link["phase"] != "inactive":
                raise SubscriptionError("Unsubscribe before choosing a different series or season.")
            replaced, link = link, None
        if link:
            tvdb, season = link["tvdb_id"], link["season"]
        elif choice:
            tvdb, season = choice["tvdb_id"], choice["season"]
        else:
            raise SubscriptionError("Choose a series and season first.")
        if any(row is not link and row["tvdb_id"] == tvdb and row["phase"] in ("adding", "removing") for row in links):
            raise SubscriptionError("Finish the pending subscription change for this series first.")

        call = stack.enter_context(series_api(*connection))
        options = config["options"]
        root = Path(inspect_download_paths(load_settings(), options["library_path"], options["working_path"])["library_path"])
        quality = config["resources"].get("quality_profile_id")
        if type(quality) is not int or quality <= 0:
            raise SubscriptionError("Complete the Sonarr quality profile setup in Settings.")

        series = _existing(call, tvdb)
        owners = [row for row in links if row["tvdb_id"] == tvdb and row.get("series_id") is not None]
        owner = next((row for row in owners if series and row["series_id"] == series.get("id")),
                     owners[0] if owners else None)
        if series and not (link or owner):
            raise SubscriptionError("This series already exists in Sonarr outside AniBase subscriptions.")
        if series and owner and not (link and link.get("series_recovery_tag")):
            _owned(series, owner)
        if series and series.get("qualityProfileId") != quality:
            raise SubscriptionError("The series quality profile differs from the profile selected in Settings.")

        if link is None or not series:
            target = next((row for row in lookup_series(call, f"tvdb:{tvdb}") if row["tvdbId"] == tvdb), None)
        else:
            target = series
        if not target or season not in seasons(target):
            raise SubscriptionError("Sonarr could not verify the selected series and season.")

        local_path = _series_path(root, source, target, season) if source and source["local_name"] else None
        if link is None:
            if source is None:
                raise StaleSavedSubscription("The saved subscription changed. Refresh the list and try again.")
            path = local_path or (Path(owner["path"]) if owner else _series_path(root, source, target, season))
            if owner and path != Path(owner["path"]):
                raise SubscriptionError("This Sonarr series is already linked to a different local folder.")
            link = {"keys": source["keys"], "tvdb_id": tvdb, "season": season, "title": target["title"],
                    "path": str(path), "series_id": owner.get("series_id") if owner else None}
            links.append(link)
        path = Path(link["path"])
        if root not in path.parents:
            raise SubscriptionError("Select this series' original library in Automatic Downloads before subscribing.")
        if not valid_destination(link, root):
            raise SubscriptionError("Check the series and season folders before subscribing.")
        if local_path is not None and local_path != path:
            raise SubscriptionError("This subscription uses a different local folder.")
        if episode_selection is not None:
            from anibase.desktop.subscription_episodes import destination_key

            if destination_key(path) != episode_selection["destination"]:
                raise StaleSavedSubscription("The episode destination changed. Check the season again.")
            link["episode_request"] = episode_selection["marker"]
        if replaced and local_path is not None:
            previous_ids = {row["tvdb_id"] for row in links
                            if row["tvdb_id"] != tvdb and Path(row["path"]) == path}
            for previous_id in sorted(previous_ids):
                previous = _existing(call, previous_id)
                if previous and Path(previous.get("path") or "").resolve() == path:
                    raise SubscriptionError("A different Sonarr series still uses this folder. Choose a different series.")
        recreating = not series and any(
            row.get("series_id") is not None for row in _recovery_links(links, link, root)
        )
        if link.get("phase") != "adding":
            if link.get("phase") == "active" and series and series.get("monitored") and _season_flags(series).get(season):
                _owned(series, link)
                return _show(link)
            if choice and source and (source.get("anilist_id") or source.get("mal_id")):
                link["aliases"] = [title for title in source["titles"] if title != source.get("local_name")]
            if link.get("phase") == "active":
                _subscription_cutoff(link)
            else:
                link["since"] = datetime.now(timezone.utc).isoformat()
            link.update(phase="adding", revision=config["revision"])
            if replaced:
                replaced["superseded"] = True
            _save(profile, links)
        elif link.get("revision") != config["revision"]:
            link["revision"] = config["revision"]
            _save(profile, links)

        if not series:
            if recreating and not link.get("series_recovery_tag"):
                link["series_recovery_tag"] = f"anibase-recovery-{uuid4().hex}"
                _save(profile, links)
            data = {
                "title": target["title"], "tvdbId": tvdb, "qualityProfileId": quality,
                "rootFolderPath": str(root), "path": str(path), "seriesType": "anime",
                "seasonFolder": True, "monitored": False, "monitorNewItems": "none",
                "seasons": [{"seasonNumber": number, "monitored": False} for number in [0, *seasons(target)]],
                "addOptions": {"monitor": "none", "searchForMissingEpisodes": False,
                               "searchForCutoffUnmetEpisodes": False},
            }
            if label := link.get("series_recovery_tag"):
                tag_id = _recovery_tag_id(call, label)
                if tag_id is None:
                    call("tag", method="POST", data={"label": label})
                    tag_id = _recovery_tag_id(call, label)
                if tag_id is None:
                    raise SubscriptionError("Sonarr did not confirm the tag for series recovery.")
                data["tags"] = [tag_id]
            try:
                call("series", method="POST", data=data)
            except SonarrDiagnosticError as error:
                if error.code not in ("sonarr_unreachable", "sonarr_api_error", "sonarr_setup_timeout"):
                    raise
                series = _existing(call, tvdb)
                if not series:
                    raise error
            else:
                series = _existing(call, tvdb)
        if series and link.get("series_recovery_tag"):
            _bind_recovered_series(call, profile, links, link, series, root, quality)
        elif series and owner and owner["series_id"] == series.get("id"):
            _repair_stale_series_references(profile, links, link, series, root)
        result = _reconcile(call, profile, links, link, series)
        return _saved_result(link, result) if reference is not None else result


def unsubscribe(source):
    return _unsubscribe(lambda links: _link_for(links, source))


def unsubscribe_saved(reference):
    return _unsubscribe(
        lambda links: _saved_link(links, reference, allowed_phases={"adding", "active", "removing"}), saved=True,
    )


def _unsubscribe(select, *, saved=False):
    with subscription_operation() as (profile, config, connection), ExitStack() as stack:
        links = _read(profile)
        link = select(links)
        if not link or link["phase"] == "inactive":
            return _show(link) if link else {"state": "idle"}
        if any(row is not link and row["tvdb_id"] == link["tvdb_id"] and row["phase"] in ("adding", "removing")
               for row in links):
            raise SubscriptionError("Finish the pending subscription change for this series first.")
        call = stack.enter_context(series_api(*connection))
        series = _existing(call, link["tvdb_id"])
        if series:
            if link.get("series_recovery_tag"):
                root = Path(config["options"]["library_path"])
                _bind_recovered_series(call, profile, links, link, series, root, config["resources"].get("quality_profile_id"))
            else:
                _owned(series, link)
        link.update(phase="removing", revision=config["revision"])
        _save(profile, links)
        result = _reconcile(call, profile, links, link, series)
        return _saved_result(link, result) if saved else result
