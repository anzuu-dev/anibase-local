"""Persistent series and source identities for the library transition."""

import errno
import hashlib
import os
import re
import stat
import uuid

from anibase.library_candidates import group_candidates
from anibase.library_folders import named_season_number
from anibase.media import parse_episode_identity
from anibase.utils import open_media_file

_ANILIST_TAG = re.compile(r"\s*\[anilist[-=]([1-9]\d{0,9})\]$", re.I)


class InventoryReadError(OSError):
    """File identity could not be verified during inventory publication."""

    def __init__(self, path, reason):
        super().__init__(errno.EIO, reason, path)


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


def _source_for(conn, root, relative, group, title, provider_id, *, previous_source=None):
    row = conn.execute("""
        SELECT id FROM library_sources WHERE root = ? AND relative_path = ? AND group_key = ?
    """, (root, relative, group)).fetchone()
    if row:
        return row[0]
    series = None
    if previous_source:
        prior = conn.execute("""
            SELECT series_id FROM library_sources WHERE root = ? AND relative_path = ? AND group_key = ''
        """, (root, previous_source)).fetchone()
        series = prior[0] if prior else None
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
    parent = os.path.relpath(os.path.dirname(path), owner)
    named_season = named_season_number(parent.split(os.sep)[0], os.path.basename(owner))
    season = named_season if named_season is not None else identity.get("season")
    if season is None:
        match = re.search(r"(?i)(?:^|[/\\\\])(?:season|musim|s)[ ._-]*(\d+)(?=$|[/\\\\])", parent)
        if match:
            season = int(match[1])
    number = identity["number"]
    key = f"{season if season is not None else 'absolute'}:{number}"
    label = f"Season {season} · {identity['display_name']}" if season is not None else identity["display_name"]
    return key, label


def file_stat_key(info):
    return f"{info.st_dev}:{info.st_ino}:{info.st_size}"


