"""Import legacy watch data and track playback by indexed file ID."""

from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from anibase import constants
from anibase.db import db_connection
from anibase.utils import get_watch_backup_file, is_shutdown_requested, read_json_dict_file


def _path_parts(value):
    if not isinstance(value, str) or "\x00" in value:
        return ()
    parts = value.replace("\\", "/").split("/")
    return tuple(os.path.normcase(part) for part in parts) if all(
        part and part not in (".", "..") and ":" not in part for part in parts
    ) else ()


def _number(value):
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        return 0.0
    return result if math.isfinite(result) and result >= 0 else 0.0


def _timestamp(value):
    if not isinstance(value, str):
        return ""
    try:
        time = datetime.fromisoformat(value)
        return time.astimezone(timezone.utc).isoformat()
    except (ValueError, OSError, OverflowError):
        return ""


def _status_seconds(seconds, progress, duration):
    if seconds is not None:
        return seconds
    return _number(duration) * min(_number(progress), 100) / 100


def _mirror(path):
    for candidate in (path, get_watch_backup_file(path)):
        result, error = read_json_dict_file(candidate, "Legacy watch data")
        if error is None:
            return result
    return {}


def _read_old_rows(conn):
    for table, path in (("watch_history", constants.WATCH_HISTORY_FILE),
                        ("episode_watch_status", constants.WATCH_STATUS_FILE)):
        is_history = table == "watch_history"
        sqlite_store = Path(path).absolute().parent == Path(constants.DB_PATH).absolute().parent
        if sqlite_store:
            if is_history:
                rows = conn.execute("""
                    SELECT history_key, episode, last_seconds, duration, updated_at
                    FROM watch_history
                """).fetchall()
                for name, episode, seconds, duration, updated in rows:
                    yield True, name, episode, seconds, duration, None, updated
            else:
                rows = conn.execute("""
                    SELECT anime_name, episode, current_seconds, duration, watched, updated_at, progress
                    FROM episode_watch_status
                """).fetchall()
                for name, episode, seconds, duration, watched, updated, progress in rows:
                    yield False, name, episode, _status_seconds(seconds, progress, duration), duration, watched, updated
            seeded = conn.execute("SELECT 1 FROM schema_features WHERE name = ?",
                                  (f"{table}_legacy_seeded",)).fetchone()
            if rows or seeded:
                continue

        for name, data in _mirror(path).items():
            if not isinstance(data, dict):
                continue
            entries = [(data.get("episode"), data)] if is_history else data.items()
            for episode, entry in entries:
                if isinstance(entry, dict):
                    duration = entry.get("duration")
                    seconds = (entry.get("last_seconds") if is_history else
                               _status_seconds(entry.get("current_seconds"), entry.get("progress"), duration))
                    yield (is_history, name, episode, seconds, duration, None if is_history else entry.get("watched"),
                           entry.get("updated_at"))


def _migration_plan(conn):
    # Search every ancestor so a legacy entry recorded under a category can
    # resolve. Include offline files in the ambiguity check.
    candidates = defaultdict(set)
    available = set()
    for file_id, path, present in conn.execute("""
        SELECT id, relative_path, available FROM library_files
        UNION ALL
        SELECT p.file_id, p.relative_path, f.available
        FROM library_previous_paths p JOIN library_files f ON f.id = p.file_id
    """):
        parts = _path_parts(path)
        if present:
            available.add(file_id)
        for index in range(len(parts) - 1):
            candidates[(parts[index], parts[index + 1:])].add(file_id)
    imported = {row[0] for row in conn.execute("SELECT file_id FROM library_watch_progress")}
    reviewed = {row[0] for row in conn.execute("SELECT origin FROM library_watch_matches")}
    pending = {row[0] for row in conn.execute("SELECT origin FROM library_pending_watch_origins")}
    matched = defaultdict(list)
    origins = {}
    unresolved = defaultdict(list)
    for history, name, episode, seconds, duration, watched, updated in _read_old_rows(conn):
        if not isinstance(name, str) or name == "Movies" or name.startswith(constants.MOVIE_HISTORY_PREFIX):
            continue
        if not isinstance(episode, str) or not episode:
            continue
        origin = legacy_origin(name, episode)
        if origin in reviewed:
            continue
        entry = (_timestamp(updated), history, _number(seconds), _number(duration), watched in (True, 1))
        if origin in pending:
            unresolved[(name, episode)].append(entry)
            continue
        titles = _path_parts(name)
        found = candidates.get((titles[0], _path_parts(episode)), set()) if len(titles) == 1 else set()
        if len(found) != 1 or not found.issubset(available):
            unresolved[(name, episode)].append(entry)
            continue
        file_id = next(iter(found))
        # Preserve the legacy association in backups even when the indexed
        # progress already exists and takes precedence.
        origins[origin] = file_id
        if file_id not in imported:
            matched[file_id].append(entry)
    plan = [(file_id, *summarize_progress(rows)) for file_id, rows in matched.items()]
    return plan, origins, unresolved


