import logging as std_logging
import os
import signal
import sys

import flask.cli
from flask import Flask
from flask import url_for as url_for

# Restore the host library search path before loading AniBase and its dependencies.
if os.name != "nt" and getattr(sys, "frozen", False):
    lp_orig = os.environ.get("LD_LIBRARY_PATH_ORIG")
    if lp_orig is not None:
        if lp_orig:
            os.environ["LD_LIBRARY_PATH"] = lp_orig
        else:
            os.environ.pop("LD_LIBRARY_PATH", None)
    elif "LD_LIBRARY_PATH" in os.environ:
        cleaned = [p for p in os.environ["LD_LIBRARY_PATH"].split(":") if p and "_internal" not in p]
        if cleaned:
            os.environ["LD_LIBRARY_PATH"] = ":".join(cleaned)
        else:
            os.environ.pop("LD_LIBRARY_PATH", None)

import shutil as shutil
import subprocess as subprocess
import threading
import time as time
import types
from logging.handlers import RotatingFileHandler as RotatingFileHandler

import requests as requests

import anibase
import anibase.constants as _anibase_constants
import anibase.db as _anibase_db
import anibase.ffmpeg as _anibase_ffmpeg
import anibase.integrations.anilist as _anibase_anilist
import anibase.integrations.aniskip as _anibase_aniskip
import anibase.integrations.discord as _anibase_discord
import anibase.integrations.jikan as _anibase_jikan
import anibase.integrations.mal as _anibase_mal
import anibase.integrations.tenrai as _anibase_tenrai
import anibase.logging as _anibase_logging
import anibase.media as _anibase_media
import anibase.metadata as _anibase_metadata
import anibase.player as _anibase_player
import anibase.scanner as _anibase_scanner
import anibase.settings as _anibase_settings
import anibase.subtitles as _anibase_subtitles
import anibase.thumbnails as _anibase_thumbnails
import anibase.utils as _anibase_utils
import anibase.watch as _anibase_watch
import anibase.watcher as _anibase_watcher
import anibase.web as _anibase_web
import anibase.web.helpers as _anibase_web_helpers
import anibase.web.routes_api as _anibase_web_api
import anibase.web.routes_pages as _anibase_web_pages
from anibase.constants import RESOURCE_DIR
from anibase.db import init_db
from anibase.logging import app_log, configure_logging, log_startup_summary
from anibase.scanner import sync_all_library as sync_all_library
from anibase.settings import load_settings
from anibase.utils import (
    ensure_runtime_directories,
    migrate_legacy_runtime_data,
    migrate_legacy_user_data_dirs,
    request_shutdown,
)
from anibase.watch import migrate_watch_data_from_json_to_db
from anibase.watcher import (
    join_background_workers,
    periodic_sync_task,
    should_start_background_workers,
    start_auto_import_worker,
    start_scanner,
)
from anibase.watcher import stop_library_observer as stop_library_observer
from anibase.web import setup_web_app
from anibase.web.helpers import apply_settings

_MUTABLE_CONSTANTS_NAMES = {
    'ANIME_PATHS',
    'MOVIE_PATH',
    'VLC_PATH',
    'DISCORD_RPC_ENABLED',
    'DISCORD_CLIENT_ID',
    'DISCORD_TIMER_MODE',
    'RPC_CONNECTION_STATUS',
    'Presence',
    'ActivityType',
    'StatusDisplayType',
    'rpc',
    'rpc_connected',
    'RPC_PENDING_TASK',
    'RPC_WORKER_THREAD',
    'RPC_START_TIME',
    'CURRENT_RPC_ANIME',
    'CURRENT_RPC_OWNER',
    'RPC_SESSION_VERSIONS',
    'RPC_DESIRED',
    'RPC_MONITOR_THREAD',
    'RPC_RETRY_AT',
    'RPC_RETRY_DELAY',
    'RPC_LAST_PAYLOAD',
    'RPC_LAST_SENT_AT',
    'MAL_OAUTH_SESSIONS',
    'SCHEDULE_CACHE',
    'ANILIST_UNAVAILABLE_UNTIL',
    'TENRAI_NEXT_REQUEST_AT',
    'ANILIST_CALL_STATE',
    'ANILIST_RECOVERY_IN_FLIGHT',
    'LIBRARY_OBSERVER',
    'SETUP_SYNC_STATE',
    'LIBRARY_SYNC_TIMERS',
    'AUTO_IMPORT_THREAD',
    'AUTO_IMPORT_FILE_STATE',
    'AUTO_IMPORT_LOG_STATE',
}

