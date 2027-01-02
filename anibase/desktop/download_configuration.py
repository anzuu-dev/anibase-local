"""Persist and reconcile the opt-in configuration for AniBase."""

import json
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TypedDict
from urllib.parse import urlsplit

from anibase import constants
from anibase.background import start_background_job
from anibase.desktop import companions, episode_sources, rss_bridge, rss_sources
from anibase.desktop.download_setup import (
    DownloadPathError,
    inspect_download_paths,
    plan_download_paths,
    validate_download_layout,
)
from anibase.integrations.qbittorrent import (
    CATEGORY,
    USERNAME,
    QBittorrentSetupError,
    configure_qbittorrent,
)
from anibase.integrations.sonarr import (
    RELEASE_PROFILE_REVISION,
    SonarrDiagnosticError,
    configure_sonarr,
    probe_sonarr,
    suspend_legacy_rss,
    update_release_profile,
)
from anibase.settings import get_settings_library_paths, load_settings
from anibase.utils import (
    app_log,
    atomic_write_json_file,
    get_user_data_dir,
    is_resolved_path_inside,
    is_shutdown_requested,
    validate_external_provider_url,
    wait_for_shutdown,
)

_STATE_FILE = "subscription-setup.json"
_GROUP = "downloads-setup"
_LOCK = threading.Lock()
_STATE: dict[str, str | bool] = {"state": "idle", "message": ""}
_RESUME_ATTEMPTED = False
_SUBSCRIPTION_ACTIVE = False
_SUBSCRIPTION_GENERATION = 0
_SUBSCRIPTION_READS = threading.BoundedSemaphore(4)


class _ConfigurationBase(TypedDict):
    schema: int
    options: dict[str, str]
    revision: int
    configured: bool
    resources: dict[str, int | bool]


class _PreparedConfiguration(_ConfigurationBase, total=False):
    matched_rss: bool
    release_profile_revision: int


class DownloadConfigurationError(Exception):
    pass


class SubscriptionReadBusy(DownloadConfigurationError):
    """A read could not obtain a current snapshot."""


