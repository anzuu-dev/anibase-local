"""Portable backup of file-based watch progress and manual series matches."""

from collections import defaultdict
from datetime import datetime
import json
import math
import re

from anibase.library_identity import manual_source
from anibase.library_review import _episode_fields
from anibase.library_watch import legacy_origin

_FILE_COLUMNS = "f.id, f.relative_path, f.file_key, f.sample"
_ID = re.compile(r"[0-9a-f]{32}")
_SAMPLE = re.compile(r"[0-9a-f]{64}")


def _size(key):
    suffix = key.rpartition(":")[2] if key else ""
    return int(suffix) if suffix.isascii() and suffix.isdigit() else None


def _file_record(file_id, path, key, sample):
    return {"id": file_id, "path": path, "size": _size(key), "sample": sample}


def export_library_state(conn):
    """Include unavailable profiles' data without exporting absolute roots."""
    rows = conn.execute(f"""
        SELECT {_FILE_COLUMNS}, w.file_id, w.current_seconds, w.duration, w.watched,
               w.updated_at, w.continue_watching, m.series_id, m.episode_key
        FROM library_files f LEFT JOIN library_watch_progress w ON w.file_id = f.id
        LEFT JOIN library_file_matches m ON m.file_id = f.id
        WHERE w.file_id IS NOT NULL OR m.file_id IS NOT NULL
        ORDER BY f.id
    """)
    links = defaultdict(list)
    for origin, file_id in conn.execute("""
        SELECT origin, file_id FROM library_watch_matches WHERE substr(origin, 1, 7) = 'legacy:'
        ORDER BY origin
    """):
        links[file_id].append(origin)
    files = []
    series_ids = set()
    for file_id, path, key, sample, progress_id, seconds, duration, watched, updated, continuing, series_id, episode in rows:
        record = _file_record(file_id, path, key, sample)
        if progress_id:
            record["progress"] = {
                "seconds": seconds, "duration": duration, "watched": bool(watched),
                "updated_at": updated, "continue_watching": bool(continuing),
            }
            if links[file_id]:
                record["origins"] = links[file_id]
        if series_id:
            record["match"] = {"series": series_id, "episode": episode}
            series_ids.add(series_id)
        files.append(record)

    series = {}
    for series_id, title, anilist_id, mal_id in conn.execute(
            "SELECT id, title, anilist_id, mal_id FROM library_series ORDER BY id"):
        if series_id not in series_ids:
            continue
        anchor = conn.execute(f"""
            SELECT {_FILE_COLUMNS}
            FROM library_sources s JOIN library_files f ON f.source_id = s.id AND f.available = 1
            WHERE s.series_id = ? AND f.sample IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM library_file_matches m WHERE m.file_id = f.id)
            ORDER BY f.relative_path, f.id LIMIT 1
        """, (series_id,)).fetchone()
        series[series_id] = {"title": title, "anilist_id": anilist_id, "mal_id": mal_id,
                             "anchor": _file_record(*anchor) if anchor else None}
    pending = [row[0] for row in conn.execute("SELECT origin FROM library_pending_watch_origins ORDER BY origin")]
    state = {"version": 1, "files": files, "series": series}
    if pending:
        state.update(version=2, pending_origins=pending)
    return state