_MODULES_TO_SYNC = (
    _anibase_constants,
    _anibase_settings,
    _anibase_utils,
    _anibase_logging,
    _anibase_db,
    _anibase_watch,
    _anibase_ffmpeg,
    _anibase_player,
    _anibase_media,
    _anibase_thumbnails,
    _anibase_subtitles,
    _anibase_metadata,
    _anibase_aniskip,
    _anibase_mal,
    _anibase_discord,
    _anibase_tenrai,
    _anibase_jikan,
    _anibase_anilist,
    _anibase_scanner,
    _anibase_watcher,
    _anibase_web,
    _anibase_web_helpers,
    _anibase_web_pages,
    _anibase_web_api,
)


class _MainModuleProxy(types.ModuleType):
    def __getattribute__(self, name: str) -> object:
        if name in _MUTABLE_CONSTANTS_NAMES:
            return getattr(_anibase_constants, name)
        return super().__getattribute__(name)

    def __setattr__(self, name: str, value: object) -> None:
        super().__setattr__(name, value)
        for mod in _MODULES_TO_SYNC:
            if hasattr(mod, name):
                setattr(mod, name, value)


# Preserve the legacy main namespace for callers that patch its attributes.
# Eager bindings let unittest.mock restore values through _MainModuleProxy.
for _name, _value in vars(anibase).items():
    if not _name.startswith("_"):
        _ = globals().setdefault(_name, _value)

sys.modules[__name__].__class__ = _MainModuleProxy

app = Flask(
    __name__,
    template_folder=os.path.join(RESOURCE_DIR, "templates"),
    static_folder=os.path.join(RESOURCE_DIR, "static"),
)
_ = setup_web_app(app)

_runtime_lock = threading.Lock()
_runtime_initialized = False
RUNTIME_MIGRATION_LOG_MESSAGES: list[str] = []


def initialize_runtime() -> None:
    global _runtime_initialized
    with _runtime_lock:
        if _runtime_initialized:
            return
        ensure_runtime_directories()
        RUNTIME_MIGRATION_LOG_MESSAGES[:] = (
            migrate_legacy_user_data_dirs() + migrate_legacy_runtime_data()
        )
        configure_logging()
        for message in RUNTIME_MIGRATION_LOG_MESSAGES:
            app_log(message)
        init_db()
        migrate_watch_data_from_json_to_db()
        apply_settings(load_settings())
        _runtime_initialized = True


if __name__ == "__main__":
    initialize_runtime()
    flask_debug = False

    workers_enabled = should_start_background_workers(flask_debug)
    scanner_thread: threading.Thread | None = None
    periodic_sync_thread: threading.Thread | None = None
    if workers_enabled:
        try:
            from anibase.desktop.companions import start as start_companions
            start_companions()
        except Exception as error:
            app_log(f"Download service startup failed: {error}", "ERROR")
        scanner_thread = threading.Thread(
            target=start_scanner,
            name="library-watchdog",
            daemon=True
        )
        scanner_thread.start()

        periodic_sync_thread = threading.Thread(
            target=periodic_sync_task,
            name="periodic-sync",
            daemon=True
        )
        periodic_sync_thread.start()

        start_auto_import_worker()

    flask.cli.show_server_banner = lambda *args, **kwargs: None
    std_logging.getLogger("werkzeug").setLevel(std_logging.WARNING)

    bind_host = "0.0.0.0" if load_settings().get("lan_access_enabled") else "127.0.0.1"

    log_startup_summary(
        mode="direct",
        host=bind_host,
        port=_anibase_constants.DEFAULT_SERVER_PORT,
        scanner_enabled=workers_enabled,
        periodic_sync_enabled=workers_enabled,
        auto_import_worker_enabled=workers_enabled
    )

    def stop_on_sigterm(signum: int, _frame: types.FrameType | None) -> None:
        raise SystemExit(128 + signum)

    _ = signal.signal(signal.SIGTERM, stop_on_sigterm)
    try:
        app.run(
            host=bind_host,
            port=_anibase_constants.DEFAULT_SERVER_PORT,
            debug=flask_debug
        )
    finally:
        request_shutdown()
        if workers_enabled:
            try:
                from anibase.desktop.companions import stop as stop_companions
                stop_companions()
            except Exception as error:
                app_log(f"Download service shutdown failed: {error}", "WARN")
        _ = join_background_workers({
            "library-watchdog": scanner_thread,
            "periodic-sync": periodic_sync_thread,
        })