def _read_state(profile):
    try:
        data = json.loads((profile / _STATE_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (ValueError, OSError) as error:
        raise DownloadConfigurationError("Could not read the saved Automatic Downloads configuration.") from error
    if (not isinstance(data, dict) or data.get("schema") != 1 or not isinstance(data.get("options"), dict)
            or not isinstance(data.get("resources", {}), dict)):
        raise DownloadConfigurationError("Could not read the saved Automatic Downloads configuration.")
    return data


def _write_state(profile, data):
    atomic_write_json_file(str(profile / _STATE_FILE), data, "Automatic Downloads setup", private=True)


def _working_folder_locked(saved):
    return bool(saved.get("configured") or saved.get("resources", {}).get("working_folder"))


def _setup_paths(profile, settings, options, saved):
    from anibase.desktop import subscriptions

    previous = saved.get("options", {})
    folders = plan_download_paths(settings, options, previous)
    if _working_folder_locked(saved) and previous.get("working_path") != folders["working_path"]:
        raise DownloadPathError("folder_locked", "Reconnect the original working folder to keep your downloads.")
    # A new Sonarr root only affects new series. Existing series retain their
    # absolute paths, even when the services are paused.
    library = Path(folders["library_path"])
    if previous.get("library_path") != str(library):
        try:
            links = subscriptions._read(profile)
        except subscriptions.SubscriptionError as error:
            raise DownloadPathError("subscription_storage_error", str(error)) from error
        if any(link["phase"] != "inactive" and not subscriptions.valid_destination(link, library) for link in links):
            raise DownloadPathError(
                "library_in_use",
                "Keep the original library folder or unsubscribe from its series before switching folders.",
            )
    return folders


def preflight_setup(settings, options):
    profile = companions.profile_path(get_user_data_dir())
    return _setup_paths(profile, settings, options, _read_state(profile))


def configuration_status():
    """Return progress and saved user inputs, excluding provider credentials."""
    with _LOCK:
        progress = dict(_STATE)
    profile = companions.profile_path(get_user_data_dir())
    try:
        saved = _read_state(profile)
        enabled = (profile / "enabled.json").is_file()
    except DownloadConfigurationError as error:
        return {"state": "error", "message": str(error), "enabled": False, "options": {}}
    running = companions.companions_running()
    state = progress["state"]
    if state not in ("setting_up", "pausing", "error"):
        if not enabled:
            state = "paused" if saved else "idle"
        elif saved.get("configured") and running:
            state = "configured"
        elif saved.get("configured"):
            state = "starting"
        else:
            state = "incomplete"
    options = saved.get("options", {})
    inputs = {key: options[key] for key in ("library_path", "working_path") if isinstance(options.get(key), str)}
    if custom := rss_sources.custom_url(options):
        inputs["rss_url"] = custom
    rss = rss_sources.describe(options)
    if rss["unavailable"] and state not in ("setting_up", "pausing"):
        state = "error"
        progress["message"] = "The saved RSS source is unavailable. Choose another source."
    return {
        "state": state, "message": progress["message"], "enabled": enabled,
        "notice_accepted": companions.notice_accepted(profile),
        "working_locked": _working_folder_locked(saved),
        "storage_error": progress.get("storage_error", False),
        "options": inputs, "rss": rss,
    }


def auto_import_conflicts(downloads_path):
    """Keep Auto Import out of the managed working tree, even while paused."""
    try:
        saved = _read_state(companions.profile_path(get_user_data_dir()))
    except DownloadConfigurationError:
        return True
    return _overlaps_working_folder(saved.get("options", {}).get("working_path"), downloads_path)


def _overlaps_working_folder(work, path):
    return (isinstance(work, str) and isinstance(path, str) and
            (is_resolved_path_inside(work, path) or is_resolved_path_inside(path, work)))


def validate_settings_storage(settings):
    """Protect managed folders when Preferences are changed or restored."""
    profile = companions.profile_path(get_user_data_dir())
    saved = _read_state(profile)
    if not saved:
        return
    options = saved["options"]
    library_path = options.get("library_path") if (profile / "enabled.json").is_file() else None
    work_path = options.get("working_path")
    library = work = None
    try:
        if isinstance(library_path, str) and library_path.strip():
            library = Path(library_path.strip()).expanduser().resolve()
        if isinstance(work_path, str) and work_path.strip():
            work = Path(work_path.strip()).expanduser().resolve()
        validate_download_layout({**settings, "library_paths": get_settings_library_paths(settings)}, library, work)
    except DownloadPathError as error:
        if error.code == "library_not_configured":
            raise DownloadConfigurationError("Pause Automatic Downloads before removing its library folder.") from error
        if library is None and error.code == "folder_overlap":
            raise DownloadConfigurationError(
                "The Automatic Downloads working folder must stay separate from Library, Movies, and Auto Import."
            ) from error
        raise DownloadConfigurationError(str(error)) from error
    except (OSError, RuntimeError, ValueError) as error:
        raise DownloadConfigurationError("The selected storage could not be inspected.") from error


def validate_saved_storage(profile):
    saved = _read_state(profile)
    if saved:
        options = saved["options"]
        if rss_sources.describe(options)["unavailable"]:
            raise companions.CompanionSetupError("The saved RSS source is unavailable. Choose another source.")
        try:
            inspect_download_paths(load_settings(), options.get("library_path"), options.get("working_path"))
        except DownloadPathError as error:
            raise companions.CompanionSetupError(str(error)) from error
        return options


def legacy_rss_needs_guard(profile):
    return (profile / "sonarr" / "sonarr.db").is_file() and not _read_state(profile).get("matched_rss")


def guard_legacy_rss(profile, port, key):
    try:
        deadline = time.monotonic() + 25
        _wait_for_sonarr(port, key, profile, min(deadline, time.monotonic() + 20))
        options = {}
        if source := episode_sources.configured(profile.parent):
            resources = _read_state(profile.parent).get("resources", {})
            options = {"episode_source": source, "episode_indexer_id": resources.get("episode_indexer_id"),
                       "client_id": resources.get("download_client_id")}
        suspend_legacy_rss(port, key, profile, deadline, **options)
    except (DownloadConfigurationError, SonarrDiagnosticError) as error:
        message = "Could not suspend the previous RSS source. Retry Automatic Downloads setup."
        _set_progress("error", message)
        raise companions.CompanionSetupError(message) from error


def _set_progress(state, message="", *, storage_error=False):
    with _LOCK:
        _STATE.update(state=state, message=message, storage_error=storage_error)


def _enqueue(job, args, state):
    global _SUBSCRIPTION_GENERATION
    with _LOCK:
        if _SUBSCRIPTION_ACTIVE or _STATE["state"] in ("setting_up", "pausing"):
            return False
        previous = dict(_STATE)
        _STATE.update(state=state, message="", storage_error=False)
        if not start_background_job(_GROUP, "configuration", 1, job, *args, run_if_stopping=True):
            _STATE.update(previous)
            return False
        _SUBSCRIPTION_GENERATION += 1
        return True


def request_setup(options):
    # Reject an explicit switch before starting a network check or disabling
    # subscription controls. The worker checks again under the settings lock.
    if library := options.get("library_path"):
        profile = companions.profile_path(get_user_data_dir())
        saved = _read_state(profile)
        if saved and saved["options"].get("library_path") != library:
            _setup_paths(profile, load_settings(), options, saved)
    return _enqueue(_configure, (options,), "setting_up")


def request_pause():
    return _enqueue(_pause, (), "pausing")


def _subscription_connection():
    profile = companions.profile_path(get_user_data_dir())
    saved = _read_state(profile)
    if not saved.get("configured") or not (profile / "enabled.json").is_file():
        raise DownloadConfigurationError("Enable Automatic Downloads in Settings first.")
    try:
        sonarr_path, port, api_key = companions.sonarr_connection()
    except (OSError, RuntimeError, ValueError) as error:
        raise DownloadConfigurationError("The managed Sonarr service is unavailable. Check Settings.") from error
    return profile, saved, (port, api_key, sonarr_path)


@contextmanager
def subscription_read():
    """Bound concurrent reads and discard results that overlap a profile change."""
    if not _SUBSCRIPTION_READS.acquire(blocking=False):
        raise SubscriptionReadBusy("Automatic Downloads is already checking several requests. Try again shortly.")
    try:
        with _LOCK:
            if _SUBSCRIPTION_ACTIVE or _STATE["state"] in ("setting_up", "pausing"):
                raise SubscriptionReadBusy("A download setting or subscription is changing. Check again shortly.")
            generation = _SUBSCRIPTION_GENERATION
        yield _subscription_connection()
        with _LOCK:
            if generation != _SUBSCRIPTION_GENERATION:
                raise SubscriptionReadBusy("Automatic Downloads changed during this check. Try again shortly.")
    finally:
        _SUBSCRIPTION_READS.release()


@contextmanager
def subscription_operation():
    """Keep configuration and series mutations from using the same profile concurrently."""
    global _SUBSCRIPTION_ACTIVE, _SUBSCRIPTION_GENERATION
    with _LOCK:
        if _SUBSCRIPTION_ACTIVE or _STATE["state"] in ("setting_up", "pausing"):
            raise DownloadConfigurationError("Automatic Downloads is busy. Try again shortly.")
        _SUBSCRIPTION_ACTIVE = True
        _SUBSCRIPTION_GENERATION += 1
    try:
        yield _subscription_connection()
    finally:
        with _LOCK:
            _SUBSCRIPTION_ACTIVE = False


def resume_pending_setup(profile):
    global _RESUME_ATTEMPTED
    with _LOCK:
        if _RESUME_ATTEMPTED or _STATE["state"] != "idle":
            return
    try:
        saved = _read_state(profile)
    except DownloadConfigurationError:
        return
    needs_bridge = rss_bridge.source_for(saved.get("options", {})) and not saved.get("matched_rss")
    if saved and (needs_bridge or not saved.get("configured")
                  or saved.get("release_profile_revision") != RELEASE_PROFILE_REVISION):
        with _LOCK:
            if _RESUME_ATTEMPTED:
                return
            _RESUME_ATTEMPTED = True
        queued = (_enqueue(_upgrade_release_profile, (profile,), "setting_up") if saved.get("configured") and not needs_bridge
                  else request_setup(saved["options"]))
        if not queued:
            with _LOCK:
                _RESUME_ATTEMPTED = False


def _upgrade_release_profile(profile):
    try:
        _set_progress("setting_up", "Updating the Sonarr subtitle preferences…")
        saved = _read_state(profile)
        if saved.get("release_profile_revision") != RELEASE_PROFILE_REVISION:
            identifier = saved.get("resources", {}).get("quality_profile_id")
            if type(identifier) is not int or identifier <= 0:
                raise DownloadConfigurationError("The saved Sonarr quality profile is missing. Retry setup in Settings.")
            sonarr_profile, port, key = companions.sonarr_connection()
            deadline = time.monotonic() + 35
            _wait_for_sonarr(port, key, sonarr_profile, min(deadline, time.monotonic() + 20))
            update_release_profile(port, key, sonarr_profile, identifier, deadline)
            saved["release_profile_revision"] = RELEASE_PROFILE_REVISION
            _write_state(profile, saved)
        _set_progress("configured")
    except (DownloadConfigurationError, SonarrDiagnosticError) as error:
        _set_progress("error", str(error))
    except Exception:
        app_log("Could not update the managed Sonarr release profile.", "WARN")
        _set_progress("error", "Could not update the Sonarr subtitle preferences. Retry setup in Settings.")


def _verified_feed(value):
    if isinstance(value, str) and len(value) <= 2048:
        value = value.strip()
        try:
            url = urlsplit(value)
            if url.port == 0 or "\\" in value or any(c.isspace() for c in value):
                url = None
        except ValueError:
            url = None
        if (url and url.scheme == "https" and not url.fragment and url.username is None
                and url.password is None and validate_external_provider_url(value, resolve_dns=False)[0]):
            valid, clean, _ = validate_external_provider_url(value)
            if not valid and not wait_for_shutdown(1):
                valid, clean, _ = validate_external_provider_url(value)
            if valid:
                return clean
    raise DownloadConfigurationError("Enter a public HTTPS torrent RSS feed without embedded credentials.")


def _next_source(candidates):
    for candidate in candidates:
        if is_shutdown_requested():
            raise DownloadConfigurationError("Automatic Downloads setup was interrupted.")
        try:
            url = _verified_feed(candidate.url)
        except DownloadConfigurationError:
            if candidate.key == rss_sources.CUSTOM:
                raise
            continue
        return rss_sources.Source(candidate.key, candidate.label, url)
    raise rss_sources.SourceError("No selected RSS source is available. Check your connection or use Custom RSS.")


def _prepare_work_tree(work):
    for name in ("complete", "incomplete"):
        folder = work / name
        folder.mkdir(exist_ok=True)
        if not folder.is_dir() or folder.resolve() != folder:
            raise DownloadPathError("folder_overlap", "Choose a working folder without redirected download subfolders.")


def _wait_for_sonarr(port, key, profile, deadline):
    while not is_shutdown_requested() and time.monotonic() < deadline:
        try:
            probe_sonarr(port, key, profile)
            return
        except SonarrDiagnosticError as error:
            if error.code not in ("sonarr_unreachable", "sonarr_api_error"):
                raise
        if wait_for_shutdown(0.5):
            break
    raise DownloadConfigurationError("The managed Sonarr service did not become ready.")


def _prepare_configuration(profile, options, source):
    with constants.SETTINGS_LOCK:
        saved = _read_state(profile)
        folders = _setup_paths(profile, load_settings(), options, saved)
        desired = {
            "library_path": folders["library_path"], "working_path": folders["working_path"],
            **rss_sources.saved_options(source, options, saved.get("options", {})),
        }
        revision = saved.get("revision", 0)
        if not isinstance(revision, int):
            raise DownloadConfigurationError("Could not read the saved Automatic Downloads revision.")
        resources: dict[str, int | bool] = {"working_folder": True} if _working_folder_locked(saved) else {}
        state = _PreparedConfiguration(
            schema=1, options=desired, revision=revision + int(saved.get("options") != desired),
            configured=False, resources=resources,
        )
        work = Path(folders["working_path"])
        try:
            if folders["create_working_folder"]:
                work.mkdir(mode=0o700)
            if work.resolve(strict=True) != work:
                raise DownloadPathError("folder_unavailable", "The working folder changed. Check Download location.")
            _prepare_work_tree(work)
        except (OSError, RuntimeError) as error:
            raise DownloadPathError("folder_unavailable", "Could not prepare the working folder. Check Download location.") from error
        _write_state(profile, state)
    return folders, work, state


def _configure(options):
    legacy_direct_rss = False
    try:
        _set_progress("setting_up", "Checking your folders and RSS feed…")
        profile = companions.claim_setup_profile()
        if profile is None:
            raise DownloadConfigurationError("The Automatic Downloads tools are missing. Reinstall AniBase.")
        previous = _read_state(profile)
        was_enabled = (profile / "enabled.json").is_file()
        old_options = previous.get("options", {})
        legacy_direct_rss = bool(previous.get("configured") and not previous.get("matched_rss")
                                 and rss_bridge.source_for(old_options))
        candidates = iter(rss_sources.candidates(options, old_options))

        source = _next_source(candidates)
        folders, work, state = _prepare_configuration(profile, options, source)
        if is_shutdown_requested() or not companions.activate(legal_notice_accepted=True):
            raise DownloadConfigurationError("Could not start the managed download services.")
        sonarr_profile, sonarr_port, key, qbit_port, password = companions.setup_connection()
        deadline = time.monotonic() + 60
        _set_progress("setting_up", "Starting the download services…")
        _wait_for_sonarr(sonarr_port, key, sonarr_profile, min(deadline, time.monotonic() + 20))
        configure_qbittorrent(qbit_port, password, work, deadline)
        state["resources"]["working_folder"] = True
        _write_state(profile, state)
        _set_progress("setting_up", "Testing your RSS feed…")

        def record_progress(name, identifier):
            state["resources"][name] = identifier
            _write_state(profile, state)

        def fallback():
            alternate = _next_source(candidates)
            _set_progress("setting_up", f"Testing {alternate.label}…")
            state["options"].update(rss_sources.saved_options(alternate, options, old_options))
            state["revision"] = previous.get("revision", 0) + int(state["options"] != old_options)
            _write_state(profile, state)
            return rss_bridge.ensure(profile, sonarr_port, key, alternate)

        url = rss_bridge.ensure(profile, sonarr_port, key, source)
        episode_source = episode_sources.configured(profile)
        try:
            configure_sonarr(
                sonarr_port, key, sonarr_profile, folders, url, qbit_port, USERNAME,
                password, CATEGORY, deadline, record_progress,
                next_feed=fallback if options.get("rss_source") == rss_sources.AUTO else None,
                **({"episode_source": episode_source} if episode_source else {}),
            )
        except (SonarrDiagnosticError, rss_sources.SourceError) as error:
            # Restore only on a definitive feed rejection, never an uncertain write.
            rejected = isinstance(error, rss_sources.SourceError) or error.code == "sonarr_rss_rejected"
            if (rejected and previous.get("configured")
                    and all(old_options.get(k) == folders[k] for k in ("library_path", "working_path"))):
                if not legacy_direct_rss and (not was_enabled or rss_sources.describe(old_options)["unavailable"]):
                    companions.deactivate()
                _write_state(profile, previous)
                if legacy_direct_rss:
                    _set_progress("error", "Downloads were paused. Choose a compatible RSS feed and retry setup.")
                else:
                    _set_progress("idle", "The RSS source was rejected. Your previous configuration was kept.")
                return
            raise
        if is_shutdown_requested() or not companions.companions_running():
            raise DownloadConfigurationError("Setup was interrupted. Start the managed services and retry.")
        state["matched_rss"] = True
        state["configured"] = True
        state["release_profile_revision"] = RELEASE_PROFILE_REVISION
        _write_state(profile, state)
        legacy_direct_rss = False
        _set_progress("configured")
    except DownloadPathError as error:
        # A rejected folder switch must leave the saved subscriptions manageable.
        progress_state = "idle" if error.code == "library_in_use" else "error"
        _set_progress(progress_state, str(error), storage_error=True)
    except (rss_sources.SourceError, DownloadConfigurationError, companions.CompanionSetupError,
            QBittorrentSetupError, SonarrDiagnosticError) as error:
        _set_progress("error", str(error))
    except Exception:
        app_log("Automatic Downloads setup failed while preparing the managed profile.", "WARN")
        _set_progress("error", "Could not apply Automatic Downloads settings. Check the managed services and retry.")
    finally:
        if legacy_direct_rss:
            # Do not leave an old direct indexer running after an incomplete upgrade.
            companions.deactivate()


def _pause():
    try:
        companions.deactivate()
        _set_progress("paused")
    except (OSError, RuntimeError):
        _set_progress("error", "Could not pause the managed download services. Try again.")