def _file_evidence(root, relative, old):
    """Read bounded samples only for a new path or a changed stat signature."""
    path = os.path.join(root, relative)
    info = os.lstat(path)
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or os.path.normcase(os.path.realpath(path)) != os.path.normcase(os.path.normpath(path))):
        return None
    key = file_stat_key(info)
    signature = f"{info.st_mtime_ns}:{info.st_ctime_ns}"
    if old and old[1:3] == (key, signature) and old[3]:
        return key, signature, old[3], info.st_nlink
    digest = hashlib.sha256()
    window = 65536
    with open_media_file(root, relative) as video:
        opened = os.fstat(video.fileno())
        if not os.path.samestat(info, opened):
            return None
        for offset in sorted({0, max(0, (info.st_size - window) // 2), max(0, info.st_size - window)}):
            video.seek(offset)
            digest.update(video.read(window))
        after = os.fstat(video.fileno())
        if (after.st_size, after.st_mtime_ns, after.st_ctime_ns) != (
                info.st_size, info.st_mtime_ns, info.st_ctime_ns):
            return None
    return key, signature, digest.hexdigest(), info.st_nlink


def matches_indexed_file(root, relative, info, file_key, signature, sample):
    if file_stat_key(info) != file_key or signature.partition(":")[0] != str(info.st_mtime_ns):
        return False
    current_signature = f"{info.st_mtime_ns}:{info.st_ctime_ns}"
    # On Windows st_ctime may report creation time rather than change time.
    if os.name != "nt" and signature == current_signature:
        return True
    # Hardlink changes can change ctime without changing the video.
    if not sample:
        return False
    try:
        evidence = _file_evidence(root, relative, None)
    except OSError:
        return False
    return evidence is not None and evidence[:3] == (file_key, current_signature, sample)


def _same_path_file(conn, root, relative, evidence, current):
    """Resolve alternate library roots that address the same path on disk."""
    key, signature, sample, _ = evidence
    path = os.path.normcase(os.path.normpath(os.path.join(root, relative)))
    rows = conn.execute("""
        SELECT f.id, f.root, f.relative_path, f.signature,
               EXISTS (SELECT 1 FROM library_watch_progress w WHERE w.file_id = f.id)
               OR EXISTS (SELECT 1 FROM library_file_matches m WHERE m.file_id = f.id)
        FROM library_files f
        WHERE f.retired = 0 AND f.file_key = ? AND f.sample = ?
    """, (key, sample))
    aliases = []
    for file_id, old_root, old_relative, old_signature, has_state in rows:
        old_path = os.path.normcase(os.path.normpath(os.path.join(old_root, old_relative)))
        if old_path == path and old_signature and old_signature.partition(":")[0] == signature.partition(":")[0]:
            aliases.append((file_id, old_relative, has_state))
    if current and not any(alias[0] == current for alias in aliases):
        return None
    if len(aliases) == 1:
        return aliases[0][:2]
    # Repair duplicate IDs left by earlier scans only when one of the aliases
    # carries user data. If both carry data, leave each record intact.
    with_state = [alias for alias in aliases if alias[2]]
    if len(with_state) == 1:
        return with_state[0][:2]
    return None


def _moved_file(conn, root, relative, evidence, trusted_roots):
    key, signature, sample, links = evidence
    if links != 1 or key.split(":")[1] == "0":
        return None
    matches = conn.execute("""
        SELECT id, root, relative_path, signature FROM library_files
        WHERE retired = 0 AND file_key = ? AND sample = ?
    """, (key, sample)).fetchall()
    if len(matches) != 1:
        return None
    file_id, old_root, old_relative, old_signature = matches[0]
    if (old_root not in trusted_roots or (root, relative) == (old_root, old_relative)
            or not old_signature or signature.partition(":")[0] != old_signature.partition(":")[0]):
        return None
    old_path = os.path.join(old_root, old_relative)
    try:
        os.lstat(old_path)
    except FileNotFoundError:
        if os.path.isdir(old_root) and os.path.realpath(old_root) == old_root:
            return file_id, old_relative
    except OSError:
        pass
    return None


def _record_files(conn, root, owner, paths, source, trusted_roots):
    for path in paths:
        relative = os.path.relpath(path, root).replace(os.sep, "/")
        old = conn.execute("""
            SELECT id, file_key, signature, sample FROM library_files
            WHERE root = ? AND relative_path = ? AND retired = 0
        """, (root, relative)).fetchone()
        try:
            evidence = _file_evidence(root, relative, old)
        except OSError as error:
            raise InventoryReadError(path, str(error)) from error
        if evidence is None:
            raise InventoryReadError(path, "Video could not be verified or changed during the scan")
        file_key, signature, sample, _ = evidence
        if old and old[1] and (old[1], old[3]) != (file_key, sample):
            # A replacement at the old path must get its own watch state.
            conn.execute("UPDATE library_files SET retired = 1, available = 0 WHERE id = ?", (old[0],))
            old = None
        current = old[0] if old else None
        previous = _same_path_file(conn, root, relative, evidence, current)
        if previous is None and not current:
            previous = _moved_file(conn, root, relative, evidence, trusted_roots)
        file_id = previous[0] if previous else current
        if current and current != file_id:
            conn.execute("UPDATE library_files SET retired = 1, available = 0 WHERE id = ?", (current,))
        if previous and previous[1] != relative:
            # Keep old relative paths in the legacy matcher. If a different
            # video later uses the old name, that match becomes ambiguous.
            conn.execute("""
                INSERT OR IGNORE INTO library_previous_paths (file_id, relative_path) VALUES (?, ?)
            """, previous)
        key, label = _numbered_episode(path, owner)
        effective_source, effective_key, effective_label = source, key, label
        if file_id:
            manual = conn.execute("""
                SELECT series_id, episode_key, label FROM library_file_matches WHERE file_id = ?
            """, (file_id,)).fetchone()
            if manual:
                conn.execute("""
                    UPDATE library_file_matches
                    SET detected_source = ?, detected_episode = ?, detected_label = ? WHERE file_id = ?
                """, (source, key, label, file_id))
                effective_source = manual_source(conn, root, relative, manual[0])
                effective_key, effective_label = manual[1:]
        conn.execute("""
            INSERT INTO library_files (id, source_id, root, relative_path, episode_key, label,
                                       available, file_key, signature, sample)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET source_id = excluded.source_id, root = excluded.root,
                relative_path = excluded.relative_path, episode_key = excluded.episode_key,
                label = excluded.label, available = 1, file_key = excluded.file_key,
                signature = excluded.signature, sample = excluded.sample
        """, (file_id or uuid.uuid4().hex, effective_source, root, relative, effective_key, effective_label,
              file_key, signature, sample))


def manual_source(conn, root, relative, series_id):
    folder = relative.rpartition("/")[0] or "."
    group = f"manual:{series_id}"
    conn.execute("""
        INSERT INTO library_sources (id, series_id, root, relative_path, group_key)
        VALUES (?, ?, ?, ?, ?) ON CONFLICT(root, relative_path, group_key) DO NOTHING
    """, (uuid.uuid4().hex, series_id, root, folder, group))
    return conn.execute("""
        SELECT id FROM library_sources WHERE root = ? AND relative_path = ? AND group_key = ?
    """, (root, folder, group)).fetchone()[0]


def _owner_files(conn, root, owner, paths, container, trusted_roots):
    relative = os.path.relpath(owner, root).replace(os.sep, "/")
    title = os.path.basename(owner)
    tag = _ANILIST_TAG.search(title)
    if tag and title[:tag.start()].strip():
        source = _source_for(conn, root, relative, "", title[:tag.start()].strip(), int(tag[1]))
        _record_files(conn, root, owner, paths, source, trusted_roots)
        return

    child_folders = {os.path.relpath(path, owner).split(os.sep, 1)[0] for path in paths}
    named_folders = {name for name in child_folders if named_season_number(name, title) is not None}
    if named_folders and not container:
        first = sorted(name for name in named_folders if named_season_number(name, title) == 1)
        previous_source = f"{relative}/{first[0]}" if len(first) == 1 else None
        source = _source_for(conn, root, relative, "", title, None, previous_source=previous_source)
        _record_files(conn, root, owner, paths, source, trusted_roots)
        return

    groups, unresolved = group_candidates(paths)
    had_mixed_sources = conn.execute("""
        SELECT 1 FROM library_sources WHERE root = ? AND relative_path = ? AND group_key <> ''
        AND group_key <> 'manual:' || series_id
        LIMIT 1
    """, (root, relative)).fetchone()
    if container or len(groups) > 1 or had_mixed_sources:
        for key, entries in groups.items():
            source = _source_for(conn, root, relative, key, entries[0][1]["title"], None)
            _record_files(conn, root, owner, (path for path, _ in entries), source, trusted_roots)
        _record_files(conn, root, owner, unresolved, None, trusted_roots)
    else:
        source = _source_for(conn, root, relative, "", title, None)
        _record_files(conn, root, owner, paths, source, trusted_roots)


def update_inventory(conn, scanned_roots, *, branches=None, trusted_roots=None):
    """Publish a complete scan or replace only the availability of scanned branches."""
    if branches is None:
        conn.execute("UPDATE library_files SET available = 0 WHERE available = 1")
    else:
        for root, branch in branches:
            if branch:
                prefix = branch + "/"
                conn.execute("""
                    UPDATE library_files SET available = 0 WHERE root = ? AND retired = 0 AND available = 1
                    AND relative_path >= ? AND relative_path < ?
                """, (root, prefix, branch + "0"))
            else:
                conn.execute("""
                    UPDATE library_files SET available = 0 WHERE root = ? AND available = 1
                    AND instr(relative_path, '/') = 0
                """, (root,))
    trusted_roots = trusted_roots if trusted_roots is not None else {root for root, _ in scanned_roots}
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
                _owner_files(conn, root, owner, new_paths, owner in containers or owner == root, trusted_roots)


def is_mixed_source(conn, path):
    target = os.path.normcase(os.path.normpath(path))
    rows = conn.execute("""
        SELECT DISTINCT l.root, l.relative_path FROM library_sources l WHERE l.group_key <> ''
        AND (l.group_key <> 'manual:' || l.series_id OR EXISTS (
            SELECT 1 FROM library_files f WHERE f.source_id = l.id AND f.available = 1
        ))
    """)
    for root, relative in rows:
        source = os.path.normcase(os.path.normpath(os.path.join(root, relative)))
        try:
            if os.path.commonpath((target, source)) == target:
                return True
        except ValueError:
            continue
    return False
