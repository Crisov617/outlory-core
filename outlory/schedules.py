"""Finite prospective recurring local task plans and atomic worker claims.

A plan registers every occurrence in one transaction before its first deadline.
No scheduler is installed by this module. A caller (cron, launchd, Python sched,
etc.) invokes run_slot; a separate scan/watch can detect unstarted occurrences.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from . import protocol
from .engine import _load_json, execute_command, snapshot, validate_contract

MAX_SLOTS = 366
MAX_TOTAL_SLOTS = 3660


def _valid_id(value):
    return isinstance(value, str) and 1 <= len(value) <= 80 and all(
        c.isascii() and (c.isalnum() or c in "-_.") for c in value)


def _describe(db, plan, current):
    rows = db.execute(f"""SELECT e.*, s.slot, s.opens_at FROM schedule_slots s
                         JOIN {protocol._OBSERVED} e USING(occurrence_id)
                         WHERE s.schedule_id=? ORDER BY s.slot""",
                      (plan["schedule_id"],)).fetchall()
    slots = [{**protocol._public(row, current), "slot": row["slot"],
              "opens_at": row["opens_at"]} for row in rows]
    return {"schedule_id": plan["schedule_id"], "job": plan["job"],
            "first_due_at": plan["first_due_at"], "every_seconds": plan["every_seconds"],
            "count": plan["count"], "registered_at": plan["registered_at"],
            "slots": slots, "scope": "finite_local_schedule"}


def create(path, schedule_id, spec, root, first_due_at, every_seconds, count, now=None):
    if not _valid_id(schedule_id):
        raise ValueError("schedule id must use 1–80 ASCII letters, digits or -_.")
    if type(count) is not int or not 1 <= count <= MAX_SLOTS:
        raise ValueError(f"schedule count must be between 1 and {MAX_SLOTS}")
    if type(every_seconds) not in (int, float) or not 1 <= every_seconds <= 366 * 86400 or not math.isfinite(every_seconds):
        raise ValueError("every-seconds must be between 1 and 31622400")
    if type(first_due_at) not in (int, float) or not math.isfinite(first_due_at):
        raise ValueError("first deadline must be finite")
    spec = validate_contract(spec)
    contract = json.dumps(spec, sort_keys=True, separators=(",", ":"))
    root = str(Path(root).resolve())
    with protocol._transaction(path) as db:
        current = protocol._now(now)
        old = db.execute("SELECT * FROM schedules WHERE schedule_id=?", (schedule_id,)).fetchone()
        identity = (first_due_at, every_seconds, count, root, contract)
        if old is not None:
            added = db.execute("SELECT COALESCE(SUM(additional_count),0) FROM schedule_extensions WHERE schedule_id=?",
                               (schedule_id,)).fetchone()[0]
            if identity != (old["first_due_at"], old["every_seconds"], old["count"] - added, old["root"], old["contract"]):
                raise ValueError("schedule id already exists with a different plan")
            return _describe(db, old, current)
        if first_due_at <= current:
            raise ValueError("new schedule must have a future first deadline")
        last_due = first_due_at + (count - 1) * every_seconds
        if not math.isfinite(last_due) or last_due > 253402300799:
            raise ValueError("last deadline is out of supported range")
        db.execute("INSERT INTO schedules VALUES(?,?,?,?,?,?,?,?)",
                   (schedule_id, spec["job"], first_due_at, every_seconds, count, current, root, contract))
        # Reuse each preceding deadline exactly. Subtracting a fractional
        # interval from the next deadline can leave a gap or overlap.
        opens_at = first_due_at - every_seconds
        for slot in range(1, count + 1):
            ident = f"{schedule_id}:slot:{slot:04d}"
            deadline = first_due_at + (slot - 1) * every_seconds
            db.execute("""INSERT INTO expectations(occurrence_id,job,due_at,registered_at,root,contract)
                          VALUES(?,?,?,?,?,?)""", (ident, spec["job"], deadline, current, root, contract))
            db.execute("INSERT INTO schedule_slots VALUES(?,?,?,?)",
                       (ident, schedule_id, slot, opens_at))
            opens_at = deadline
        plan = db.execute("SELECT * FROM schedules WHERE schedule_id=?", (schedule_id,)).fetchone()
        return _describe(db, plan, current)


def extend(path, schedule_id, additional_count, request_id, now=None):
    """Append future slots at the original cadence, idempotently per request."""
    if not _valid_id(schedule_id) or not _valid_id(request_id):
        raise ValueError("schedule and request IDs must use 1–80 ASCII letters, digits or -_.")
    if type(additional_count) is not int or not 1 <= additional_count <= MAX_SLOTS:
        raise ValueError(f"additional count must be between 1 and {MAX_SLOTS}")
    with protocol._transaction(path) as db:
        current = protocol._now(now)
        plan = db.execute("SELECT * FROM schedules WHERE schedule_id=?", (schedule_id,)).fetchone()
        if plan is None:
            raise ValueError("unknown schedule id")
        old = db.execute("SELECT additional_count FROM schedule_extensions WHERE schedule_id=? AND request_id=?",
                         (schedule_id, request_id)).fetchone()
        if old is not None:
            if old[0] != additional_count:
                raise ValueError("extension request already exists with a different count")
            return _describe(db, plan, current)
        old_count = plan["count"]
        total = old_count + additional_count
        interval = plan["every_seconds"]
        first_due = plan["first_due_at"]
        if total > MAX_TOTAL_SLOTS:
            raise ValueError(f"schedule total cannot exceed {MAX_TOTAL_SLOTS} slots")
        if first_due + old_count * interval <= current:
            raise ValueError("next deadline has passed; register a new future plan after reviewing the gap")
        if current < plan["registered_at"]:
            raise ValueError("observer clock precedes schedule registration")
        last_due = first_due + (total - 1) * interval
        if not math.isfinite(last_due) or last_due > 253402300799:
            raise ValueError("last deadline is out of supported range")
        opens_at = first_due + (old_count - 1) * interval
        for slot in range(old_count + 1, total + 1):
            ident = f"{schedule_id}:slot:{slot:04d}"
            deadline = first_due + (slot - 1) * interval
            db.execute("""INSERT INTO expectations(occurrence_id,job,due_at,registered_at,root,contract)
                          VALUES(?,?,?,?,?,?)""",
                       (ident, plan["job"], deadline, current, plan["root"], plan["contract"]))
            db.execute("INSERT INTO schedule_slots VALUES(?,?,?,?)",
                       (ident, schedule_id, slot, opens_at))
            opens_at = deadline
        db.execute("UPDATE schedules SET count=? WHERE schedule_id=?", (total, schedule_id))
        db.execute("INSERT INTO schedule_extensions VALUES(?,?,?,?)",
                   (schedule_id, request_id, additional_count, current))
        plan = db.execute("SELECT * FROM schedules WHERE schedule_id=?", (schedule_id,)).fetchone()
        return _describe(db, plan, current)


def status(path, schedule_id, now=None):
    with protocol._transaction(path) as db:
        plan = db.execute("SELECT * FROM schedules WHERE schedule_id=?", (schedule_id,)).fetchone()
        if plan is None:
            raise ValueError("unknown schedule id")
        return _describe(db, plan, protocol._now(now))


def claim(path, schedule_id, now=None):
    """Atomically claim the one active slot. Never retry or overlap a worker."""
    with protocol._transaction(path) as db:
        plan = db.execute("SELECT * FROM schedules WHERE schedule_id=?", (schedule_id,)).fetchone()
        if plan is None:
            raise ValueError("unknown schedule id")
        current = protocol._now(now)
        if current < plan["registered_at"]:
            raise ValueError("observer clock precedes schedule registration")
        row = db.execute(f"""SELECT e.*, s.slot FROM schedule_slots s
                           JOIN {protocol._OBSERVED} e USING(occurrence_id)
                           WHERE s.schedule_id=? AND s.opens_at<=? AND e.due_at>?
                           ORDER BY s.slot LIMIT 1""", (schedule_id, current, current)).fetchone()
        if row is None:
            return {"schedule_id": schedule_id, "status": "NO_ACTIVE_SLOT"}
        public = {"schedule_id": schedule_id, "occurrence_id": row["occurrence_id"], "slot": row["slot"]}
        if current < row["registered_at"]:
            raise ValueError("observer clock precedes occurrence registration")
        if row["started_at"] is not None:
            return {**public, "status": "ALREADY_CLAIMED"}
        protocol._check_deadline_clock(row, current)
        # Prevent prior unfinished runs from racing over the same output paths.
        previous = db.execute("""SELECT 1 FROM schedule_slots s JOIN expectations e USING(occurrence_id)
                                 WHERE s.schedule_id=? AND e.started_at IS NOT NULL
                                 AND e.finished_at IS NULL LIMIT 1""", (schedule_id,)).fetchone()
        if previous is not None:
            return {**public, "status": "PREVIOUS_UNFINISHED"}
        spec = validate_contract(_load_json(row["contract"]))
        baseline = [snapshot(Path(row["root"]), check["path"]) for check in spec["checks"]]
        observed = protocol._now(now)
        if observed >= row["due_at"]:
            return {**public, "status": "WINDOW_CLOSED"}
        if observed < current:
            raise ValueError("observer clock moved backwards")
        db.execute("UPDATE expectations SET started_at=?, baseline=? WHERE occurrence_id=?",
                   (observed, json.dumps(baseline), row["occurrence_id"]))
        return {**public, "status": "CLAIMED", "root": row["root"], "contract": spec}


def run_slot(path, schedule_id, command):
    if not command:
        raise ValueError("A trusted command must follow --")
    claimed = claim(path, schedule_id)
    if claimed["status"] != "CLAIMED":
        return claimed
    execution, returncode = execute_command(Path(claimed["root"]), command,
                                            claimed["contract"].get("timeout_seconds", 60))
    receipt = protocol.finish(path, claimed["occurrence_id"], returncode, execution=execution)
    return {"schedule_id": schedule_id, "slot": claimed["slot"], "status": "FINISHED",
            "receipt": receipt}
