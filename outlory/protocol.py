"""Local v1 lifecycle protocol, explicit deadlines, and a durable alert inbox.

All clocks are the observer's wall clock (UTC epoch). External exit codes are
claims; output files are checked separately. No HTTP or remote transport.
"""
from __future__ import annotations

import json
import math
import re
import time
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

from .engine import _load_json, _timestamp, validate_contract, snapshot, verify
from .store import connect


def parse_deadline(value: str) -> float:
    stamp = _timestamp(value)
    if stamp is None or not math.isfinite(stamp):
        raise ValueError("deadline must be ISO-8601 with explicit timezone, e.g. 2027-01-01T09:00:00-08:00")
    return stamp


def _now(now):
    current = time.time() if now is None else now
    if not isinstance(current, (int, float)) or isinstance(current, bool) or not math.isfinite(current):
        raise ValueError("invalid observer clock")
    return current


@contextmanager
def _transaction(path):
    db = connect(path)
    db.row_factory = sqlite3.Row
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS expectations (
            occurrence_id TEXT PRIMARY KEY, job TEXT NOT NULL,
            due_at REAL NOT NULL, registered_at REAL NOT NULL,
            root TEXT NOT NULL, contract TEXT NOT NULL,
            started_at REAL, baseline TEXT, finished_at REAL, report TEXT
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS expectations_deadline ON expectations(finished_at, due_at)")
        db.execute("""CREATE TABLE IF NOT EXISTS alerts (
            alert_id INTEGER PRIMARY KEY AUTOINCREMENT,
            occurrence_id TEXT NOT NULL, kind TEXT NOT NULL,
            created_at REAL NOT NULL, detail TEXT NOT NULL,
            UNIQUE(occurrence_id, kind)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS schedules (
            schedule_id TEXT PRIMARY KEY, job TEXT NOT NULL,
            first_due_at REAL NOT NULL, every_seconds REAL NOT NULL,
            count INTEGER NOT NULL, registered_at REAL NOT NULL,
            root TEXT NOT NULL, contract TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS schedule_slots (
            occurrence_id TEXT PRIMARY KEY, schedule_id TEXT NOT NULL,
            slot INTEGER NOT NULL, opens_at REAL NOT NULL,
            UNIQUE(schedule_id, slot)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS schedule_extensions (
            schedule_id TEXT NOT NULL, request_id TEXT NOT NULL,
            additional_count INTEGER NOT NULL, registered_at REAL NOT NULL,
            PRIMARY KEY(schedule_id, request_id)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS alert_consumers (
            consumer TEXT PRIMARY KEY, last_alert_id INTEGER NOT NULL DEFAULT 0,
            last_poll_at REAL
        )""")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


# A recorded miss remains evidence even if the wall clock moves back. The
# unique (occurrence_id, kind) constraint yields at most one matching alert.
_OBSERVED = """(SELECT e.*, a.created_at AS missed_at FROM expectations e
                LEFT JOIN alerts a ON a.occurrence_id=e.occurrence_id
                AND a.kind='DEADLINE_MISSED')"""


def _check_deadline_clock(row, now):
    if row["missed_at"] is not None and now < row["missed_at"]:
        raise ValueError("observer clock precedes recorded deadline miss")


def _valid_baseline(item):
    if not isinstance(item, dict):
        return False
    if item.get("state") == "missing":
        return len(item) == 1
    if item.get("state") == "unknown":
        return True  # No positive evidence can be inferred from this snapshot.
    return (item.get("state") == "present"
            and type(item.get("mtime_ns")) is int
            and isinstance(item.get("sha256"), str)
            and re.fullmatch(r"[0-9a-f]{64}", item["sha256"]) is not None)


def _get(db, occurrence_id):
    row = db.execute(f"SELECT * FROM {_OBSERVED} WHERE occurrence_id=?", (occurrence_id,)).fetchone()
    if row is None:
        raise ValueError("unknown occurrence id; register it first")
    return row


def _status(row, now):
    if row["finished_at"] is not None:
        report = json.loads(row["report"])
        if report["verdict"] == "VERIFIED":
            return "VERIFIED_LATE" if row["finished_at"] > row["due_at"] else "VERIFIED_ON_TIME"
        return report["verdict"]
    if row["missed_at"] is not None or now > row["due_at"]:
        return "MISSED_START" if row["started_at"] is None else "OVERDUE_RUNNING"
    return "WAITING" if row["started_at"] is None else "RUNNING"


def _public(row, now):
    return {"protocol_version": 1, "occurrence_id": row["occurrence_id"], "job": row["job"],
            "status": _status(row, now), "due_at": row["due_at"],
            "registered_at": row["registered_at"], "started_at": row["started_at"],
            "finished_at": row["finished_at"], "scope": "local_observer_only"}


def _event(db, row, kind, now, detail):
    db.execute("""INSERT OR IGNORE INTO alerts(occurrence_id,kind,created_at,detail)
                  VALUES(?,?,?,?)""", (row["occurrence_id"], kind, now, detail))


def _deadline_event(db, row, now):
    if row["finished_at"] is None and row["missed_at"] is None and now > row["due_at"]:
        _event(db, row, "DEADLINE_MISSED", now, _status(row, now))


def expect(path, spec, root, deadline, occurrence_id=None, now=None):
    if type(deadline) not in (float, int) or not math.isfinite(deadline):
        raise ValueError("deadline must be finite")
    spec = validate_contract(spec)
    root = str(Path(root).resolve())
    serialized = json.dumps(spec, sort_keys=True, separators=(",", ":"))
    if occurrence_id is None:
        occurrence_id = str(uuid.uuid4())
    if not isinstance(occurrence_id, str) or not 1 <= len(occurrence_id) <= 128 or not all(c.isascii() and (c.isalnum() or c in "-_.:") for c in occurrence_id):
        raise ValueError("occurrence id must use 1–128 ASCII letters, digits or -_.:")
    with _transaction(path) as db:
        current = _now(now)
        row = db.execute(f"SELECT * FROM {_OBSERVED} WHERE occurrence_id=?", (occurrence_id,)).fetchone()
        if row is not None:
            if (row["contract"], row["root"], row["due_at"]) != (serialized, root, deadline):
                raise ValueError("occurrence id already exists with a different contract or deadline")
            return _public(row, current)
        # Do not silently backdate expectations: a deadline must be registered prospectively.
        if deadline <= current:
            raise ValueError("new deadline must be in the future")
        db.execute("""INSERT INTO expectations(occurrence_id,job,due_at,registered_at,root,contract)
                      VALUES(?,?,?,?,?,?)""", (occurrence_id, spec["job"], deadline, current, root, serialized))
        return _public(_get(db, occurrence_id), current)


def begin(path, occurrence_id, now=None):
    with _transaction(path) as db:
        row = _get(db, occurrence_id)
        if row["started_at"] is not None:
            return _public(row, _now(now))
        spec = validate_contract(_load_json(row["contract"]))
        baseline = [snapshot(Path(row["root"]), c["path"]) for c in spec["checks"]]
        current = _now(now)
        if current < row["registered_at"]:
            raise ValueError("observer clock precedes registration")
        _check_deadline_clock(row, current)
        slot = db.execute("SELECT opens_at, schedule_id FROM schedule_slots WHERE occurrence_id=?",
                          (occurrence_id,)).fetchone()
        if slot is not None:
            if current < slot["opens_at"] or current >= row["due_at"]:
                raise ValueError("scheduled occurrence window is not active")
            if db.execute("""SELECT 1 FROM schedule_slots s JOIN expectations e USING(occurrence_id)
                             WHERE s.schedule_id=? AND e.started_at IS NOT NULL
                             AND e.finished_at IS NULL LIMIT 1""", (slot["schedule_id"],)).fetchone():
                raise ValueError("previous scheduled occurrence is unfinished")
        _deadline_event(db, row, current)
        db.execute("UPDATE expectations SET started_at=?, baseline=? WHERE occurrence_id=?",
                   (current, json.dumps(baseline), occurrence_id))
        return _public(_get(db, occurrence_id), current)


def finish(path, occurrence_id, exit_code, now=None, execution="REPORTED_EXIT"):
    if execution not in ("REPORTED_EXIT", "COMPLETED", "EXIT_ERROR", "TIMED_OUT", "START_ERROR"):
        raise ValueError("unsupported execution observation")
    if execution == "START_ERROR":
        if exit_code is not None:
            raise ValueError("start error cannot have an exit code")
    elif type(exit_code) is not int or not -2147483648 <= exit_code <= 2147483647:
        raise ValueError("exit code must be a 32-bit integer")
    if (execution == "COMPLETED" and exit_code != 0) or (execution == "EXIT_ERROR" and exit_code == 0):
        raise ValueError("execution and exit code disagree")
    with _transaction(path) as db:
        row = _get(db, occurrence_id)
        if row["finished_at"] is not None:
            old = json.loads(row["report"])
            if old["exit_code"] != exit_code or old["execution"] != execution:
                raise ValueError("occurrence already finished with a different exit code")
            return old
        if row["started_at"] is None:
            raise ValueError("begin must capture the baseline before the task runs")
        spec = validate_contract(_load_json(row["contract"]))
        try:
            baseline = _load_json(row["baseline"] or "null")
        except (ValueError, TypeError, RecursionError):
            raise ValueError("unreadable stored baseline") from None
        # A truncated baseline would silently drop configured checks in zip.
        if (not isinstance(baseline, list) or len(baseline) != len(spec["checks"])
                or not all(_valid_baseline(item) for item in baseline)):
            raise ValueError("stored baseline does not match configured checks")
        if now is not None:
            _now(now)
        checks = [verify(Path(row["root"]), c, b, now=now) for c, b in zip(spec["checks"], baseline)]
        current = _now(now)
        if current < row["started_at"]:
            raise ValueError("observer clock precedes start")
        _check_deadline_clock(row, current)
        statuses = {item["status"] for item in checks}
        verdict = (execution if execution in ("START_ERROR", "TIMED_OUT", "EXIT_ERROR")
                   else "EXIT_ERROR" if exit_code else "FAILED" if "FAILED" in statuses
                   else "UNKNOWN" if "UNKNOWN" in statuses else "VERIFIED")
        _deadline_event(db, row, current)
        late = current > row["due_at"]
        final_verdict = "VERIFIED_LATE" if late and verdict == "VERIFIED" else verdict
        report = {"schema_version": 1, "protocol_version": 1,
                  "run_id": str(uuid.uuid4()), "occurrence_id": occurrence_id,
                  "job": row["job"], "started_at": row["started_at"], "finished_at": current,
                  "due_at": row["due_at"], "late": late,
                  "execution": execution, "exit_code": exit_code,
                  "verdict": final_verdict, "checks": checks,
                  "scope": ("local_file_checks_with_reported_exit_code" if execution == "REPORTED_EXIT"
                            else "local_file_checks_with_observed_process")}
        data = json.dumps(report)
        db.execute("UPDATE expectations SET finished_at=?,report=? WHERE occurrence_id=?",
                   (current, data, occurrence_id))
        # Late evidence remains in history but must not satisfy the due command.
        db.execute("INSERT INTO runs VALUES(?,?,?,?,?)",
                   (report["run_id"], report["job"], current, final_verdict, data))
        if verdict != "VERIFIED":
            _event(db, row, "OUTCOME_NOT_VERIFIED", current, verdict)
        elif late:
            _event(db, row, "LATE_VERIFIED", current, "VERIFIED_LATE")
        return report


def abandon(path, occurrence_id, confirm_stopped=False, now=None):
    """Close an interrupted occurrence without claiming success.

    Only an operator who has checked that the original worker stopped may
    release its claim. A missed deadline alone is not evidence of termination.
    """
    if confirm_stopped is not True:
        raise ValueError("confirm the original worker has stopped before abandoning")
    with _transaction(path) as db:
        row = _get(db, occurrence_id)
        if row["finished_at"] is not None:
            old = json.loads(row["report"])
            if old["verdict"] == "ABANDONED":
                return old
            raise ValueError("occurrence already finished; cannot abandon")
        if row["started_at"] is None:
            raise ValueError("only a started occurrence can be abandoned")
        current = _now(now)
        if current < row["started_at"]:
            raise ValueError("observer clock precedes start")
        _check_deadline_clock(row, current)
        _deadline_event(db, row, current)
        report = {"schema_version": 1, "protocol_version": 1,
                  "run_id": str(uuid.uuid4()), "occurrence_id": occurrence_id,
                  "job": row["job"], "started_at": row["started_at"],
                  "finished_at": current, "due_at": row["due_at"],
                  "late": current > row["due_at"],
                  "execution": "OPERATOR_ABANDONED", "exit_code": None,
                  "verdict": "ABANDONED", "checks": [],
                  "scope": "operator_confirmed_stop_no_artifact_verification"}
        data = json.dumps(report)
        db.execute("UPDATE expectations SET finished_at=?, report=? WHERE occurrence_id=?",
                   (current, data, occurrence_id))
        db.execute("INSERT INTO runs VALUES(?,?,?,?,?)",
                   (report["run_id"], report["job"], current, "ABANDONED", data))
        _event(db, row, "OUTCOME_NOT_VERIFIED", current, "ABANDONED")
        return report


def scan(path, now=None):
    with _transaction(path) as db:
        current = _now(now)
        rows = db.execute(f"SELECT * FROM {_OBSERVED} WHERE finished_at IS NULL ORDER BY due_at, occurrence_id").fetchall()
        for row in rows:
            _deadline_event(db, row, current)
        return {"protocol_version": 1, "observed_at": current,
                "pending": [_public(row, current) for row in rows]}


def status(path, occurrence_id, now=None):
    with _transaction(path) as db:
        return _public(_get(db, occurrence_id), _now(now))


def alerts(path, after=0, limit=100):
    if type(after) is not int or not 0 <= after <= 2**63 - 1 or type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("invalid alert cursor or limit")
    with _transaction(path) as db:
        return [dict(row) for row in db.execute(
            """SELECT a.alert_id,a.occurrence_id,e.job,a.kind,a.created_at,a.detail
               FROM alerts a JOIN expectations e USING(occurrence_id)
               WHERE a.alert_id>? ORDER BY a.alert_id LIMIT ?""", (after, limit))]


def _consumer_name(name):
    if not isinstance(name, str) or not 1 <= len(name) <= 80 or not all(
            c.isascii() and (c.isalnum() or c in "-_.") for c in name):
        raise ValueError("consumer must use 1–80 ASCII letters, digits or -_.")
    return name


def consumer_cursor(path, consumer):
    """Read (without advancing) the named local output checkpoint."""
    name = _consumer_name(consumer)
    with _transaction(path) as db:
        row = db.execute("SELECT last_alert_id FROM alert_consumers WHERE consumer=?", (name,)).fetchone()
        return row[0] if row else 0


def checkpoint(path, consumer, alert_id):
    """Advance only after the local output was flushed; not remote delivery."""
    name = _consumer_name(consumer)
    if type(alert_id) is not int or not 1 <= alert_id <= 2**63 - 1:
        raise ValueError("checkpoint must identify an existing alert")
    with _transaction(path) as db:
        if not db.execute("SELECT 1 FROM alerts WHERE alert_id=?", (alert_id,)).fetchone():
            raise ValueError("checkpoint alert not found")
        db.execute("INSERT OR IGNORE INTO alert_consumers(consumer) VALUES(?)", (name,))
        db.execute("""UPDATE alert_consumers SET last_alert_id=MAX(last_alert_id,?)
                      WHERE consumer=?""", (alert_id, name))


def heartbeat(path, consumer, now=None):
    """Record completion of a local poll, not proof of subsequent liveness."""
    name = _consumer_name(consumer)
    current = _now(now)
    with _transaction(path) as db:
        db.execute("INSERT OR IGNORE INTO alert_consumers(consumer) VALUES(?)", (name,))
        db.execute("UPDATE alert_consumers SET last_poll_at=? WHERE consumer=?", (current, name))


def watch_health(path, consumer, max_age, now=None):
    name = _consumer_name(consumer)
    if type(max_age) not in (int, float) or not math.isfinite(max_age) or max_age <= 0:
        raise ValueError("max-age-seconds must be positive and finite")
    current = _now(now)
    with _transaction(path) as db:
        row = db.execute("SELECT * FROM alert_consumers WHERE consumer=?", (name,)).fetchone()
        last = row["last_poll_at"] if row else None
        age = current - last if last is not None else None
        state = ("NEVER_SEEN" if age is None else "CLOCK_SKEW" if age < 0
                 else "RECENT" if age <= max_age else "STALE")
        return {"consumer": name, "status": state, "last_poll_at": last,
                "age_seconds": age, "max_age_seconds": max_age,
                "last_alert_id": row["last_alert_id"] if row else 0,
                "scope": "local_poll_only_not_remote_delivery_or_live_process"}
