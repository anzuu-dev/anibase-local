"""Host-only setup diagnostics for AniBase Complete."""

from flask import jsonify

from anibase.desktop.companions import complete_bundle, sonarr_status
from anibase.desktop.complete_configuration import (
    configuration_status,
    request_pause,
    request_setup,
)
from anibase.desktop.complete_setup import CompletePathError, inspect_complete_paths
from anibase.settings import load_settings
from anibase.web.helpers import (
    get_json_body,
    host_only,
    json_error,
    require_action_token,
)


@host_only
@require_action_token
def api_subscription_status():
    _, error_response = get_json_body()
    if error_response:
        return error_response
    setup = configuration_status()
    sonarr = {"state": "checking"} if setup["state"] in ("setting_up", "pausing") else sonarr_status()
    return jsonify(ok=True, sonarr=sonarr, setup=setup)


@host_only
@require_action_token
def api_subscription_preflight():
    body, error_response = get_json_body()
    if body is None:
        return error_response
    bundle_error = _require_complete_bundle()
    if bundle_error:
        return bundle_error

    try:
        folders = inspect_complete_paths(load_settings(), body.get("library_path"), body.get("working_path"))
    except CompletePathError as error:
        return json_error(error.code, str(error), 400)
    return jsonify(ok=True, folders=folders)


def _require_complete_bundle():
    try:
        if complete_bundle() is not None:
            return None
    except (OSError, ValueError):
        return json_error("invalid_companion_bundle", "The AniBase Complete bundle could not be opened.", 503)
    return json_error("complete_required", "Automatic downloads require AniBase Complete.", 404)


@host_only
@require_action_token
def api_subscription_enable():
    body, error_response = get_json_body()
    if body is None:
        return error_response
    bundle_error = _require_complete_bundle()
    if bundle_error:
        return bundle_error
    if body.get("legal_notice_accepted") is not True:
        return json_error("acceptance_required", "Confirm the qBittorrent and BitTorrent notice to continue.", 400)
    fields = ("library_path", "working_path", "rss_url")
    if any(not isinstance(body.get(field), str) or not body[field].strip() for field in fields):
        return json_error("invalid_complete_settings", "Choose a library folder, working folder, and RSS feed.", 400)
    if not request_setup({field: body[field].strip() for field in fields}):
        return json_error("setup_busy", "Automatic Downloads setup is busy. Check its status and try again.", 409)
    return jsonify(ok=True, state="setting_up"), 202


@host_only
@require_action_token
def api_subscription_disable():
    body, error_response = get_json_body()
    if body is None:
        return error_response
    bundle_error = _require_complete_bundle()
    if bundle_error:
        return bundle_error
    if not request_pause():
        return json_error("setup_busy", "Automatic Downloads setup is busy. Check its status and try again.", 409)
    return jsonify(ok=True, state="pausing"), 202
