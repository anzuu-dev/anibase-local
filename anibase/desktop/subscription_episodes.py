"""Read-only catalogue and ownership checks for the Missing Episodes dialog."""

import hashlib
import os
import re
import sqlite3
import stat
import time
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from anibase import constants, library_folders
from anibase.desktop import episode_sources, episode_storage, subscriptions
from anibase.desktop.download_configuration import subscription_read
from anibase.desktop.download_setup import DownloadPathError, inspect_download_paths
from anibase.desktop.subscription_matching import lookup_series, seasons, split_cour
from anibase.integrations.anilist import finished_tv_episode_count
from anibase.integrations.anime_ids import single_anilist_season
from anibase.integrations.sonarr import (
    SonarrDiagnosticError,
    _record_id,
    _records,
    queue_records,
    series_api,
)
from anibase.integrations.tvmaze import episode_catalog
from anibase.library_identity import matches_indexed_file
from anibase.media import parse_episode_identity
from anibase.settings import load_settings

_SEASON = re.compile(r"(?:season[ ._-]*|s)([0-9]+)", re.I)
# Some releases use `S3 - 09` instead of `S03E09` before the metadata tags.
_SEASON_RELEASE_EPISODE = re.compile(
    r"(?<![A-Za-z0-9])s([0-9]{1,3})[ ._]*-[ ._]*([0-9]{1,5})"
    r"(?:v[0-9]{1,2})?(?=[ ._]*(?:[\[(]|$))",
    re.I,
)
_MAX_ENTRIES = 4000
_REPARSE_POINT = stat.FILE_ATTRIBUTE_REPARSE_POINT
_RSS_PAGE_SIZE = 8


def _catalogue(rows, season, *, from_sonarr, total):
    by_number = {}
    for row in rows:
        if not isinstance(row, dict):
            return {}, False
        number = row.get("episodeNumber" if from_sonarr else "number")
        row_season = row.get("seasonNumber" if from_sonarr else "season")
        if type(row_season) is not int:
            return {}, False
        if row_season != season:
            continue
        if type(number) is not int or number <= 0 or number in by_number:
            return {}, False
        by_number[number] = row
    count = len(by_number)
    continuous = bool(count) and sorted(by_number) == list(range(1, count + 1))
    complete = continuous and type(total) is int and total == count
    return by_number, complete


def _manual_matches(root, folder):
    prefix = folder.relative_to(root).as_posix() + "/"
    uri = Path(constants.DB_PATH).absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as conn:
        return {Path(root, relative): (episode_key, key, signature, sample, same_series)
                for relative, episode_key, key, signature, sample, same_series in conn.execute("""
                    SELECT f.relative_path, m.episode_key, f.file_key, f.signature, f.sample,
                           original.series_id = m.series_id
                    FROM library_files f JOIN library_file_matches m ON m.file_id = f.id
                    LEFT JOIN library_sources original ON original.id = m.detected_source
                    WHERE f.root = ? AND f.relative_path >= ? AND f.relative_path < ?
                      AND f.retired = 0 AND f.available = 1
                """, (str(root), prefix, prefix[:-1] + "0"))}


def _matches_local_episode(path, info, folder_season, by_number, absolute, season, manual, root, single_season):
    number = None
    resolved_season = None
    if manual:
        key, file_key, signature, sample, same_series = manual
        if not same_series or not signature or not matches_indexed_file(
            str(root), path.relative_to(root).as_posix(), info, file_key, signature, sample,
        ):
            return None, False
        group, _, episode = key.partition(":")
        if group.isascii() and group.isdecimal():
            resolved_season = int(group)
        if episode.isascii() and episode.isdecimal():
            number = int(episode)
    else:
        parsed = parse_episode_identity(path.name)
        if parsed["kind"] in {"special", "ova", "oad", "ona", "ncop", "nced"}:
            return None, True
        if parsed["kind"] == "episode":
            number = parsed["number"]
            resolved_season = parsed.get("season")
            if resolved_season is None:
                tags = list(_SEASON_RELEASE_EPISODE.finditer(path.stem))
                if len(tags) == 1 and int(tags[0][2]) == number:
                    resolved_season = int(tags[0][1])
                else:
                    resolved_season = folder_season
    if resolved_season is not None and folder_season is not None and resolved_season != folder_season:
        return None, False
    if resolved_season is None:
        fallback = (season, number) if single_season else (None, None)
        resolved_season, number = absolute.get(number, fallback)
    if resolved_season not in (None, season):
        return None, True
    if resolved_season == season and type(number) is int and number in by_number and info.st_size > 0:
        return number, True
    return None, False


