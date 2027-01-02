"""Verify local episode storage without treating an offline volume as empty."""

import os
import stat
from pathlib import Path

from anibase import constants, library_folders
from anibase.scanner import is_likely_unmounted_mountpoint


def volume_key(root):
    try:
        root = Path(root)
        if root.resolve(strict=True) == root and library_folders.usable_directory(root, strict=True):
            with os.scandir(root) as entries:
                if next(entries, None) is None and is_likely_unmounted_mountpoint(root):
                    return None
            info = root.stat()
            return f"{info.st_dev}:{info.st_ino}"
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def episode_file(root: Path, folder: Path, relative: Path, expected_volume=None):
    """Return present, absent, or unavailable, with current stat on presence."""
    marker = volume_key(root)
    if not marker or (expected_volume and marker != expected_volume) or root not in folder.parents:
        return "unavailable", None
    if relative.anchor or not relative.parts or ".." in relative.parts:
        return "unavailable", None
    if relative.suffix.lower() not in constants.VIDEO_EXTENSIONS:
        return "unavailable", None
    path = folder / relative
    parts = path.relative_to(root).parts
    if any(library_folders.ignored(part) for part in parts):
        return "unavailable", None
    try:
        # Require an existing series directory as proof this is the mounted
        # library. A replacement mount can leave the root path itself intact.
        for depth in range(1, len(parts)):
            directory = (root / Path(*parts[:depth])).lstat()
            if (not stat.S_ISDIR(directory.st_mode)
                    or getattr(directory, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                return "unavailable", None
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or not info.st_size
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            return "unavailable", None
        return ("present", info) if volume_key(root) == marker else ("unavailable", None)
    except FileNotFoundError:
        if volume_key(root) == marker and library_folders.usable_directory(folder):
            return "absent", None
    except (OSError, RuntimeError, ValueError):
        pass
    return "unavailable", None
