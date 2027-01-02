"""Host-only setup diagnostics for Automatic Downloads."""

from flask import jsonify, url_for
from itsdangerous import BadData

from anibase.desktop import rss_sources, subscriptions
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
from anibase.web.subscription_detail import (
    read_choice,
    read_detail,
    read_saved_subscription,
    sign_choice,
    sign_saved_subscription,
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
            result = subscriptions.lookup(source, query.strip())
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
def api_subscription_subscribe():
    body, error = get_json_body()
    return error if error is not None else _detail_operation("subscribe", body)


@host_only
@require_action_token
def api_subscription_unsubscribe():
    body, error = get_json_body()
    return error if error is not None else _detail_operation("unsubscribe", body)