def _valid_id(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _relative_path(value):
    return (isinstance(value, str) and len(value) <= 4096 and "\x00" not in value
            and not any(part in {"", ".", ".."} for part in value.replace("\\", "/").split("/")))


def _validate_file(record):
    if (not isinstance(record, dict) or not _valid_id(record.get("id"), _ID)
            or not _relative_path(record.get("path"))):
        raise ValueError("Invalid library file")
    sample, size = record.get("sample"), record.get("size")
    if sample is not None and not _valid_id(sample, _SAMPLE):
        raise ValueError("Invalid file sample")
    if size is not None and (type(size) is not int or not 0 <= size < 2 ** 63):
        raise ValueError("Invalid file size")
    if sample is not None and size is None:
        raise ValueError("Missing file size")


def _validate_progress(progress):
    if not isinstance(progress, dict):
        raise ValueError("Invalid library progress")
    for name in ("seconds", "duration"):
        value = progress.get(name)
        if type(value) not in (int, float) or not 0 <= value or not math.isfinite(value):
            raise ValueError("Invalid playback position")
    updated = progress.get("updated_at")
    if not isinstance(updated, str) or len(updated) > 64:
        raise ValueError("Invalid playback timestamp")
    if updated:
        datetime.fromisoformat(updated)
    if any(type(progress.get(key)) is not bool for key in ("watched", "continue_watching")):
        raise ValueError("Invalid playback status")


def _episode(value):
    if not isinstance(value, str) or len(value) > 20:
        raise ValueError("Invalid episode marker")
    season, separator, number = value.partition(":")
    if not separator or not season:
        raise ValueError("Invalid episode marker")
    return _episode_fields("" if season == "absolute" else season, number)


def _validate_origins(origins, seen):
    if not isinstance(origins, list):
        raise ValueError("Invalid watch origins")
    for origin in origins:
        if not isinstance(origin, str) or len(origin) > 16_384 or not origin.startswith("legacy:"):
            raise ValueError("Invalid watch origin")
        parts = json.loads(origin[7:])
        if (not isinstance(parts, list) or len(parts) != 2
                or not all(_relative_path(part) for part in parts)):
            raise ValueError("Invalid watch origin")
        canonical = legacy_origin(*parts)
        if canonical in seen:
            raise ValueError("Duplicate watch origin")
        seen.add(canonical)


def validate_library_state(payload):
    if (not isinstance(payload, dict) or type(payload.get("version")) is not int
            or payload["version"] not in (1, 2) or not isinstance(payload.get("files"), list)
            or not isinstance(payload.get("series"), dict)):
        raise ValueError("Invalid Library Sources backup")
    series = payload["series"]
    for identifier, item in series.items():
        if not _valid_id(identifier, _ID) or not isinstance(item, dict):
            raise ValueError("Invalid match series")
        title = item.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > 1024 or "\x00" in title:
            raise ValueError("Invalid match title")
        for name in ("anilist_id", "mal_id"):
            value = item.get(name)
            if value is not None and (type(value) is not int or not 0 < value < 2 ** 63):
                raise ValueError("Invalid series metadata ID")
        if item.get("anchor") is not None:
            _validate_file(item["anchor"])
    ids = set()
    origin_ids = set()
    if "pending_origins" in payload:
        if payload["version"] < 2:
            raise ValueError("Invalid Library Sources backup version for pending watch origins")
        _validate_origins(payload["pending_origins"], origin_ids)
    for record in payload["files"]:
        _validate_file(record)
        if record["id"] in ids or not ("progress" in record or "match" in record):
            raise ValueError("Invalid or duplicate library record")
        ids.add(record["id"])
        if "progress" in record:
            _validate_progress(record["progress"])
        match = record.get("match")
        if "match" in record:
            if not isinstance(match, dict) or not _valid_id(match.get("series"), _ID) or match["series"] not in series:
                raise ValueError("Unknown match series")
            _episode(match.get("episode"))
        origins = record.get("origins", [])
        if origins and "progress" not in record:
            raise ValueError("Invalid watch origins")
        _validate_origins(origins, origin_ids)


def _file_matches(conn, record):
    if not record.get("sample"):
        return []
    rows = conn.execute("""
        SELECT f.id, f.root, f.relative_path, f.file_key, l.series_id, f.source_id, f.episode_key, f.label
        FROM library_files f LEFT JOIN library_sources l ON l.id = f.source_id
        WHERE f.sample = ? AND f.relative_path = ? AND f.available = 1 AND f.retired = 0
    """, (record["sample"], record["path"]))
    return [row for row in rows if _size(row[3]) == record["size"]]


def _resolve_file(conn, record):
    matches = _file_matches(conn, record)
    return next((row for row in matches if row[0] == record["id"]),
                matches[0] if len(matches) == 1 else None)


def _restore_series(conn, series_id, item):
    existing = conn.execute("SELECT title, anilist_id, mal_id FROM library_series WHERE id = ?",
                            (series_id,)).fetchone()
    expected = (item["title"], item.get("anilist_id"), item.get("mal_id"))
    if existing:
        return series_id if existing == expected else None
    anchor = _resolve_file(conn, item["anchor"]) if item.get("anchor") else None
    if anchor and anchor[4] and not conn.execute(
            "SELECT 1 FROM library_file_matches WHERE file_id = ?", (anchor[0],)).fetchone():
        return anchor[4]
    conn.execute("INSERT INTO library_series (id, title, anilist_id, mal_id) VALUES (?, ?, ?, ?)",
                 (series_id, *expected))
    return series_id


def _restore_match(conn, target, match, series):
    file_id, root, path, _, _, detected_source, detected_episode, detected_label = target
    if conn.execute("SELECT 1 FROM library_file_matches WHERE file_id = ?", (file_id,)).fetchone():
        return False
    series_id = _restore_series(conn, match["series"], series[match["series"]])
    if not series_id:
        return False
    episode, label = _episode(match["episode"])
    source = manual_source(conn, root, path, series_id)
    conn.execute("INSERT INTO library_file_matches VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (file_id, series_id, episode, label, detected_source, detected_episode, detected_label))
    conn.execute("UPDATE library_files SET source_id = ?, episode_key = ?, label = ? WHERE id = ?",
                 (source, episode, label, file_id))
    return True


def restore_library_state(conn, payload):
    """Restore verified matches in the caller's transaction. Leave existing data intact."""
    counts = {"progress": 0, "matches": 0, "unmatched": 0, "kept": 0}
    # Resolve the whole set before writing so two backup files cannot silently
    # attach incompatible records to the same destination file.
    candidates = defaultdict(list)
    pending = list(payload.get("pending_origins", []))
    for record in payload["files"]:
        pending.extend(record.get("origins", []))
        target = _resolve_file(conn, record)
        if target:
            candidates[target[0]].append((record, target))
        else:
            counts["unmatched"] += 1
    for file_id, pairs in candidates.items():
        if len(pairs) != 1:
            counts["unmatched"] += len(pairs)
            continue
        record, target = pairs[0]
        progress = record.get("progress")
        if progress:
            written = conn.execute("""
                INSERT INTO library_watch_progress VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_id) DO NOTHING
            """, (file_id, progress["seconds"], progress["duration"], progress["watched"],
                  progress["updated_at"], progress["continue_watching"])).rowcount
            counts["progress"] += written
            counts["kept"] += 1 - written
            for origin in record.get("origins", []):
                conn.execute("""
                    INSERT INTO library_watch_matches (origin, file_id) VALUES (?, ?)
                    ON CONFLICT(origin) DO NOTHING
                """, (legacy_origin(*json.loads(origin[7:])), file_id))
        if "match" in record:
            restored = _restore_match(conn, target, record["match"], payload["series"])
            counts["matches" if restored else "kept"] += 1
    # A restored legacy row must stay out of the path-based importer until its
    # backed-up file is verified or the user explicitly links it in Review Matches.
    conn.execute("""
        DELETE FROM library_pending_watch_origins WHERE origin IN (SELECT origin FROM library_watch_matches)
    """)
    origins = (legacy_origin(*json.loads(item[7:])) for item in pending)
    counts["pending"] = conn.executemany("""
        INSERT OR IGNORE INTO library_pending_watch_origins (origin)
        SELECT ? WHERE NOT EXISTS (SELECT 1 FROM library_watch_matches WHERE origin = ?)
    """, ((origin, origin) for origin in origins)).rowcount
    return counts
