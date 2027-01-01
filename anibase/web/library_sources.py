"""Browse indexed series and play a particular file by its stable ID."""

import os

from flask import abort, render_template

from anibase import constants, library_folders
from anibase.db import db_connection
from anibase.media import get_episode_sort_key
from anibase.metadata import get_cached_metadata_only
from anibase.scanner import get_valid_anime_paths
from anibase.utils import normalize_library_path
from anibase.web.api.media_routes import stream_library_file


def library_sources():
    with db_connection() as conn:
        series = conn.execute("""
            SELECT s.id, s.title, COUNT(f.id), COUNT(DISTINCT l.id), MIN(l.relative_path)
            FROM library_series s
            JOIN library_sources l ON l.series_id = s.id
            JOIN library_files f ON f.source_id = l.id AND f.available = 1
            GROUP BY s.id ORDER BY s.title COLLATE NOCASE, s.id
        """).fetchall()
        unresolved = conn.execute("""
            SELECT id, relative_path FROM library_files
            WHERE available = 1 AND source_id IS NULL ORDER BY relative_path
        """).fetchall()
    return render_template("library_sources.html", series=series, unresolved=unresolved)


def library_series(series_id):
    with db_connection() as conn:
        series = conn.execute("SELECT title, anilist_id FROM library_series WHERE id = ?",
                              (series_id,)).fetchone()
        files = conn.execute("""
            SELECT f.id, f.relative_path, f.episode_key, f.label, l.root, l.relative_path
            FROM library_files f JOIN library_sources l ON f.source_id = l.id
            WHERE l.series_id = ? AND f.available = 1 ORDER BY f.root, f.relative_path
        """, (series_id,)).fetchall()
    if not series or not files:
        abort(404)
    # Cached title matches provide a lookup hint. Only an explicit folder ID
    # is authoritative for grouping sources.
    metadata = get_cached_metadata_only(series[0]) if not series[1] else None
    suggested_id = (metadata or {}).get("anilist_id")
    if not isinstance(suggested_id, int) or isinstance(suggested_id, bool) or suggested_id < 1:
        suggested_id = None
    episodes = {}
    for file_id, path, episode_key, label, root, source_path in sorted(
            files, key=lambda row: get_episode_sort_key(row[1])):
        episodes.setdefault(episode_key or file_id, (label, []))[1].append(
            (file_id, os.path.basename(path), os.path.basename(root), source_path))
    return render_template("library_sources.html", title=series[0], anilist_id=series[1],
                           suggested_id=suggested_id, episodes=episodes.values())


def _file_target(file_id):
    with db_connection() as conn:
        row = conn.execute("""
            SELECT root, relative_path FROM library_files WHERE id = ? AND available = 1
        """, (file_id,)).fetchone()
    if not row:
        abort(404)
    root, relative = row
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
    except OSError:
        abort(404)
    return root, relative


def library_file(file_id):
    _, relative = _file_target(file_id)
    return render_template("library_sources.html", file_id=file_id, title=relative.split("/")[-1])


def library_file_stream(file_id):
    return stream_library_file(*_file_target(file_id))


def register_library_source_routes(app):
    app.add_url_rule("/library/sources", view_func=library_sources)
    app.add_url_rule("/library/series/<series_id>", view_func=library_series)
    app.add_url_rule("/library/file/<file_id>", view_func=library_file)
    app.add_url_rule("/library/file/<file_id>/stream", view_func=library_file_stream)
