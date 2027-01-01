"""Persist user selections without inferring matches from names."""

from decimal import Decimal, InvalidOperation
import re

from anibase.library_identity import create_series, manual_source
from anibase.library_watch import _migration_plan, legacy_origin, summarize_progress


class ReviewConflict(ValueError):
    pass


def _episode_fields(season, episode):
    if not re.fullmatch(r"\d{1,5}(?:\.\d{1,3})?", episode):
        raise ValueError("Enter an episode number, such as 7 or 12.5.")
    try:
        number = Decimal(episode)
    except InvalidOperation as error:
        raise ValueError("Enter a valid episode number.") from error
    if number <= 0:
        raise ValueError("The episode number must be greater than zero.")
    number_text = format(number.normalize(), "f")
    if not season:
        return f"absolute:{number_text}", f"Episode {number_text}"
    if not re.fullmatch(r"\d{1,3}", season):
        raise ValueError("Enter a season between 0 and 999.")
    season_number = int(season)
    label = (f"Special {number_text}" if season_number == 0
             else f"Season {season_number} · Episode {number_text}")
    return f"{season_number}:{number_text}", label


def assign_file(conn, file_id, *, series_id, new_title, season, episode):
    row = conn.execute("""
        SELECT root, relative_path, source_id, episode_key, label
        FROM library_files WHERE id = ? AND available = 1 AND retired = 0
    """, (file_id,)).fetchone()
    if not row:
        raise ReviewConflict("This file is no longer available. Refresh the library and try again.")
    if bool(series_id) == bool(new_title):
        raise ValueError("Choose an existing series or enter a new series title.")
    if len(new_title) > 160 or any(ord(char) < 32 for char in new_title):
        raise ValueError("Enter a series title of up to 160 characters.")
    key, label = _episode_fields(season, episode)
    if new_title:
        series_id = create_series(conn, new_title)
    elif not conn.execute("SELECT 1 FROM library_series WHERE id = ?", (series_id,)).fetchone():
        raise ValueError("Choose a series from the list.")
    root, path, detected_source, detected_episode, detected_label = row
    source = manual_source(conn, root, path, series_id)
    conn.execute("""
        INSERT INTO library_file_matches VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(file_id) DO UPDATE SET series_id = excluded.series_id,
            episode_key = excluded.episode_key, label = excluded.label
    """, (file_id, series_id, key, label, detected_source, detected_episode, detected_label))
    conn.execute("UPDATE library_files SET source_id = ?, episode_key = ?, label = ? WHERE id = ?",
                 (source, key, label, file_id))


def reset_file(conn, file_id):
    match = conn.execute("""
        SELECT detected_source, detected_episode, detected_label FROM library_file_matches WHERE file_id = ?
    """, (file_id,)).fetchone()
    if match:
        conn.execute("UPDATE library_files SET source_id = ?, episode_key = ?, label = ? WHERE id = ?",
                     (*match, file_id))
        conn.execute("DELETE FROM library_file_matches WHERE file_id = ?", (file_id,))


def review_progress_entries(conn):
    entries = {}
    for file_id, path, root, seconds, watched in conn.execute("""
        SELECT f.id, f.relative_path, f.root, w.current_seconds, w.watched
        FROM library_files f JOIN library_watch_progress w ON w.file_id = f.id
        WHERE f.available = 0 AND (w.current_seconds > 0 OR w.watched = 1)
        AND NOT EXISTS (SELECT 1 FROM library_watch_matches m WHERE m.origin = 'file:' || f.id)
        ORDER BY w.updated_at DESC
    """):
        entries[f"file:{file_id}"] = (path, root, seconds, watched, (file_id, ))
    _, _, unresolved = _migration_plan(conn)
    for (name, episode), rows in unresolved.items():
        progress = summarize_progress(rows)
        if progress[0] > 0 or progress[2]:
            entries[legacy_origin(name, episode)] = (episode, name, progress[0], progress[2], progress)
    return entries


def link_progress(conn, origin, target):
    if not conn.execute("SELECT 1 FROM library_files WHERE id = ? AND available = 1 AND retired = 0",
                        (target,)).fetchone():
        raise ReviewConflict("The selected file is no longer available.")
    if conn.execute("SELECT 1 FROM library_watch_progress WHERE file_id = ?", (target,)).fetchone():
        raise ReviewConflict("The selected file already has watch progress. Choose a file without saved progress.")
    entry = review_progress_entries(conn).get(origin)
    if not entry:
        raise ReviewConflict("This watch history entry is no longer awaiting review.")
    progress = entry[4]
    if origin.startswith("file:"):
        progress = conn.execute("""
            SELECT current_seconds, duration, watched, updated_at, continue_watching
            FROM library_watch_progress WHERE file_id = ?
        """, progress).fetchone()
    conn.execute("INSERT INTO library_watch_progress VALUES (?, ?, ?, ?, ?, ?)", (target, *progress))
    conn.execute("INSERT INTO library_watch_matches VALUES (?, ?)", (origin, target))
    conn.execute("DELETE FROM library_pending_watch_origins WHERE origin = ?", (origin,))
