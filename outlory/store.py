"""SQLite history: local metadata only, no task output or command arguments."""
import json
import os
import sqlite3
import time
from pathlib import Path


def connect(path):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix" and str(path) != ":memory:":
        # Never chmod an existing database or change the process-wide umask.
        # Concurrent openers can only create one file, private from the start.
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        # Disallow SQLite's default file creation if the path disappeared.
        db = sqlite3.connect(path.absolute().as_uri() + "?mode=rw", uri=True, timeout=10)
    else:
        db = sqlite3.connect(str(path), timeout=10)
    db.execute("""CREATE TABLE IF NOT EXISTS runs (
        run_id TEXT PRIMARY KEY, job TEXT NOT NULL, finished_at REAL NOT NULL,
        verdict TEXT NOT NULL, report TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS runs_job_time ON runs(job, finished_at DESC)")
    return db


def record(path, report):
    db = connect(path)
    try:
        with db:
            db.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?)",
                       (report["run_id"], report["job"], report["finished_at"],
                        report["verdict"], json.dumps(report)))
    finally:
        db.close()


def history(path, job=None, limit=20):
    db = connect(path)
    try:
        if job is None:
            rows = db.execute("SELECT report FROM runs ORDER BY finished_at DESC, rowid DESC LIMIT ?", (limit,))
        else:
            rows = db.execute("SELECT report FROM runs WHERE job=? ORDER BY finished_at DESC, rowid DESC LIMIT ?", (job, limit))
        return [json.loads(row[0]) for row in rows]
    finally:
        db.close()


def due(path, job, within, now=None):
    db = connect(path)
    try:
        # Compare completion and insertion order in one snapshot. A later
        # negative receipt can carry an earlier timestamp after clock rollback.
        latest = db.execute("""SELECT verdict,
            (SELECT MAX(finished_at) FROM runs WHERE job=?1 AND verdict='VERIFIED'),
            (SELECT verdict FROM runs WHERE job=?1 ORDER BY rowid DESC LIMIT 1)
            FROM runs WHERE job=?1 ORDER BY finished_at DESC, rowid DESC LIMIT 1""",
            (job,)).fetchone()
    finally:
        db.close()
    verdict, success, recorded = latest if latest else (None, None, None)
    if recorded != "VERIFIED":
        verdict = recorded
    current = time.time() if now is None else now
    recent = success is not None and 0 <= current - success <= within
    status = "NO_RECENT_VERIFIED"
    if recent:
        status = "RECENT_VERIFIED" if verdict == "VERIFIED" else "LATEST_RUN_NOT_VERIFIED"
    return {"job": job, "status": status,
            "latest_verdict": verdict,
            "last_verified_at": success, "within_seconds": within,
            "scope": "local_history_not_remote_delivery"}
