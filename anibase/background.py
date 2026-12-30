"""Bound admission and shutdown tracking for local background jobs."""

import threading
import time

from anibase.utils import is_shutdown_requested

_LOCK = threading.Lock()
_ACTIVE = {}


def start_background_job(group, key, limit, job, *args, run_if_stopping=False):
    job_key = (group, key)

    def run():
        try:
            if run_if_stopping or not is_shutdown_requested():
                job(*args)
        finally:
            with _LOCK:
                _ACTIVE.pop(job_key, None)

    with _LOCK:
        # Count before constructing a thread. Duplicate work and overflow can be retried.
        if (is_shutdown_requested() or job_key in _ACTIVE
                or sum(name == group for name, _ in _ACTIVE) >= limit):
            return False
        thread = threading.Thread(target=run, name=group, daemon=True)
        _ACTIVE[job_key] = thread
        try:
            thread.start()
        except RuntimeError:
            _ACTIVE.pop(job_key, None)
            return False
        return True


def join_background_jobs(deadline):
    with _LOCK:
        current = threading.current_thread()
        active = tuple(thread for thread in _ACTIVE.values() if thread is not current)
    for thread in active:
        thread.join(max(0, deadline - time.monotonic()))
    return all(not thread.is_alive() for thread in active)