def _local_episodes(root, folder, season, by_number, all_rows, single_season):
    try:
        folder.lstat()
    except FileNotFoundError:
        return {}, True
    manual = _manual_matches(root, folder)
    absolute_matches = defaultdict(set)
    for row in all_rows:
        absolute_number = row.get("absoluteEpisodeNumber")
        if type(absolute_number) is int and absolute_number > 0:
            absolute_matches[absolute_number].add((row.get("seasonNumber"), row.get("episodeNumber")))
    absolute = {number: next(iter(matches)) if len(matches) == 1 else (None, None)
                for number, matches in absolute_matches.items()}
    owned, complete = {}, True
    pending: list[tuple[Path, int | None]] = [(folder, None)]
    examined = 0
    while pending:
        directory, folder_season = pending.pop()
        if not library_folders.usable_directory(directory, strict=True):
            complete = False
            continue
        with os.scandir(directory) as entries:
            for item in entries:
                examined += 1
                if examined > _MAX_ENTRIES:
                    return owned, False
                if library_folders.ignored(item.name):
                    continue
                path = Path(item.path)
                info = item.stat(follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & _REPARSE_POINT:
                    complete = False
                elif stat.S_ISDIR(info.st_mode):
                    match = _SEASON.fullmatch(item.name)
                    child_season = int(match[1]) if match else folder_season
                    if item.name.casefold() != "specials" and child_season in (None, season):
                        pending.append((path, child_season))
                elif stat.S_ISREG(info.st_mode) and path.suffix.lower() in constants.VIDEO_EXTENSIONS:
                    number, verified = _matches_local_episode(
                        path, info, folder_season, by_number, absolute, season, manual.get(path), root, single_season,
                    )
                    if number is not None:
                        owned.setdefault(number, path.relative_to(folder))
                    complete &= verified
    return owned, complete


def _episode_id(tvdb, season, number):
    return hashlib.sha256(f"{tvdb}:{season}:{number}".encode()).hexdigest()[:32]


def destination_key(folder):
    return hashlib.sha256(os.fsencode(folder)).hexdigest()


def _air_time(episode):
    try:
        aired = datetime.fromisoformat((episode.get("airDateUtc") or episode.get("airstamp")).replace("Z", "+00:00"))
        return aired if aired.tzinfo else None
    except (AttributeError, ValueError):
        return None


def _rows(tvdb, season, by_number, owned, queue, *, complete, stale_files):
    now = datetime.now(timezone.utc)
    result = []
    for number, episode in sorted(by_number.items()):
        aired = _air_time(episode)
        row = {"episode_id": _episode_id(tvdb, season, number), "number": number, "selectable": False}
        if number in owned:
            row["state"] = "owned"
        elif number in queue:
            row.update({key: value for key, value in queue[number].items() if key != "episode"})
        elif (episode.get("hasFile") is True and number not in stale_files) or not complete or aired is None:
            row.update(state="unverified", reason="file_unverified" if episode.get("hasFile") is True else "catalog_unverified")
        elif aired > now:
            row["state"] = "unaired"
        else:
            row.update(state="missing", reason="outside_source_scope")
        result.append(row)
    return result


def _sonarr_catalogue(call, series, series_id, season):
    all_rows = _records(call("episode", query={"seriesId": series_id}))
    seen = set()
    for row in all_rows:
        number = row.get("episodeNumber")
        row_season = row.get("seasonNumber")
        episode_id = _record_id(row)
        if (type(row.get("seriesId")) is not int or row["seriesId"] != series_id
                or type(row_season) is not int or type(number) is not int or episode_id in seen
                or type(row.get("hasFile")) is not bool):
            raise SonarrDiagnosticError("sonarr_invalid_response")
        seen.add(episode_id)
    totals = [row["statistics"].get("totalEpisodeCount") for row in _records(series.get("seasons"))
              if row.get("seasonNumber") == season and isinstance(row.get("statistics"), dict)]
    by_number, complete = _catalogue(all_rows, season, from_sonarr=True, total=totals[0] if len(totals) == 1 else None)
    return all_rows, by_number, complete


def _sonarr_queue(call, series_id, season, all_rows):
    by_id = {row["id"]: row for row in all_rows}
    pending, complete = {}, True
    for row in queue_records(call, series_id=series_id):
        episode_id = row.get("episodeId")
        if row.get("seriesId") != series_id or type(episode_id) is not int or episode_id not in by_id:
            complete = False
            continue
        episode = by_id[episode_id]
        if episode["seasonNumber"] != season:
            continue
        number = episode["episodeNumber"]
        item = subscriptions._queue_status(row, number)
        if number not in pending or subscriptions._queue_priority(item) > subscriptions._queue_priority(pending[number]):
            pending[number] = item
    return pending, complete


def _sonarr_owned(call, series_id, season, root, folder, by_number, owned):
    files = defaultdict(set)
    for number, row in by_number.items():
        identifier = row.get("episodeFileId")
        if number not in owned and row["hasFile"] and type(identifier) is int and identifier > 0:
            files[identifier].add(number)
    if not files:
        return set()
    # Query only the expected files. Keep the request bounded for large series.
    if len(files) > 100:
        return set()
    rows = _records(call("episodefile", query={"episodeFileIds": sorted(files)}))
    by_id = {_record_id(row): row for row in rows}
    if len(by_id) != len(rows) or not set(by_id).issubset(files):
        raise SonarrDiagnosticError("sonarr_invalid_response")
    absent = set()
    for identifier, row in by_id.items():
        if row.get("seriesId") != series_id or row.get("seasonNumber") != season:
            continue
        relative, size = row.get("relativePath"), row.get("size")
        if not isinstance(relative, str) or type(size) is not int or size <= 0:
            continue
        relative = Path(relative)
        if (len(relative.parts) != 2 or relative.parts[0] != f"Season {season:02d}"
                or relative.suffix.lower() not in constants.VIDEO_EXTENSIONS):
            continue
        state, info = episode_storage.episode_file(root, folder, relative)
        if state == "present" and info and info.st_size == size:
            for number in files[identifier]:
                owned[number] = relative
        elif state == "absent" and len(files[identifier]) == 1:
            number = next(iter(files[identifier]))
            if relative.stem.endswith(f" - S{season:02d}E{number:02d}"):
                absent.add(number)
    return absent


def _read_preview(call, *, series, series_id, tvdb, season, root, folder, source=None,
                  episode_rows=None, local_files=None):
    attribution = None
    if series_id:
        all_rows, by_number, complete = episode_rows or _sonarr_catalogue(call, series, series_id, season)
    else:
        public = episode_catalog(tvdb)
        all_rows, orders, attribution = public if public else ([], {}, None)
        total = orders.get(season)
        by_number, complete = _catalogue(all_rows, season, from_sonarr=False, total=total)
        if total is None and by_number and source and not any(split_cour(title) for title in source["titles"]):
            anilist_id = single_anilist_season(tvdb, season, anilist_id=source["anilist_id"],
                                               mal_id=source["mal_id"])
            if anilist_id is not None:
                total = finished_tv_episode_count(anilist_id, mal_id=source["mal_id"])
                by_number, complete = _catalogue(all_rows, season, from_sonarr=False, total=total)
    queue = {}
    if series_id:
        try:
            queue, queue_complete = _sonarr_queue(call, series_id, season, all_rows)
            complete &= queue_complete
        except SonarrDiagnosticError:
            complete = False
    owned = {}
    stale_files = set()
    if by_number:
        try:
            owned, local_complete = _local_episodes(
                root, folder, season, by_number, all_rows if series_id else (), seasons(series) == [1],
            )
            complete &= local_complete
        except (OSError, RuntimeError, ValueError, sqlite3.Error):
            complete = False
    if series_id:
        try:
            stale_files = _sonarr_owned(call, series_id, season, root, folder, by_number, owned)
        except SonarrDiagnosticError:
            complete = False
        complete &= all(not row["hasFile"] or number in owned or number in stale_files
                        for number, row in by_number.items())
    if local_files is not None:
        local_files.update(owned)
    complete &= all(_air_time(row) is not None for row in by_number.values())
    return {
        "catalog_complete": complete,
        "catalog_source": attribution,
        "source_scope": "none",
        "episodes": _rows(tvdb, season, by_number, owned, queue, complete=complete, stale_files=stale_files),
    }


def _rss_coverage(provider, title, season, missing, scope, cursor):
    """Continue a bounded check without classifying unchecked rows as absent."""
    numbers = [row["number"] for row in missing]
    key = hashlib.sha256(repr((scope, episode_sources.identity(provider), numbers)).encode()).hexdigest()
    now = time.time()
    valid_cursor = cursor if cursor and cursor["key"] == key and 0 <= now - cursor["started"] <= 120 else None
    checked = dict(valid_cursor["checked"]) if valid_cursor else {}
    failed = None
    remainder = [number for number in numbers if number not in checked]
    deadline = time.monotonic() + 5
    for number in remainder[:_RSS_PAGE_SIZE]:
        if time.monotonic() >= deadline:
            break
        try:
            checked[number] = bool(episode_sources.search(provider, title, season, number))
        except episode_sources.SourceUnavailable:
            failed = number
            break
    for row in missing:
        number = row["number"]
        if checked.get(number):
            row["selectable"] = True
            row.pop("reason", None)
        elif number not in checked:
            row["reason"] = "search_unavailable" if number == failed else "source_not_checked"
    if failed is not None or len(checked) < len(numbers):
        return "unavailable" if failed is not None else "partial", {
            "key": key, "checked": list(checked.items()), "started": valid_cursor["started"] if valid_cursor else now,
        }
    return "checked", None


def read_preview(*, source=None, choice=None, reference=None, cursor=None):
    with subscription_read() as (profile, config, connection):
        links = subscriptions._read(profile)
        if reference is not None:
            link = subscriptions._saved_link(links, reference, allowed_phases={"active", "inactive"})
            if source is not None and subscriptions._link_for(links, source) is not link:
                raise subscriptions.StaleSavedSubscription("The saved season changed. Open the subscription again.")
            tvdb, season = link["tvdb_id"], link["season"]
        else:
            link = None
            if source is None or choice is None:
                raise ValueError("Expected a saved season or signed series choice")
            if choice["revision"] != config["revision"]:
                raise subscriptions.StaleSavedSubscription("Download settings changed. Look up the series again.")
            tvdb, season = choice["tvdb_id"], choice["season"]
            current = subscriptions._link_for(links, source)
            if current and current["phase"] != "inactive":
                raise subscriptions.StaleSavedSubscription("Open the current subscription to check this season.")
            if current and (current["tvdb_id"], current["season"]) == (tvdb, season):
                link = current
        if season <= 0 or (source and source.get("local_season_number") not in (None, season)):
            raise ValueError("Expected a regular season matching the anime detail")

        options = config["options"]
        keys = link["keys"] if link else source["keys"] if source else []
        context = {
            "keys": keys, "tvdb_id": tvdb, "season": season, "revision": config["revision"],
            "destination": destination_key(Path(link["path"])) if link else "",
            "mode": "active" if link and link["phase"] == "active" else "subscribe",
            "subscription": subscriptions.saved_action_reference(link) if link else None,
            "detail": source, "provider": None, "selectable": [], "volume": None,
        }
        try:
            root = Path(inspect_download_paths(
                load_settings(), options["library_path"], options["working_path"],
            )["library_path"])
        except DownloadPathError as error:
            if error.code != "folder_unavailable":
                raise
            root = None
        marker = episode_storage.volume_key(root) if root is not None else None
        if root is None or marker is None:
            return {
                "source_scope": "none", "source_status": "not_checked", "catalog_source": None,
                "catalog_complete": False, "storage_state": "unavailable", "episodes": [],
                "series": {"tvdb_id": tvdb, "season": season, "title": link["title"] if link else ""},
                "revision": config["revision"],
            }, context
        with series_api(*connection) as call:
            series = subscriptions._existing(call, tvdb)
            owner = link
            series_id = None
            if series:
                owner = next((row for row in links if row["tvdb_id"] == tvdb
                              and row.get("series_id") == series.get("id")), None)
                if owner is None:
                    raise subscriptions.SubscriptionError("This series already exists in Sonarr outside AniBase subscriptions.")
                series_id = subscriptions._owned(series, owner)
                if link:
                    subscriptions._owned(series, link)
            elif link and link["phase"] == "active":
                raise subscriptions.SubscriptionError("The saved series is unavailable in Sonarr.")
            if not series:
                candidates = [row for row in lookup_series(call, f"tvdb:{tvdb}") if row["tvdbId"] == tvdb]
                series = candidates[0] if len(candidates) == 1 else None
            if not series or not isinstance(series.get("title"), str):
                raise subscriptions.SubscriptionError("Sonarr could not verify the selected series and season.")
            _records(series.get("seasons"))
            if season not in seasons(series):
                raise subscriptions.SubscriptionError("Sonarr could not verify the selected series and season.")
            selected = link or owner
            if source and source.get("local_name"):
                folder = subscriptions._series_path(root, source, series, season)
                if selected and folder != Path(selected["path"]):
                    raise subscriptions.SubscriptionError("This subscription uses a different local folder.")
            elif selected:
                folder = Path(selected["path"])
            elif source:
                folder = subscriptions._series_path(root, source, series, season)
            else:
                raise subscriptions.SubscriptionError("Choose a local folder for this season.")
            if not subscriptions.valid_destination({"path": folder, "season": season}, root):
                raise subscriptions.SubscriptionError("Check the series and season folders before continuing.")
            result = _read_preview(call, series=series, series_id=series_id, tvdb=tvdb,
                                   season=season, root=root, folder=folder, source=source)
            provider = episode_sources.active(call, profile, config)

        missing = [row for row in result["episodes"] if row["state"] == "missing"]
        if provider:
            result["source_scope"] = "archives" if provider["scope"] == "archive" else provider["scope"]
            if not result["catalog_complete"]:
                result["source_status"] = "not_checked"
            elif provider["scope"] == "archive":
                result["source_status"] = "supported"
                for row in missing:
                    row["selectable"] = True
                    row.pop("reason", None)
            else:
                state, continuation = _rss_coverage(
                    provider, series["title"], season, missing,
                    (tvdb, season, config["revision"], destination_key(folder)), cursor,
                )
                result["source_status"] = state
                if continuation:
                    result["source_cursor"] = continuation

        result.update(series={"tvdb_id": tvdb, "season": season, "title": series["title"]},
                      revision=config["revision"])
        context.update(destination=destination_key(folder), provider=episode_sources.identity(provider), volume=marker,
                       selectable=[row["number"] for row in missing if row["selectable"]])
        if episode_storage.volume_key(root) != marker:
            result.update(storage_state="unavailable", catalog_complete=False, source_status="not_checked", episodes=[])
            result.pop("source_cursor", None)
            context.update(selectable=[], volume=None, provider=None)
        return result, context
