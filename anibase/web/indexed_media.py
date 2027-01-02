"""Resolve playback requests to an exact indexed file."""

import os
from pathlib import Path

from flask import abort, request
from werkzeug.exceptions import NotFound

from anibase import constants, library_folders
from anibase.db import db_connection
from anibase.desktop.subscriptions import managed_season_paths
from anibase.library_identity import matches_indexed_file
from anibase.scanner import find_media_path, get_valid_anime_paths
from anibase.utils import normalize_library_path


def file_target(file_id):
    with db_connection() as conn:
        row = conn.execute("""
            SELECT root, relative_path, file_key, signature, sample
            FROM library_files WHERE id = ? AND available = 1 AND retired = 0
        """, (file_id,)).fetchone()
    if not row:
        abort(404)
    root, relative, indexed_key, signature, sample = row
    roots = {os.path.normcase(os.path.realpath(path)) for path in get_valid_anime_paths()}
    if os.path.normcase(root) not in roots or os.path.normcase(os.path.realpath(root)) != os.path.normcase(root):
        abort(404)
    parts = relative.split("/")
    if any(part in ("", ".", "..") or library_folders.ignored(part) for part in parts):
        abort(404)
    if "\x00" in relative or (os.name == "nt" and ("\\" in relative or ":" in relative)):
        abort(404)
    path = os.path.join(root, *parts)
    movie = normalize_library_path(constants.MOVIE_PATH)
    if movie:
        movie = os.path.normcase(os.path.realpath(movie))
        try:
            in_movies = os.path.commonpath((movie, os.path.normcase(path))) == movie
        except ValueError:
            in_movies = False
        if in_movies:
            abort(404)
    for offset in range(1, len(parts)):
        if not library_folders.usable_directory(os.path.join(root, *parts[:offset])):
            abort(404)
    try:
        if not list(library_folders.video_files(os.path.dirname(path), [parts[-1]])):
            abort(404)
        if indexed_key and signature:
            info = os.lstat(path)
            if not matches_indexed_file(root, relative, info, indexed_key, signature, sample):
                abort(404)
    except OSError:
        abort(404)
    return root, relative


def indexed_anime_path(file_id, anime_name, episode):
    root, relative = file_target(file_id)
    parts = episode.split("/")
    path = os.path.join(root, *relative.split("/"))
    anime_path = path
    for _ in parts:
        anime_path = os.path.dirname(anime_path)
    if (any(part in ("", ".", "..") for part in parts)
            or os.path.basename(anime_path) != anime_name or os.path.join(anime_path, *parts) != path):
        abort(404)
    return anime_path


def playback_path(find_media_path, anime_name, episode):
    file_id = request.args.get("file_id")
    if file_id is None:
        return find_media_path(anime_name)
    return indexed_anime_path(file_id, anime_name, episode)


def managed_resume_items(limit, legacy_episodes):
    """Return visible managed resumes and legacy entries superseded by indexed progress."""
    seasons = managed_season_paths()
    if not seasons:
        return [], set()
    with db_connection() as conn:
        rows = conn.execute("""
            SELECT f.id, f.root, f.relative_path, w.current_seconds, w.duration, w.updated_at, w.continue_watching
            FROM library_watch_progress w JOIN library_files f ON f.id = w.file_id
            WHERE f.available = 1 AND f.retired = 0
            ORDER BY w.updated_at DESC, f.id
        """).fetchall()
    items = []
    shown = set()
    superseded = set()
    for file_id, root, relative, seconds, duration, updated, continuing in rows:
        path = Path(root, relative)
        if path.parent not in seasons:
            continue
        folder = path.parent.parent
        episode = path.relative_to(folder).as_posix()
        legacy_key = (folder.name, episode)
        show = continuing and seconds > 0 and folder not in shown and len(items) < limit
        # The legacy URL can resolve to a copy of this title in a different root.
        legacy_path = find_media_path(folder.name) if legacy_key in legacy_episodes else None
        supersedes_legacy = legacy_path is not None and Path(legacy_path) == folder
        if not (show or supersedes_legacy):
            continue
        try:
            if file_target(file_id) != (root, relative):
                continue
        except NotFound:
            continue
        if supersedes_legacy:
            superseded.add(legacy_key)
        if show:
            shown.add(folder)
            items.append((file_id, folder, episode, seconds, duration, updated))
    return items, superseded


def indexed_episode_rows(episode_dir, current_id):
    rows = {}
    with db_connection() as conn:
        for root in get_valid_anime_paths():
            root = os.path.realpath(root)
            try:
                if os.path.commonpath((root, episode_dir)) != root:
                    continue
            except ValueError:
                continue
            relative = os.path.relpath(episode_dir, root).replace(os.sep, "/")
            prefix = "" if relative == "." else relative + "/"
            # Bound the lookup to this directory prefix with the existing root/path index.
            upper = relative + "0" if prefix else chr(0x10ffff)
            for path, file_id, series_id, seconds, duration, watched, continuing in conn.execute("""
                SELECT f.relative_path, f.id, s.series_id, w.current_seconds, w.duration, w.watched, w.continue_watching
                FROM library_files f LEFT JOIN library_sources s ON s.id = f.source_id
                LEFT JOIN library_watch_progress w ON w.file_id = f.id
                WHERE f.root = ? AND f.relative_path >= ? AND f.relative_path < ?
                  AND f.available = 1 AND f.retired = 0
            """, (root, prefix, upper)):
                name = path[len(prefix):]
                if not name or "/" in name:
                    continue
                if name not in rows or file_id == current_id:
                    rows[name] = (file_id, {
                        "series_id": series_id,
                        "watched": bool(watched), "progress": round(100 * seconds / duration) if duration else 0,
                        "current_seconds": (seconds or 0) if continuing or not watched else 0,
                    })
    return rows
