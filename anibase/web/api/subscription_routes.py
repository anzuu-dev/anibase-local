"""Host-only setup diagnostics for Automatic Downloads."""

import re
import sqlite3

from flask import jsonify, request, url_for
from itsdangerous import BadData
from werkzeug.exceptions import NotFound

from anibase.desktop import (
    episode_download_store,
    episode_downloads,
    rss_sources,
    subscription_episodes,
    subscriptions,
)
from anibase.desktop.companions import companion_bundle, sonarr_status
from anibase.desktop.download_configuration import (
    DownloadConfigurationError,
    SubscriptionReadBusy,
    configuration_status,
    preflight_setup,
    request_pause,
    request_setup,
)
from anibase.desktop.download_setup import DownloadPathError
from anibase.integrations.sonarr import SonarrDiagnosticError
from anibase.settings import get_settings_library_paths, load_settings
from anibase.web.helpers import (
    get_json_body,
    host_only,
    json_error,
    require_action_token,
)
from anibase.web.indexed_media import indexed_anime_path
from anibase.web.subscription_detail import (
    read_choice,
    read_detail,
    read_episode_context,
    read_episode_preview,
    read_saved_subscription,
    read_source_cursor,
    sign_choice,
    sign_episode_context,
    sign_episode_preview,
    sign_saved_subscription,
    sign_source_cursor,
)


@host_only
@require_action_token
def api_subscription_status():
    body, error_response = get_json_body()
    if body is None:
        return error_response
    if "detail" in body or "subscription" in body:
        return _detail_operation("status", body)
    bundle_error = _require_companion_bundle()
    if bundle_error:
        return bundle_error
    setup = configuration_status()
    if setup["state"] in ("setting_up", "pausing"):
        sonarr = {"state": "checking"}
    else:
        sonarr = sonarr_status(check_rss=setup["state"] == "configured")
    return jsonify(ok=True, sonarr=sonarr, setup=setup)


@host_only
@require_action_token
def api_subscription_list():
    body, error_response = get_json_body()
    if body is None:
        return error_response
    page = body.get("page", 1)
    if type(page) is not int or not 1 <= page <= 10_000:
        return json_error("invalid_subscription_page", "Choose a valid subscriptions page.", 400)
    try:
        links = subscriptions.saved_links()
    except subscriptions.SubscriptionError as error:
        return json_error("subscription_storage_error", str(error), 503)
    start, end = (page - 1) * 30, page * 30
    rows = [{"title": link["title"], "tvdb_id": link["tvdb_id"], "season": link["season"],
             "state": link["phase"], "phase": link["phase"],
             "subscription": sign_saved_subscription(subscriptions.saved_action_reference(link)),
             "detail_url": _saved_detail_url(link["keys"])} for link in links[start:end]]
    return jsonify(ok=True, subscriptions=rows, next_page=page + 1 if end < len(links) else None,
                   setup_state=configuration_status()["state"])


def _saved_detail_url(keys):
    for provider in ("anilist", "mal"):
        for key in keys:
            name, _, value = key.partition(":")
            if name == provider and value.isascii() and value.isdecimal() and 0 < len(value) <= 10 and int(value):
                if provider == "anilist":
                    return url_for("external_anime_detail", anilist_id=int(value))
                return url_for("external_anime_detail", mal_id=int(value))
    return None


@host_only
@require_action_token
def api_subscription_preflight():
    body, error_response = get_json_body()
    if body is None:
        return error_response
    bundle_error = _require_companion_bundle()
    if bundle_error:
        return bundle_error

    try:
        folders = preflight_setup(load_settings(), _folder_options(body))
    except DownloadPathError as error:
        return json_error(error.code, str(error), 400)
    except DownloadConfigurationError as error:
        return json_error("invalid_download_settings", str(error), 409)
    return jsonify(ok=True, folders=folders)


def _folder_options(body):
    options = {}
    for field in ("library_path", "working_path"):
        value = body.get(field, "")
        if not isinstance(value, str):
            raise DownloadPathError("invalid_path", "Choose a valid folder.")
        if value.strip():
            options[field] = value.strip()
    return options


def _require_companion_bundle():
    try:
        if companion_bundle() is not None:
            return None
    except (OSError, ValueError):
        return json_error("invalid_companion_bundle", "The Automatic Downloads tools are damaged. Reinstall AniBase.", 503)
    return json_error("missing_companions", "The Automatic Downloads tools are missing. Reinstall AniBase.", 503)


