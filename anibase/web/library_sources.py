"""Browse indexed series and play a particular file by its stable ID."""

import os
import sqlite3

from flask import abort, jsonify, redirect, render_template, request, url_for

from anibase import constants, library_folders
from anibase.db import db_connection
from anibase.library_identity import file_stat_key
from anibase.library_review import ReviewConflict, assign_file, link_progress, reset_file, review_progress_entries
from anibase.library_watch import save_progress
from anibase.logging import app_log
from anibase.media import get_episode_sort_key
from anibase.metadata import get_cached_metadata_only
from anibase.scanner import get_valid_anime_paths, sync_all_library
from anibase.utils import normalize_library_path
from anibase.web.api.media_routes import stream_library_file
from anibase.web.helpers import host_only, is_local_request, require_action_token, require_playback_action_token


def library_sources(*, import_result=None, import_error=None):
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
        continuing = conn.execute("""
            SELECT f.id, s.title, f.label, w.current_seconds, f.relative_path
            FROM library_watch_progress w JOIN library_files f ON f.id = w.file_id
            LEFT JOIN library_sources l ON l.id = f.source_id
            LEFT JOIN library_series s ON s.id = l.series_id
            WHERE w.continue_watching = 1 AND f.available = 1
            ORDER BY w.updated_at DESC LIMIT 20
        """).fetchall()
    return render_template("library_sources.html", series=series, unresolved=unresolved,
                           continuing=continuing, can_import=is_local_request(),
                           import_result=import_result, import_error=import_error)


