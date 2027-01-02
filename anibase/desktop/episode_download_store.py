"""Durable episode reservations and idempotent batches for the managed profile."""

import json
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from uuid import uuid4

FILENAME = "episode-downloads.sqlite3"
RETENTION = 30 * 24 * 60 * 60


class BatchConflict(Exception):
    pass


@contextmanager
def _connect(profile, *, write=False, create=False):
    path = profile / FILENAME
    if create:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
    uri = path.absolute().as_uri() + ("?mode=rw" if write else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True, timeout=4)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        if write:
            db.execute("PRAGMA synchronous=FULL")
        with db:
            if create:
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE IF NOT EXISTS jobs (
                        id TEXT PRIMARY KEY, destination TEXT NOT NULL, tvdb INTEGER NOT NULL, season INTEGER NOT NULL,
                        number INTEGER NOT NULL, episode_id TEXT NOT NULL, context TEXT NOT NULL,
                        state TEXT NOT NULL, details TEXT NOT NULL, updated REAL NOT NULL, checked REAL NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS episode_job_identity
                        ON jobs(destination, tvdb, season, number, updated DESC);
                    CREATE TABLE IF NOT EXISTS batches (
                        id TEXT PRIMARY KEY, request_key TEXT NOT NULL UNIQUE, fingerprint TEXT NOT NULL, created REAL NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS batch_jobs (
                        batch_id TEXT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
                        job_id TEXT NOT NULL REFERENCES jobs(id), PRIMARY KEY(batch_id, job_id)
                    );
                    CREATE TABLE IF NOT EXISTS closed_keys (
                        key TEXT PRIMARY KEY, closed REAL NOT NULL
                    );
                    COMMIT;
                """)
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db


def _job(row):
    return {**dict(row), "context": json.loads(row["context"]), "details": json.loads(row["details"])}


def _initialized(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='batch_jobs'").fetchone() is not None


def _batch(db, field, value):
    matched = db.execute(f"SELECT id, fingerprint FROM batches WHERE {field}=?", (value,)).fetchone()
    if not matched:
        return None
    rows = db.execute("""
        SELECT jobs.* FROM batch_jobs JOIN jobs ON jobs.id=batch_jobs.job_id
        WHERE batch_id=? ORDER BY number
    """, (matched["id"],))
    return matched["id"], matched["fingerprint"], [_job(row) for row in rows]


def retrieve(profile, *, batch_id=None, key=None, context=None):
    if not (profile / FILENAME).is_file():
        return None
    with _connect(profile) as db:
        if not _initialized(db):
            return None
        if context is None:
            return _batch(db, "id", batch_id) if batch_id else _batch(db, "request_key", key)
        rows = db.execute("""
            SELECT * FROM jobs WHERE destination=? AND tvdb=? AND season=? ORDER BY updated DESC, rowid DESC
        """, (context["destination"], context["tvdb_id"], context["season"]))
        latest = {}
        for row in rows:
            if row["number"] not in latest:
                latest[row["number"]] = _job(row)
        return None, None, [latest[number] for number in sorted(latest)]


def reserve(profile, key, fingerprint, context, selections, retry, replacements):
    with _connect(profile, write=True, create=True) as db:
        if prior := _batch(db, "request_key", key):
            if prior[1] != fingerprint:
                raise BatchConflict
            return prior
        if db.execute("SELECT 1 FROM closed_keys WHERE key=?", (key,)).fetchone():
            raise BatchConflict
        batch_id = uuid4().hex
        now = time.time()
        db.execute("INSERT INTO batches VALUES (?, ?, ?, ?)", (batch_id, key, fingerprint, now))
        for number, episode_id in sorted(selections.items()):
            row = db.execute("""
                SELECT * FROM jobs WHERE destination=? AND tvdb=? AND season=? AND number=?
                ORDER BY updated DESC, rowid DESC LIMIT 1
            """, (context["destination"], context["tvdb_id"], context["season"], number)).fetchone()
            if retry and (not row or row["state"] != "failed" or row["id"] != context["retry_job"]):
                raise BatchConflict
            replacing = row is not None and row["id"] == replacements.get(number) and row["state"] in ("ready", "owned")
            if row and not retry and row["state"] != "cancelled" and not replacing:
                job_id = row["id"]
            else:
                job_id = uuid4().hex
                details = {}
                if replacing and row is not None:
                    previous = json.loads(row["details"])
                    details["previous_completion"] = {"at": row["updated"], "download_id": previous.get("download_id")}
                elif retry and row is not None:
                    previous = json.loads(row["details"]).get("previous_completion")
                    if previous:
                        details["previous_completion"] = previous
                db.execute("INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?, 'requested', ?, ?, 0)", (
                    job_id, context["destination"], context["tvdb_id"], context["season"], number, episode_id,
                    json.dumps(context), json.dumps(details), now,
                ))
            db.execute("INSERT INTO batch_jobs VALUES (?, ?)", (batch_id, job_id))
        return _batch(db, "id", batch_id)


def close_unaccepted(profile, key):
    """Fence a missing key so a delayed submission cannot later accept it."""
    with _connect(profile, write=True, create=True) as db:
        if result := _batch(db, "request_key", key):
            return result
        db.execute("INSERT OR IGNORE INTO closed_keys VALUES (?, ?)", (key, time.time()))
    return None


def pending(profile):
    if not (profile / FILENAME).is_file():
        return []
    with _connect(profile) as db:
        if not _initialized(db):
            return []
        rows = db.execute("""
            SELECT * FROM jobs WHERE state NOT IN ('ready','owned','failed','cancelled')
            ORDER BY checked, rowid LIMIT 4
        """)
        return [_job(row) for row in rows]


def update(profile, job, state, **details):
    now = time.time()
    with _connect(profile, write=True) as db:
        change = db.execute("""
            UPDATE jobs SET state=?, details=?, updated=CASE WHEN state<>? THEN ? ELSE updated END, checked=?
            WHERE id=? AND state=? AND checked=?
        """, (state, json.dumps(details), state, now, now, job["id"], job["state"], job["checked"]))
    if change.rowcount:
        job.update(state=state, details=details, checked=now)
    return change.rowcount == 1


def prune(profile):
    cutoff = time.time() - RETENTION
    with _connect(profile, write=True) as db:
        if not _initialized(db):
            return
        db.execute("DELETE FROM closed_keys WHERE closed<?", (cutoff,))
        db.execute("""
            DELETE FROM batches WHERE created<?
                AND NOT EXISTS (
                    SELECT 1 FROM batch_jobs AS link JOIN jobs ON jobs.id=link.job_id
                    WHERE link.batch_id=batches.id
                      AND (jobs.updated>=? OR jobs.state NOT IN ('ready','owned','failed','cancelled'))
                )
        """, (cutoff, cutoff))
        db.execute("""
            DELETE FROM jobs WHERE updated<? AND state IN ('ready','owned','failed','cancelled')
                AND NOT EXISTS (SELECT 1 FROM batch_jobs WHERE job_id=jobs.id)
        """, (cutoff,))
