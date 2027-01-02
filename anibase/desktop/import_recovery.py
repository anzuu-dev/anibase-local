"""Recover a verified single-episode preset download rejected for numbering only."""

import json
import re
from datetime import datetime
from pathlib import Path

from anibase.desktop import companions, rss_bridge, rss_matching, subscriptions
from anibase.desktop import download_configuration as config
from anibase.integrations import qbittorrent
from anibase.integrations.sonarr import _records, queue_records, series_api
from anibase.utils import (
    app_log,
    atomic_write_json_file,
    get_user_data_dir,
    is_shutdown_requested,
)

_MATCHES = "rss-matches.json"
_LIMIT = 512
CHECK_INTERVAL = 30


def _read_matches(profile, source):
    try:
        saved = json.loads((profile / _MATCHES).read_text(encoding="utf-8"))
        if (saved.get("schema") == 1 and saved.get("source") == source.key
                and isinstance(saved.get("matches"), dict) and len(saved["matches"]) <= _LIMIT):
            return saved["matches"]
    except (OSError, ValueError, AttributeError, RecursionError):
        pass
    return {}


def remember_matches(profile, source, matches):
    """The single RSS server is the only writer. Keep no magnet URLs or credentials."""
    previous = _read_matches(profile, source)
    if all(previous.get(key) == value for key, value in matches.items()):
        return
    current = {key: value for key, value in previous.items() if key not in matches}
    current.update(matches)
    data = {"schema": 1, "source": source.key, "matches": dict(list(current.items())[-_LIMIT:])}
    try:
        atomic_write_json_file(str(profile / _MATCHES), data, "RSS matches", private=True)
    except OSError:
        app_log("Could not save RSS matches for import recovery.", "WARN")


def _conflict(row, match):
    if (row.get("status") != "completed" or row.get("trackedDownloadState") != "importPending"
            or row.get("trackedDownloadStatus") != "warning" or row.get("episodeHasFile") is not False
            or row.get("protocol") != "torrent" or row.get("indexer") != "AniBase RSS"
            or row.get("downloadClient") != "AniBase qBittorrent" or row.get("sizeleft") != 0
            or row.get("seriesId") != match["series"] or row.get("episodeId") != match["episode"]):
        return False
    notices = row.get("statusMessages") or []
    if len(notices) != 1 or notices[0].get("title") != match["original"]:
        return False
    messages = notices[0].get("messages") or []
    return len(messages) == 1 and bool(re.fullmatch(
        r"Episode [0-9]+x[0-9]+ was not found in the grabbed release: " + re.escape(match["canonical"]),
        messages[0],
    ))


def _verified(call, row, match, matcher, library):
    """Recheck the current subscription, original alias, target episode and grab."""
    history = call("history", query={"downloadId": row["downloadId"], "pageSize": 50})
    events = _records(history["records"])
    if len(events) != 1 or history.get("totalRecords") != 1:
        return False
    grab = events[0]
    data = grab.get("data") or {}
    if (grab.get("eventType") != "grabbed" or grab.get("sourceTitle") != match["canonical"]
            or grab.get("downloadId") != row["downloadId"] or data.get("torrentInfoHash") != row["downloadId"]
            or data.get("indexer") != row["indexer"] or data.get("downloadClientName") != row["downloadClient"]
            or grab.get("seriesId") != match["series"] or grab.get("episodeId") != match["episode"]):
        return False

    sid, season = row["seriesId"], row["seasonNumber"]
    result = matcher.resolve(match["original"])
    if not result:
        return False
    title, episode, _ = result
    series, since = matcher.active[episode["seriesId"], episode["seasonNumber"]]
    return (title == match["canonical"] and episode["id"] == match["episode"]
            and episode["seriesId"] == sid and episode["seasonNumber"] == season
            and episode.get("hasFile") is False
            and subscriptions.valid_destination({"path": series["path"], "season": season}, library)
            and datetime.fromisoformat(grab["date"].replace("Z", "+00:00")) >= since)


def _recover(profile, saved, source, matches, call, connection):
    rows = queue_records(call)
    options = saved["options"]
    library = Path(options["library_path"])
    folder = Path(options["working_path"]) / "complete"
    matcher = None
    eligible = []
    for row in rows:
        digest = (row.get("downloadId") or "").lower()
        match = matches.get(digest)
        if not match or not _conflict(row, match):
            continue
        if sum((item.get("downloadId") or "").lower() == digest for item in rows) != 1:
            continue
        if Path(row["outputPath"]) != folder / match["original"]:
            continue
        if matcher is None:
            eligible = subscriptions.active_in_library(profile, library)
            matcher = rss_matching.ReleaseMatcher(call, eligible, source.resolution)
        if not _verified(call, row, match, matcher, library):
            continue
        # Serialize the actual mutation with pause, reconfiguration and unsubscribe.
        with config.subscription_operation() as (current, latest, endpoint):
            if (current != profile or latest != saved or endpoint != connection
                    or subscriptions.active_in_library(profile, library) != eligible or is_shutdown_requested()
                    or _read_matches(profile, source).get(digest) != match):
                return
            config.validate_saved_storage(profile)
            _, _, _, port, password = companions.setup_connection()
            renamed = qbittorrent.rename_completed_file(
                port, password, folder, digest, row["size"], match["original"], match["canonical"],
            )
        if renamed:
            call("command", method="POST", data={"name": "RefreshMonitoredDownloads"})
            app_log("Corrected the episode filename for a pending Sonarr import.", "INFO")
            return


def check_pending():
    """Inspect only the enabled preset profile. Leave unresolved imports in Sonarr."""
    try:
        profile = companions.profile_path(get_user_data_dir())
        saved = config._read_state(profile)
        source = rss_bridge.preset(saved.get("options", {}))
        if (not source or not saved.get("configured") or not saved.get("matched_rss")
                or not companions._is_enabled(profile)):
            return
        matches = _read_matches(profile, source)
        if not matches:
            return
        path, port, key = companions.sonarr_connection()
        connection = port, key, path
        with series_api(*connection) as call:
            _recover(profile, saved, source, matches, call, connection)
    except config.DownloadConfigurationError:
        # A foreground operation won the race. Check again on the next cycle.
        return
    except Exception:
        app_log("Could not verify a pending Sonarr import. Will check again later.", "WARN")