def library_series(series_id):
    with db_connection() as conn:
        series = conn.execute("SELECT title, anilist_id FROM library_series WHERE id = ?",
                              (series_id,)).fetchone()
        files = conn.execute("""
            SELECT f.id, f.relative_path, f.episode_key, f.label, l.root, l.relative_path,
                   COALESCE(w.watched, 0), COALESCE(w.current_seconds, 0)
            FROM library_files f JOIN library_sources l ON f.source_id = l.id
            LEFT JOIN library_watch_progress w ON w.file_id = f.id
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
    for file_id, path, episode_key, label, root, source_path, watched, seconds in sorted(
            files, key=_series_file_order):
        episodes.setdefault(episode_key or file_id, (label, []))[1].append(
            (file_id, os.path.basename(path), os.path.basename(root), source_path, watched, seconds))
    return render_template("library_sources.html", title=series[0], anilist_id=series[1],
                           suggested_id=suggested_id, episodes=episodes.values(),
                           can_review=is_local_request())


def _series_file_order(row):
    season, _, number = (row[2] or "").partition(":")
    if number:
        try:
            return 0, int(season) if season != "absolute" else 0, float(number), row[1].casefold()
        except ValueError:
            pass
    return 1, *get_episode_sort_key(row[1])


def _file_target(file_id):
    with db_connection() as conn:
        row = conn.execute("""
            SELECT root, relative_path, file_key, signature FROM library_files WHERE id = ? AND available = 1
        """, (file_id,)).fetchone()
    if not row:
        abort(404)
    root, relative, indexed_key, signature = row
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
            if file_stat_key(info) != indexed_key or str(info.st_mtime_ns) != signature.partition(":")[0]:
                abort(404)
    except OSError:
        abort(404)
    return root, relative


def library_file(file_id):
    _, relative = _file_target(file_id)
    with db_connection() as conn:
        row = conn.execute("SELECT current_seconds, continue_watching, watched FROM library_watch_progress WHERE file_id = ?",
                           (file_id,)).fetchone()
    resume = row[0] if row and (row[1] or not row[2]) else 0
    return render_template("library_sources.html", file_id=file_id, title=relative.split("/")[-1],
                           progress_url=url_for("library_file_progress", file_id=file_id), resume=resume)


def library_file_stream(file_id):
    return stream_library_file(*_file_target(file_id))


@host_only
@require_action_token
def import_library_history():
    try:
        result = sync_all_library("Library history import", enrich_metadata=False, import_watch_history=True)
    except (sqlite3.Error, OSError) as error:
        app_log(f"Library history import failed: {error}", "ERROR")
        return library_sources(import_error="History import failed. Your existing watch data is still available."), 503
    if not result["ok"]:
        message = ("A library scan is running. Try again when it finishes."
                   if result.get("reason") == "sync_in_progress"
                   else result.get("message") or "Connect all configured anime folders before importing watch history.")
        return library_sources(import_error=message), 409
    return library_sources(import_result=result)


@require_playback_action_token
def library_file_progress(file_id):
    _file_target(file_id)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    try:
        save_progress(file_id, data.get("seconds"), data.get("duration"), ended=data.get("ended") is True)
    except ValueError:
        abort(400)
    except sqlite3.Error:
        abort(503)
    return jsonify(ok=True)


def _review_page(*, file_id="", origin="", error=None, status=200):
    search = request.values.get("q", "").strip()[:160]
    with constants.WATCH_DATA_LOCK, db_connection() as conn:
        if file_id:
            _file_target(file_id)
            file = conn.execute("""
                SELECT f.relative_path, f.episode_key, s.title, m.file_id IS NOT NULL
                FROM library_files f LEFT JOIN library_sources l ON l.id = f.source_id
                LEFT JOIN library_series s ON s.id = l.series_id
                LEFT JOIN library_file_matches m ON m.file_id = f.id WHERE f.id = ?
            """, (file_id,)).fetchone()
            if not file:
                abort(404)
            series = conn.execute("""
                SELECT s.id, s.title, MIN(l.relative_path)
                FROM library_series s LEFT JOIN library_sources l ON l.series_id = s.id
                GROUP BY s.id ORDER BY s.title COLLATE NOCASE, s.id
            """).fetchall()
            return render_template("library_review.html", file_id=file_id, file=file,
                                   series=series, error=error), status
        entries = review_progress_entries(conn)
        if origin and origin not in entries:
            abort(404)
        if origin:
            targets = conn.execute("""
                SELECT f.id, f.relative_path, f.root, f.label
                FROM library_files f LEFT JOIN library_sources l ON l.id = f.source_id
                LEFT JOIN library_series s ON s.id = l.series_id
                WHERE f.available = 1 AND f.retired = 0
                  AND NOT EXISTS (SELECT 1 FROM library_watch_progress w WHERE w.file_id = f.id)
                  AND (instr(lower(f.relative_path), lower(?)) > 0
                       OR instr(lower(s.title), lower(?)) > 0)
                ORDER BY f.relative_path LIMIT 81
            """, (search, search)).fetchall() if search else []
            return render_template("library_review.html", origin=origin, entry=entries[origin],
                                   targets=targets[:80], more=len(targets) > 80, search=search, error=error), status
        unmatched = conn.execute("""
            SELECT id, relative_path FROM library_files
            WHERE available = 1 AND source_id IS NULL ORDER BY relative_path
        """).fetchall()
        return render_template("library_review.html", unmatched=unmatched, entries=entries,
                               saved=request.args.get("saved") == "1", error=error), status


@host_only
def library_review():
    return _review_page(file_id=request.args.get("file", ""), origin=request.args.get("origin", ""))


@host_only
@require_action_token
def save_library_review():
    action = request.form.get("action")
    file_id = request.form.get("file_id", "")
    origin = request.form.get("origin", "")
    if action not in {"assign", "reset", "link"}:
        abort(400)
    if action == "link":
        file_id = ""
        _file_target(request.form.get("target", ""))
    else:
        origin = ""
        _file_target(file_id)
    try:
        with constants.WATCH_DATA_LOCK, db_connection(timeout=1) as conn:
            conn.execute("BEGIN IMMEDIATE")
            if action == "assign":
                assign_file(conn, file_id, series_id=request.form.get("series", ""),
                            new_title=request.form.get("new_title", "").strip(),
                            season=request.form.get("season", "").strip(),
                            episode=request.form.get("episode", "").strip())
            elif action == "reset":
                reset_file(conn, file_id)
            else:
                link_progress(conn, origin, request.form.get("target", ""))
    except ReviewConflict as error:
        return _review_page(error=str(error), status=409)
    except ValueError as error:
        return _review_page(file_id=file_id, origin=origin, error=str(error), status=400)
    except sqlite3.Error:
        return _review_page(error="The library is busy. Try again shortly.", status=503)
    return redirect(url_for("library_review", saved="1"), code=303)


def register_library_source_routes(app):
    app.add_url_rule("/library/sources", view_func=library_sources)
    app.add_url_rule("/library/series/<series_id>", view_func=library_series)
    app.add_url_rule("/library/file/<file_id>", view_func=library_file)
    app.add_url_rule("/library/file/<file_id>/stream", view_func=library_file_stream)
    app.add_url_rule("/library/file/<file_id>/progress", view_func=library_file_progress, methods=["POST"])
    app.add_url_rule("/library/sources/import-history", view_func=import_library_history, methods=["POST"])
    app.add_url_rule("/library/sources/review", view_func=library_review)
    app.add_url_rule("/library/sources/review", view_func=save_library_review, methods=["POST"])
