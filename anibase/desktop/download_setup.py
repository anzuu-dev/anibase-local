"""Validate Automatic Downloads storage before configuring either managed service."""

import os
import shutil
from pathlib import Path


class DownloadPathError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _directory(value, name):
    if not isinstance(value, str) or not value.strip():
        raise DownloadPathError("invalid_path", f"{name} must be an absolute directory path.")
    try:
        path = Path(value.strip()).expanduser()
        if not path.is_absolute():
            raise DownloadPathError("invalid_path", f"{name} must be an absolute directory path.")
        path = path.resolve(strict=True)
        if not path.is_dir() or not os.access(path, os.W_OK | os.X_OK):
            raise DownloadPathError("folder_unavailable", f"{name} must be an accessible, writable directory.")
        return path
    except (OSError, RuntimeError) as error:
        raise DownloadPathError("folder_unavailable", f"{name} could not be opened.") from error
    except ValueError as error:
        raise DownloadPathError("invalid_path", f"{name} is not a valid directory path.") from error


def _overlaps(first, second):
    return first.is_relative_to(second) or second.is_relative_to(first)


def inspect_download_paths(settings: dict, library_path, working_path) -> dict:
    """Check normalized settings and disk capacity without creating or moving files."""
    library = _directory(library_path, "The anime library folder")
    work = _directory(working_path, "The download working folder")
    try:
        roots = {Path(value).resolve() for value in settings.get("library_paths", ())}
        if library not in roots:
            raise DownloadPathError("library_not_configured", "Select a folder from your AniBase anime library.")
        if any(_overlaps(work, root) for root in roots):
            raise DownloadPathError("folder_overlap", "The download working folder overlaps an anime library folder.")
        if any(_overlaps(library, root) for root in roots - {library}):
            raise DownloadPathError("folder_overlap", "The selected anime library folder overlaps another library root.")

        for setting, label in (("movie_path", "Movie"), ("auto_import_downloads_path", "Auto Import source")):
            value = settings.get(setting)
            if isinstance(value, str) and value.strip():
                protected = Path(value).expanduser().resolve()
                if _overlaps(library, protected) or _overlaps(work, protected):
                    raise DownloadPathError("folder_overlap", f"The selected folders overlap the {label} folder.")

        library_free = shutil.disk_usage(library).free
        working_free = shutil.disk_usage(work).free
        same_volume = library.stat().st_dev == work.stat().st_dev
    except (OSError, RuntimeError, ValueError) as error:
        raise DownloadPathError("folder_unavailable", "The selected storage could not be inspected.") from error
    if min(library_free, working_free) <= 0:
        raise DownloadPathError("disk_full", "Free space is required in both selected folders.")
    return {
        "library_path": str(library),
        "working_path": str(work),
        "library_free_bytes": library_free,
        "working_free_bytes": working_free,
        "same_volume": same_volume,
    }
