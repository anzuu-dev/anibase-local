"""Validate Automatic Downloads storage before configuring either managed service."""

import os
import shutil
from pathlib import Path

from anibase.settings import get_settings_library_paths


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


def plan_download_paths(settings, options, previous):
    """Apply setup defaults only. Startup and subscription checks require real saved paths."""
    roots = get_settings_library_paths(settings)
    library = options.get("library_path") or previous.get("library_path")
    if not library:
        if len(roots) != 1:
            message = "Choose a library folder." if roots else "Add an anime library folder in Settings first."
            raise DownloadPathError("library_required", message)
        library = roots[0]
    work = options.get("working_path") or previous.get("working_path")
    return inspect_download_paths({**settings, "library_paths": roots}, library, work, automatic=not work)


def validate_download_layout(settings, library, work):
    """Check overlaps for resolved paths, including drives that are temporarily offline."""
    roots = {Path(value).resolve() for value in settings.get("library_paths", ())}
    if library is not None:
        if library not in roots:
            raise DownloadPathError("library_not_configured", "Select a folder from your AniBase anime library.")
        if any(_overlaps(library, root) for root in roots - {library}):
            raise DownloadPathError("folder_overlap", "The selected anime library folder overlaps another library root.")
    if work is not None and any(_overlaps(work, root) for root in roots):
        raise DownloadPathError("folder_overlap", "The download working folder overlaps an anime library folder.")

    for setting, label in (("movie_path", "Movie"), ("auto_import_downloads_path", "Auto Import source")):
        value = settings.get(setting)
        if isinstance(value, str) and value.strip():
            protected = Path(value.strip()).expanduser().resolve()
            if any(_overlaps(path, protected) for path in (library, work) if path is not None):
                raise DownloadPathError("folder_overlap", f"The selected folders overlap the {label} folder.")


def inspect_download_paths(settings: dict, library_path, working_path, *, automatic=False) -> dict:
    """Check normalized settings and disk capacity without creating or moving files."""
    library = _directory(library_path, "The anime library folder")
    work = library.parent / "AniBase Downloads" if automatic else _directory(working_path, "The download working folder")
    try:
        validate_download_layout(settings, library, work)
        storage = work.parent if automatic else work
        same_volume = library.stat().st_dev == storage.stat().st_dev
        if automatic:
            if os.path.lexists(work):
                raise DownloadPathError("folder_taken", "AniBase Downloads already exists. Choose a working folder under Download location.")
            if not same_volume or not os.access(storage, os.W_OK | os.X_OK):
                raise DownloadPathError("folder_unavailable", "Choose a writable working folder under Download location.")
        library_free = shutil.disk_usage(library).free
        working_free = shutil.disk_usage(storage).free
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
        "create_working_folder": automatic,
    }
