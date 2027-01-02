"""Discover series by video ownership, independent of genre or year labels."""

import os
import re
import stat
import time

from anibase import constants
from anibase.utils import is_shutdown_requested

_IGNORED = {"_unmatched downloads", "@eadir", "$recycle.bin", "system volume information",
            "lost+found", "trailers", "samples", "extras", "featurettes"}
# Some seasons have their own title on disk. Scope each alias to its series
# folder so a standalone sequel still has its own catalog entry.
_NAMED_SEASONS = {"clannad": {"clannad": 1, "clannad after story": 2}}
_GROUP = re.compile(
    r"(?:s(?:eason)?|musim|cour|part|disc|disk)[ ._-]*[0-9]{1,3}"
    r"|[0-9]{1,3}(?:st|nd|rd|th)[ ._-]+season|第[0-9]{1,3}期"
    r"|specials?|ova|oad|ona|ncop|nced|sp|(?:480|720|1080|1440|2160)p",
    re.I,
)


def ignored(name):
    return name.startswith(".") or name.casefold() in _IGNORED


def named_seasons(parent):
    return _NAMED_SEASONS.get(parent.casefold(), {})


def named_season_number(name, parent):
    return named_seasons(parent).get(name.casefold())


def episode_group(name, parent):
    """A numeric directory alone may be a title such as 86, never assume a season."""
    if _GROUP.fullmatch(name.strip()) or named_season_number(name, parent) is not None:
        return True
    if (name.casefold().startswith(parent.casefold()) and len(name) > len(parent)
            and name[len(parent)] in " ._-"):
        name = name[len(parent):].lstrip(" ._-")
    return bool(_GROUP.fullmatch(name.strip()))


def owner_index(parts):
    """Locate the title in a library-relative directory path, excluding the filename."""
    index = len(parts) - 1
    while index > 0 and episode_group(parts[index], parts[index - 1]):
        index -= 1
    return index


def metadata_season(group):
    for part in (group or "").replace("\\", "/").split("/"):
        if not re.fullmatch(r"(?:480|720|1080|1440|2160)p", part, re.I):
            return part
    return ""


def _linked(path):
    # Junctions are reparse points even on Python versions without isjunction().
    return os.path.islink(path) or (
        os.name == "nt" and os.lstat(path).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def usable_directory(path, *, strict=False):
    if ignored(os.path.basename(path)):
        return False
    try:
        info = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        if strict:
            raise
        return False
    return (stat.S_ISDIR(info.st_mode)
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def video_files(folder, names):
    for name in names:
        if name.startswith(".") or not name.lower().endswith(constants.VIDEO_EXTENSIONS):
            continue
        path = os.path.join(folder, name)
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            continue
        if (stat.S_ISREG(info.st_mode)
                and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            yield name


def season_sort_key(name, *, title=""):
    label = metadata_season(name) or name
    numbers = re.findall(r"\d+", label)
    number = named_season_number(label, title)
    if number is None:
        number = int(numbers[-1]) if numbers else 10000
    return number, name.casefold()


def episode_groups(path):
    """Return playable subfolders and whether the title also has loose episodes."""
    entries = os.listdir(path)
    groups = []
    title = os.path.basename(path)
    pending = [(path, title, entries)]
    while pending:
        parent, parent_name, children = pending.pop()
        for name in children:
            folder = os.path.join(parent, name)
            if not episode_group(name, parent_name) or not usable_directory(folder):
                continue
            nested = os.listdir(folder)
            if any(video_files(folder, nested)):
                groups.append(os.path.relpath(folder, path).replace(os.sep, "/"))
            pending.append((folder, name, nested))
    return sorted(groups, key=lambda name: season_sort_key(name, title=title)), any(video_files(path, entries))


def discover_branch(branch, movie_path, errors, *, deadline=None, inventory=None):
    """Scan once. Prefer distinct child titles over loose files in their container."""
    branch = os.path.normpath(branch)

    def record_error(error):
        errors.append({"path": error.filename or branch, "reason": str(error)})

    counts = {}
    containers = set()
    try:
        if os.path.normcase(branch) == movie_path or not usable_directory(branch, strict=True):
            return {}
        for folder, dirs, files in os.walk(branch, onerror=record_error, followlinks=False):
            if is_shutdown_requested():
                break
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError("Folder preview time limit reached")
            dirs[:] = sorted(
                child for child in dirs
                if not ignored(child) and os.path.normcase(os.path.join(folder, child)) != movie_path
                and not _linked(os.path.join(folder, child))
            )
            videos = list(video_files(folder, files))
            count = len(videos)
            if not count:
                continue
            parts = os.path.relpath(folder, os.path.dirname(branch)).split(os.sep)
            owner = os.path.join(os.path.dirname(branch), *parts[:owner_index(parts) + 1])
            if inventory is not None:
                inventory.setdefault(owner, []).extend(os.path.join(folder, name) for name in videos)
            counts[owner] = counts.get(owner, 0) + count
            while owner != branch:
                owner = os.path.dirname(owner)
                if owner in containers:
                    break
                containers.add(owner)
    except (OSError, RecursionError) as error:
        record_error(error if isinstance(error, OSError) else OSError("Too many nested folders"))
    return {path: count for path, count in counts.items() if path not in containers}


def safe_to_delete(path):
    """Reject unrecognized subtrees, including new ones created after the last scan."""
    from anibase.library_candidates import group_candidates

    try:
        if not usable_directory(path) or os.path.ismount(path):
            return False
        title = os.path.basename(path)
        for name in os.listdir(path):
            child = os.path.join(path, name)
            if _linked(child):
                return False
            if os.path.isdir(child):
                if named_season_number(name, title) is not None or not episode_group(name, title) or os.path.ismount(child):
                    return False
                with os.scandir(child) as entries:
                    if any(not entry.is_file(follow_symlinks=False) for entry in entries):
                        return False
        groups, direct = episode_groups(path)
        videos = list(video_files(path, os.listdir(path))) if direct else []
        for group in groups:
            folder = os.path.join(path, group)
            videos.extend(video_files(folder, os.listdir(folder)))
        titles, _ = group_candidates(videos)
        if len(titles) > 1:
            return False
        return bool(groups or direct)
    except OSError:
        return False