@host_only
@require_action_token
def api_subscription_enable():
    body, error_response = get_json_body()
    if body is None:
        return error_response
    bundle_error = _require_companion_bundle()
    if bundle_error:
        return bundle_error
    if body.get("legal_notice_accepted") is not True:
        return json_error("acceptance_required", "Confirm the qBittorrent and BitTorrent notice to continue.", 400)
    try:
        options = rss_sources.selection(body)
        options.update(_folder_options(body))
        queued = request_setup(options)
    except DownloadPathError as error:
        return json_error(error.code, str(error), 400)
    except DownloadConfigurationError as error:
        return json_error("invalid_download_settings", str(error), 409)
    except rss_sources.SourceError as error:
        return json_error("invalid_rss_source", str(error), 400)
    if not queued:
        return json_error("setup_busy", "Automatic Downloads setup is busy. Check its status and try again.", 409)
    return jsonify(ok=True, state="setting_up"), 202


@host_only
@require_action_token
def api_subscription_disable():
    body, error_response = get_json_body()
    if body is None:
        return error_response
    bundle_error = _require_companion_bundle()
    if bundle_error:
        return bundle_error
    if not request_pause():
        return json_error("setup_busy", "Automatic Downloads setup is busy. Check its status and try again.", 409)
    return jsonify(ok=True, state="pausing"), 202


def _detail_operation(operation, body):
    bundle_error = _require_companion_bundle()
    if bundle_error:
        return bundle_error
    try:
        if operation == "episodes":
            return _episode_preview(body)
        if "subscription" in body:
            return _saved_operation(operation, body)
        token = body.get("detail")
        if not isinstance(token, str) or len(token) > 4096:
            raise ValueError("Invalid detail context")
        source = read_detail(token)
        if operation == "lookup":
            query = body.get("query", "")
            if not isinstance(query, str) or len(query) > 180 or any(ord(char) < 32 for char in query):
                raise ValueError("Invalid Sonarr search")
            result = subscriptions.lookup(source, query.strip(), include_preview=True)
            if reference := result.pop("preview_reference", None):
                result["saved"]["preview"] = sign_episode_preview(source, reference)
            for candidate in result.get("candidates", ()):
                candidate["choice"] = sign_choice(source, candidate["tvdb_id"], candidate["seasons"], result["revision"])
        elif operation == "subscribe":
            choice_token = body.get("choice")
            if choice_token is not None and (not isinstance(choice_token, str) or len(choice_token) > 4096):
                raise ValueError("Invalid series choice")
            choice = read_choice(source, choice_token, body.get("season")) if choice_token is not None else None
            result = subscriptions.subscribe(source, choice)
        elif operation == "unsubscribe":
            result = subscriptions.unsubscribe(source)
        else:
            include_import = body.get("include_import", False)
            if type(include_import) is not bool:
                raise ValueError("Invalid import status request")
            setup = configuration_status()
            if setup["state"] != "configured":
                return jsonify(
                    ok=True, state="disabled", message=setup["message"],
                    setup=setup, library_paths=get_settings_library_paths(load_settings()),
                )
            result = subscriptions.status(source, include_import=include_import)
            _add_play_url(result)
        return jsonify(ok=True, **result)
    except (BadData, ValueError):
        if "subscription" in body:
            return json_error("invalid_saved_subscription", "Refresh the subscriptions list and try again.", 400)
        return json_error("invalid_detail_choice", "Refresh the anime page or look up the series again.", 400)
    except SubscriptionReadBusy as error:
        return json_error("subscription_read_busy", str(error), 409)
    except subscriptions.StaleSavedSubscription as error:
        return json_error("stale_saved_subscription", str(error), 409)
    except (DownloadConfigurationError, DownloadPathError, subscriptions.SubscriptionError) as error:
        return json_error("subscription_conflict", str(error), 409)
    except SonarrDiagnosticError as error:
        return json_error(error.code, str(error), 503)
    except OSError:
        return json_error("subscription_storage_error", "Could not access the subscription folders or saved links.", 503)


def _add_play_url(result):
    imported = result.get("import_status")
    if not imported:
        return
    available = imported if imported["state"] == "available" else imported.get("latest_available")
    if available:
        available["play_url"] = url_for("player", anime_name=available.pop("anime_name"),
                                        episode=available.pop("episode_path"), file_id=available.pop("file_id"))


