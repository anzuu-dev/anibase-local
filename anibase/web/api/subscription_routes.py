"""Host-only setup diagnostics for AniBase Complete."""

from flask import jsonify

from anibase.desktop.companions import complete_bundle, sonarr_status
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
    return jsonify(ok=True, sonarr=sonarr_status())


@host_only
@require_action_token
def api_subscription_preflight():
    body, error_response = get_json_body()
    if body is None:
        return error_response
    try:
        bundle = complete_bundle()
    except (OSError, ValueError):
        return json_error("invalid_companion_bundle", "The AniBase Complete bundle could not be opened.", 503)
    if bundle is None:
        return json_error("complete_required", "Automatic downloads require AniBase Complete.", 404)

    try:
        folders = inspect_complete_paths(load_settings(), body.get("library_path"), body.get("working_path"))
    except CompletePathError as error:
        return json_error(error.code, str(error), 400)
    return jsonify(ok=True, folders=folders)
