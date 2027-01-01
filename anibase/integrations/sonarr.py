"""Read-only diagnostics for the Sonarr instance owned by AniBase Complete."""

import json
import re
from pathlib import Path

import requests

_MAX_RESPONSE_BYTES = 256 * 1024
_TIMEOUT = (1, 3)
_HEALTH_LEVELS = ("ok", "notice", "warning", "error")
_ERROR_MESSAGES = {
    "sonarr_unreachable": "The managed Sonarr service is not responding.",
    "sonarr_auth_failed": "The managed Sonarr service rejected its API key.",
    "sonarr_api_error": "The managed Sonarr service returned an API error.",
    "sonarr_invalid_response": "The managed Sonarr service returned an invalid diagnostic response.",
    "sonarr_wrong_instance": "The Sonarr API did not identify the managed profile.",
}


class SonarrDiagnosticError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(_ERROR_MESSAGES[code])


def _read_json(session, url):
    try:
        with session.get(url, timeout=_TIMEOUT, allow_redirects=False, stream=True) as response:
            if response.status_code in (401, 403):
                raise SonarrDiagnosticError("sonarr_auth_failed")
            if response.status_code != 200:
                raise SonarrDiagnosticError("sonarr_api_error")
            payload = bytearray()
            for chunk in response.iter_content(chunk_size=8192):
                if len(payload) + len(chunk) > _MAX_RESPONSE_BYTES:
                    raise SonarrDiagnosticError("sonarr_invalid_response")
                payload.extend(chunk)
    except requests.RequestException:
        raise SonarrDiagnosticError("sonarr_unreachable") from None

    try:
        return json.loads(payload)
    except (ValueError, RecursionError):
        raise SonarrDiagnosticError("sonarr_invalid_response") from None


def probe_sonarr(port: int, api_key: str, profile: Path) -> dict:
    """Verify Sonarr v4 and its app data directory before reading health checks."""
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid managed Sonarr port")
    origin = f"http://127.0.0.1:{port}/api/v3"
    with requests.Session() as session:
        session.trust_env = False
        session.headers.update({"X-Api-Key": api_key, "Accept": "application/json"})
        status = _read_json(session, f"{origin}/system/status")
        if not isinstance(status, dict):
            raise SonarrDiagnosticError("sonarr_invalid_response")

        version = status.get("version")
        app_data = status.get("appData")
        if not isinstance(version, str) or not isinstance(app_data, str):
            raise SonarrDiagnosticError("sonarr_invalid_response")
        try:
            reported_profile = Path(app_data)
            same_profile = reported_profile.is_absolute() and reported_profile.resolve() == profile.resolve()
        except (OSError, RuntimeError, ValueError):
            same_profile = False
        if status.get("appName") != "Sonarr" or not re.fullmatch(r"4\.\d+\.\d+(?:\.\d+)?", version) or not same_profile:
            raise SonarrDiagnosticError("sonarr_wrong_instance")

        checks = _read_json(session, f"{origin}/health")
        if not isinstance(checks, list):
            raise SonarrDiagnosticError("sonarr_invalid_response")
        health = dict.fromkeys(_HEALTH_LEVELS, 0)
        for check in checks:
            level = check.get("type") if isinstance(check, dict) else None
            if level not in _HEALTH_LEVELS:
                raise SonarrDiagnosticError("sonarr_invalid_response")
            health[level] += 1
        return {"version": version, "health": health}