def _episode_preview(body):
    body = dict(body)
    cursor = read_source_cursor(body.pop("source_cursor")) if "source_cursor" in body else None
    if set(body) == {"subscription"}:
        reference = read_saved_subscription(body["subscription"])
        if not isinstance(reference, dict) or reference.get("phase") != "active":
            raise subscriptions.StaleSavedSubscription("Open the active subscription to check its episodes.")
        result, context = subscription_episodes.read_preview(reference=reference, cursor=cursor)
    else:
        token = body.get("detail")
        if not isinstance(token, str) or len(token) > 4096:
            raise ValueError("Invalid detail context")
        source = read_detail(token)
        if set(body) == {"detail", "preview"}:
            reference = read_episode_preview(source, body["preview"])
            result, context = subscription_episodes.read_preview(source=source, reference=reference, cursor=cursor)
        elif set(body) == {"detail", "choice", "season"}:
            choice = body["choice"]
            if not isinstance(choice, str) or len(choice) > 4096:
                raise ValueError("Invalid series choice")
            result, context = subscription_episodes.read_preview(
                source=source, choice=read_choice(source, choice, body["season"]), cursor=cursor,
            )
        else:
            raise ValueError("Expected a signed series or subscription choice")
    if continuation := result.get("source_cursor"):
        result["source_cursor"] = sign_source_cursor(continuation)
    profile = episode_downloads.profile_path()
    try:
        recent = episode_download_store.retrieve(profile, context=context)
    except sqlite3.Error:
        return json_error("episode_storage_error", "Could not read saved episode requests.", 503)
    if recent and recent[2]:
        library = episode_downloads.saved_library(profile)
        storage_unavailable = result.get("storage_state") == "unavailable"
        jobs = {job["episode_id"]: _public_episode(job, None if storage_unavailable else library) for job in recent[2]}
        if storage_unavailable:
            result["episodes"] = [{**job, "selectable": False} for job in jobs.values()]
        for row in result["episodes"]:
            existing = jobs.get(row["episode_id"])
            if not existing:
                continue
            row["operation"] = existing
            if existing["state"] == "storage_unavailable":
                context["selectable"] = [number for number in context["selectable"] if number != row["number"]]
            if existing["state"] not in ("cancelled", "missing", "unverified"):
                row.pop("reason", None)
                row.update(existing, selectable=False)
    return jsonify(ok=True, context=sign_episode_context(context), **result)


_REQUEST_KEY = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
_EPISODE_ID = re.compile(r"[a-f0-9]{32}")


def _public_episode(job, library):
    job = episode_downloads.completion(job, library)
    details = job["details"]
    result = {"episode_id": job["episode_id"], "number": job["number"], "state": job["state"],
              "retryable": episode_downloads.retryable(job)}
    for name in ("reason", "progress_percent"):
        if name in details:
            result[name] = details[name]
    if job["state"] == "ready" and not details.get("file_id"):
        result["state"] = "indexing"
    elif job["state"] == "ready":
        try:
            indexed_anime_path(details["file_id"], details["anime_name"], details["episode_path"])
        except NotFound:
            latest = episode_downloads.completion(job, library)
            result.update(state=latest["state"] if latest["state"] != "ready" else "indexing")
            if reason := latest["details"].get("reason"):
                result["reason"] = reason
        else:
            result["play_url"] = url_for("player", anime_name=details["anime_name"],
                                        episode=details["episode_path"], file_id=details["file_id"])
    return result


def _download_result(profile, result, status):
    batch, _, jobs = result
    library = episode_downloads.saved_library(profile) if jobs else None
    response = {"ok": True, "batch_id": batch, "request_state": "saved",
                "episodes": [_public_episode(job, library) for job in jobs]}
    if jobs:
        context = jobs[0]["context"]
        try:
            link = episode_downloads._current_link(profile, context)
        except (episode_downloads.SelectionChanged, subscriptions.SubscriptionError):
            link = None
        if link:
            response["subscription"] = {"state": link["phase"]}
            if link["phase"] == "active":
                response["context"] = sign_episode_context({
                    **context, "mode": "active", "keys": link["keys"],
                    "subscription": subscriptions.saved_action_reference(link),
                })
        elif context["mode"] == "subscribe" and status == 202:
            response["subscription"] = {"state": "adding"}
    return jsonify(response), status