def legacy_origin(name, episode):
    return "legacy:" + json.dumps([os.path.normcase(name), os.path.normcase(episode.replace("\\", "/"))])


def summarize_progress(rows):
    updated, _, seconds, duration, _ = max(rows)
    status_row = max((row for row in rows if not row[1]), default=None)
    watched = bool(status_row and status_row[4])
    has_history = any(row[1] for row in rows)
    return (min(seconds, duration) if duration else seconds, duration, watched, updated,
            has_history and seconds > 0 and not watched)


def _backup_legacy(conn):
    directory = Path(constants.USER_DATA_DIR) / "library-history-backups"
    directory.mkdir(mode=0o700, exist_ok=True)
    identifier = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8]
    with TemporaryDirectory(prefix=".pending-", dir=directory) as temporary:
        bundle = Path(temporary) / "backup"
        bundle.mkdir(mode=0o700)
        with closing(sqlite3.connect(bundle / "library.db")) as destination:
            conn.backup(destination)
            if destination.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise OSError("History database backup could not be verified")
        manifest = {"version": 1, "database": Path(constants.DB_PATH).name, "mirrors": {}}
        for kind, path in (("history", constants.WATCH_HISTORY_FILE), ("status", constants.WATCH_STATUS_FILE)):
            for suffix, source in (("", path), (".bak", get_watch_backup_file(path))):
                try:
                    data = Path(source).read_bytes()
                except FileNotFoundError:
                    continue
                name = f"{kind}.json{suffix}"
                target = bundle / name
                target.write_bytes(data)
                if target.read_bytes() != data:
                    raise OSError("History mirror backup could not be verified")
                manifest["mirrors"][name] = Path(source).name
        (bundle / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        for item in bundle.iterdir():
            with item.open("rb") as handle:
                os.fsync(handle.fileno())
        bundle.rename(directory / identifier)
    return identifier


def migrate_history():
    """Called after a complete scan while the library sync lock is held."""
    with constants.WATCH_DATA_LOCK, db_connection() as conn:
        plan, origins, unresolved = _migration_plan(conn)
        skipped = sum(len(rows) for rows in unresolved.values())
        if not origins or is_shutdown_requested():
            return {"imported": 0, "unresolved": skipped}
        backup = _backup_legacy(conn)
        if is_shutdown_requested():
            return {"imported": 0, "unresolved": skipped, "backup": backup}
        conn.executemany("INSERT INTO library_watch_progress VALUES (?, ?, ?, ?, ?, ?)", plan)
        conn.executemany("INSERT INTO library_watch_matches (origin, file_id) VALUES (?, ?)",
                         origins.items())
    return {"imported": len(plan), "unresolved": skipped, "backup": backup}


def save_progress(file_id, seconds, duration, *, ended=False):
    for value in (seconds, duration):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or _number(value) != value:
            raise ValueError("Invalid playback position")
    seconds, duration = _number(seconds), _number(duration)
    if not duration or seconds > duration + 1:
        raise ValueError("Invalid playback position")
    seconds = min(seconds, duration)
    watched = ended or seconds >= duration * 0.95
    with constants.WATCH_DATA_LOCK, db_connection(timeout=1) as conn:
        conn.execute("""
            INSERT INTO library_watch_progress VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(file_id) DO UPDATE SET current_seconds = excluded.current_seconds,
                duration = excluded.duration, watched = MAX(watched, excluded.watched),
                updated_at = excluded.updated_at, continue_watching = excluded.continue_watching
        """, (file_id, seconds, duration, watched, datetime.now(timezone.utc).isoformat(),
              seconds > 0 and not watched))


def dismiss_resume(file_id):
    with constants.WATCH_DATA_LOCK, db_connection(timeout=1) as conn:
        return conn.execute("""
            UPDATE library_watch_progress SET continue_watching = 0 WHERE file_id = ?
        """, (file_id,)).rowcount > 0
