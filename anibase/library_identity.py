"""Persistent series and source identities for the library transition."""

import os
import re
import uuid

from anibase.library_candidates import group_candidates
from anibase.media import parse_episode_identity

_ANILIST_TAG = re.compile(r"\s*\[anilist[-=]([1-9]\d{0,9})\]$", re.I)


def create_series(conn, title, *, anilist_id=None, mal_id=None):
    title = str(title).strip()
    if not title:
        raise ValueError("A series title is required")
    identifier = uuid.uuid4().hex
    conn.execute("INSERT INTO library_series (id, title, anilist_id, mal_id) VALUES (?, ?, ?, ?)",
                 (identifier, title, anilist_id, mal_id))
    return identifier


def add_source(conn, series_id, root, relative_path):
    root = os.path.realpath(os.path.abspath(os.fspath(root)))
    relative_path = os.fspath(relative_path)
    if (not relative_path or os.path.isabs(relative_path) or "\x00" in relative_path
            or "\\" in relative_path or ":" in relative_path):
        raise ValueError("Invalid relative source path")
    parts = relative_path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("Invalid relative source path")
    target = os.path.join(root, *parts)
    if os.path.commonpath((root, os.path.realpath(target))) != root:
        raise ValueError("Source escapes its library root")
    if not conn.execute("SELECT 1 FROM library_series WHERE id = ?", (series_id,)).fetchone():
        raise ValueError("Unknown series")
    identifier = uuid.uuid4().hex
    conn.execute("INSERT INTO library_sources (id, series_id, root, relative_path) VALUES (?, ?, ?, ?)",
                 (identifier, series_id, root, relative_path))
    return identifier


def _source_for(conn, root, relative, group, title, provider_id):
    row = conn.execute("""
        SELECT id FROM library_sources WHERE root = ? AND relative_path = ? AND group_key = ?
    """, (root, relative, group)).fetchone()
    if row:
        return row[0]
    series = None
    if provider_id:
        matches = conn.execute("SELECT id FROM library_series WHERE anilist_id = ?",
                               (provider_id,)).fetchall()
        if len(matches) == 1:
            series = matches[0][0]
    if not series:
        series = create_series(conn, title, anilist_id=provider_id)
    source = uuid.uuid4().hex
    conn.execute("""
        INSERT INTO library_sources (id, series_id, root, relative_path, group_key)
        VALUES (?, ?, ?, ?, ?)
    """, (source, series, root, relative, group))
    return source


def _numbered_episode(path, owner):
    identity = parse_episode_identity(path)
    if identity["kind"] != "episode":
        return None, identity["display_name"]
    season = identity.get("season")
    if season is None:
        parent = os.path.relpath(os.path.dirname(path), owner)
        match = re.search(r"(?i)(?:^|[/\\\\])(?:season|musim|s)[ ._-]*(\d+)(?=$|[/\\\\])", parent)
        if match:
            season = int(match[1])
    number = identity["number"]
    key = f"{season if season is not None else 'absolute'}:{number}"
    label = f"Season {season} · {identity['display_name']}" if season is not None else identity["display_name"]
    return key, label


def _record_files(conn, root, owner, paths, source):
    for path in paths:
        relative = os.path.relpath(path, root).replace(os.sep, "/")
        key, label = _numbered_episode(path, owner)
        conn.execute("""
            INSERT INTO library_files (id, source_id, root, relative_path, episode_key, label, available)
            VALUES (?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(root, relative_path) DO UPDATE SET source_id = excluded.source_id,
                episode_key = excluded.episode_key, label = excluded.label, available = 1
        """, (uuid.uuid4().hex, source, root, relative, key, label))


def _owner_files(conn, root, owner, paths, container):
    relative = os.path.relpath(owner, root).replace(os.sep, "/")
    title = os.path.basename(owner)
    tag = _ANILIST_TAG.search(title)
    if tag and title[:tag.start()].strip():
        source = _source_for(conn, root, relative, "", title[:tag.start()].strip(), int(tag[1]))
        _record_files(conn, root, owner, paths, source)
        return

    groups, unresolved = group_candidates(paths)
    had_mixed_sources = conn.execute("""
        SELECT 1 FROM library_sources WHERE root = ? AND relative_path = ? AND group_key <> ''
        LIMIT 1
    """, (root, relative)).fetchone()
    if container or len(groups) > 1 or had_mixed_sources:
        for key, entries in groups.items():
            source = _source_for(conn, root, relative, key, entries[0][1]["title"], None)
            _record_files(conn, root, owner, (path for path, _ in entries), source)
        _record_files(conn, root, owner, unresolved, None)
    else:
        source = _source_for(conn, root, relative, "", title, None)
        _record_files(conn, root, owner, paths, source)


def update_inventory(conn, scanned_roots):
    """Publish a complete scan without deleting identities or user data."""
    conn.execute("UPDATE library_files SET available = 0 WHERE available = 1")
    seen = set()
    for root, owners in scanned_roots:
        containers = set()
        for owner in owners:
            parent = owner
            while parent != root:
                parent = os.path.dirname(parent)
                if parent in containers:
                    break
                containers.add(parent)
        for owner, paths in sorted(owners.items()):
            new_paths = []
            for path in sorted(paths):
                key = os.path.normcase(path)
                if key not in seen:
                    seen.add(key)
                    new_paths.append(path)
            if new_paths:
                _owner_files(conn, root, owner, new_paths, owner in containers or owner == root)


def is_mixed_source(conn, path):
    target = os.path.normcase(os.path.normpath(path))
    rows = conn.execute("""
        SELECT DISTINCT root, relative_path FROM library_sources WHERE group_key <> ''
    """)
    return any(os.path.normcase(os.path.normpath(os.path.join(root, relative))) == target
               for root, relative in rows)