def _episode_download_operation(action):
    body, error = get_json_body()
    if body is None:
        return error
    try:
        profile = episode_downloads.profile_path()
        if action == "status":
            if set(body) == {"batch_id"} and isinstance(body["batch_id"], str) and _EPISODE_ID.fullmatch(body["batch_id"]):
                result = episode_download_store.retrieve(profile, batch_id=body["batch_id"])
            elif (set(body) == {"idempotency_key"} and isinstance(body["idempotency_key"], str)
                  and _REQUEST_KEY.fullmatch(body["idempotency_key"])):
                key = body["idempotency_key"]
                result = episode_download_store.retrieve(profile, key=key)
                if result is None and profile.is_dir():
                    result = episode_download_store.close_unaccepted(profile, key)
                    if result is None:
                        return jsonify(ok=True, batch_id=None, request_state="not_accepted", episodes=[])
            elif set(body) == {"context"}:
                context = read_episode_context(body["context"])
                result = episode_download_store.retrieve(profile, context=context) or (None, None, [])
            else:
                raise ValueError
            if result is None:
                return json_error("episode_batch_not_found", "No saved episode request was found.", 404)
            episode_downloads.schedule()
            return _download_result(profile, result, 200)
        if error := _require_companion_bundle():
            return error
        key = request.headers.get("Idempotency-Key", "")
        if set(body) != {"context", "episode_ids"} or not _REQUEST_KEY.fullmatch(key):
            raise ValueError
        episodes = body["episode_ids"]
        retry = action == "retry"
        if (not isinstance(episodes, list) or not 1 <= len(episodes) <= (1 if retry else 100)
                or any(not isinstance(item, str) or not _EPISODE_ID.fullmatch(item) for item in episodes)
                or len(set(episodes)) != len(episodes)):
            raise ValueError
        context = read_episode_context(body["context"])
        return _download_result(profile, episode_downloads.submit(profile, context, episodes, key, retry=retry), 202)
    except BadData:
        return json_error("selection_changed", "Check missing episodes again before downloading.", 409)
    except ValueError:
        return json_error("invalid_episode_request", "Check the episode request and try again.", 400)
    except (episode_downloads.SelectionChanged, subscriptions.StaleSavedSubscription, DownloadConfigurationError):
        return json_error("selection_changed", "Check missing episodes again before downloading.", 409)
    except episode_downloads.StorageUnavailable:
        return json_error("storage_unavailable", "Reconnect the library folder before downloading.", 409)
    except episode_download_store.BatchConflict:
        return json_error("idempotency_conflict", "Check the previous episode request before retrying.", 409)
    except (OSError, sqlite3.Error, subscriptions.SubscriptionError):
        return json_error("episode_storage_error", "Could not access saved episode requests.", 503)


@host_only
@require_action_token
def api_episode_downloads():
    return _episode_download_operation("submit")


@host_only
@require_action_token
def api_episode_download_status():
    return _episode_download_operation("status")


@host_only
@require_action_token
def api_episode_download_retry():
    return _episode_download_operation("retry")


def _saved_operation(operation, body):
    if any(key in body for key in ("detail", "choice", "season")) or operation not in ("status", "subscribe", "unsubscribe"):
        raise ValueError("Expected a saved subscription")
    reference = read_saved_subscription(body["subscription"])
    if not isinstance(reference, dict):
        raise ValueError("Invalid saved subscription")
    if operation == "unsubscribe":
        result = subscriptions.unsubscribe_saved(reference)
    elif operation == "subscribe":
        result = subscriptions.retry_subscribe_saved(reference)
    else:
        setup_state = configuration_status()["state"]
        configured = setup_state == "configured"
        result = subscriptions.saved_status(reference, check_sonarr=configured)
        if not configured:
            result.update(state="disabled", setup_state=setup_state)
        _add_play_url(result)
    result["subscription"] = sign_saved_subscription(result.pop("saved_reference"))
    return jsonify(ok=True, **result)


@host_only
@require_action_token
def api_subscription_lookup():
    body, error = get_json_body()
    return error if error is not None else _detail_operation("lookup", body)


@host_only
@require_action_token
def api_subscription_episodes():
    body, error = get_json_body()
    return error if error is not None else _detail_operation("episodes", body)


@host_only
@require_action_token
def api_subscription_subscribe():
    body, error = get_json_body()
    return error if error is not None else _detail_operation("subscribe", body)


@host_only
@require_action_token
def api_subscription_unsubscribe():
    body, error = get_json_body()
    return error if error is not None else _detail_operation("unsubscribe", body)
