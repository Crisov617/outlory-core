"""Command-line entry point."""
import argparse
import json
import math
import sqlite3
import sys
import time
from pathlib import Path
from . import __version__, check_file, dashboard, demo, protocol, schedules
from .engine import audit_contract, load_contract, run_contract, validate_contract
from .store import record, history, due


def emit(value, pretty=True):
    # Keep UTF-8 output readable. Escape non-ASCII only when the selected
    # output encoding cannot represent it (for example a legacy Windows pipe).
    # Test encodability before printing so no partial JSON is written.
    indent = 2 if pretty else None
    rendered = json.dumps(value, indent=indent, ensure_ascii=False)
    try:
        rendered.encode(getattr(sys.stdout, "encoding", None) or "utf-8")
    except UnicodeEncodeError:
        rendered = json.dumps(value, indent=indent, ensure_ascii=True)
    print(rendered, flush=True)


def exit_for(verdict):
    return 0 if verdict == "VERIFIED" else 2 if verdict == "UNKNOWN" else 1


def observation_root(contract, selected):
    root = contract.parent if selected is None else selected.resolve()
    if not root.is_dir():
        raise ValueError("observation root must be an existing directory")
    return root


def main(argv=None):
    parser = argparse.ArgumentParser(prog="outlory", description="Verify actual local task artifacts, not just exit codes.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--db", type=Path, default=Path(".outlory/runs.sqlite3"))
    sub = parser.add_subparsers(dest="action", required=True)
    tour = sub.add_parser("demo", help="One-command offline fixture demo in a new directory")
    tour.add_argument("--directory", type=Path, default=Path("outlory-demo"))
    run = sub.add_parser("run", help="Run a trusted command and check its output files")
    run.add_argument("--root", type=Path, help="Explicit local artifact and command working directory; before contract")
    run.add_argument("contract", type=Path)
    run.add_argument("command", nargs=argparse.REMAINDER)
    init = sub.add_parser("init", help="Create a contract template without overwriting files")
    init.add_argument("contract", type=Path)
    init.add_argument("--job", required=True)
    init.add_argument("--artifact", required=True)
    init.add_argument("--preset", choices=("file", "report-json", "report-markdown"), default="file")
    init.add_argument("--minimum-items", type=int, default=1, help="Minimum items for report-json")
    init.add_argument("--max-age-seconds", type=float, default=86400, help="Maximum JSON generated_at or Markdown file mtime age")
    init.add_argument("--minimum-headings", type=int, default=2, help="Minimum ATX headings outside fenced code for report-markdown")
    audit = sub.add_parser("audit", help="Read existing artifacts without executing tasks or writing receipts")
    audit.add_argument("contract", type=Path)
    audit.add_argument("--root", type=Path, help="Explicit local artifact directory; contract stays separate")
    quick = sub.add_parser("check-file", help="Check one existing file without a contract or database")
    quick.add_argument("file", type=Path)
    quick.add_argument("--preset", choices=("auto", "file", "report-json", "report-markdown"), default="auto")
    quick.add_argument("--max-age-seconds", type=float, default=86400, help="Maximum output age (default 24 hours)")
    quick.add_argument("--minimum-items", type=int, default=1)
    quick.add_argument("--minimum-headings", type=int, default=2)
    sub.add_parser("templates", help="List built-in contract templates")
    hist = sub.add_parser("history", help="Read local run history")
    hist.add_argument("--job")
    hist.add_argument("--limit", type=int, default=20)
    deadline = sub.add_parser("due", help="Check whether a recent verified result exists")
    deadline.add_argument("--job", required=True)
    deadline.add_argument("--within-seconds", type=float, required=True)
    exp = sub.add_parser("expect", help="Register an occurrence before its deadline")
    exp.add_argument("contract", type=Path)
    exp.add_argument("--root", type=Path, help="Explicit local artifact directory")
    exp.add_argument("--due-at", required=True, help="ISO-8601 timestamp with timezone")
    exp.add_argument("--id", help="Stable caller-defined occurrence ID")
    for action in ("begin", "finish", "status"):
        cmd = sub.add_parser(action, help={"begin": "Capture the pre-task baseline",
                                           "finish": "Observe files and record external exit claim",
                                           "status": "Inspect one expected occurrence"}[action])
        cmd.add_argument("id")
        if action == "finish":
            cmd.add_argument("--exit-code", type=int, required=True)
    abandoned = sub.add_parser("abandon", help="Close an interrupted claim after confirming the worker stopped")
    abandoned.add_argument("id")
    abandoned.add_argument("--confirm-stopped", action="store_true", required=True)
    plan = sub.add_parser("schedule-create", help="Register a finite prospective recurring plan")
    plan.add_argument("contract", type=Path)
    plan.add_argument("--root", type=Path, help="Explicit local artifact and command working directory")
    plan.add_argument("--id", required=True)
    plan.add_argument("--first-due-at", required=True, help="ISO-8601 timestamp with timezone")
    plan.add_argument("--every-seconds", type=float, required=True)
    plan.add_argument("--count", type=int, required=True)
    extend_plan = sub.add_parser("schedule-extend", help="Append future slots at the original cadence")
    extend_plan.add_argument("id")
    extend_plan.add_argument("--additional-count", type=int, required=True)
    extend_plan.add_argument("--request-id", required=True, help="Stable idempotency key")
    show_plan = sub.add_parser("schedule-show", help="Show registered recurring slots and states")
    show_plan.add_argument("id")
    run_plan = sub.add_parser("schedule-run", help="Atomically claim the active slot and run a trusted command")
    run_plan.add_argument("id")
    run_plan.add_argument("command", nargs=argparse.REMAINDER)
    sub.add_parser("scan", help="Check overdue occurrences; persist deduplicated alerts")
    inbox = sub.add_parser("alerts", help="Read durable local alert inbox")
    inbox.add_argument("--after", type=int, default=0)
    inbox.add_argument("--limit", type=int, default=100)
    watch = sub.add_parser("watch", help="Poll deadlines and print local notifications (JSON lines)")
    watch.add_argument("--interval", type=float, default=5)
    watch.add_argument("--cycles", type=int, help="Stop after N scans; omitted means run until interrupted")
    start_cursor = watch.add_mutually_exclusive_group()
    start_cursor.add_argument("--after", type=int, default=None, help="Replay alerts with IDs greater than cursor")
    start_cursor.add_argument("--consumer", help="Resume a named local output checkpoint")
    health = sub.add_parser("watch-health", help="Inspect a named observer's most recent completed poll")
    health.add_argument("--consumer", required=True)
    health.add_argument("--max-age-seconds", type=float, default=30)
    dash = sub.add_parser("dashboard", help="Read-only local dashboard (127.0.0.1 only)")
    mode = dash.add_mutually_exclusive_group()
    mode.add_argument("--port", type=int, default=None, help="Loopback port (default 8765)")
    mode.add_argument("--export", type=Path, help="Write a new standalone HTML snapshot")
    dash.add_argument("--observer-max-age", type=float, default=30, help="Recent poll threshold in seconds")
    args = parser.parse_args(argv)
    try:
        if args.action == "demo":
            report, code = demo.run(args.directory), 0
        elif args.action == "run":
            contract = args.contract.resolve()
            command = args.command
            if command and command[0] == "--":
                command = command[1:]
            report = run_contract(load_contract(contract), observation_root(contract, args.root), command)
            record(args.db, report)
            code = exit_for(report["verdict"])
        elif args.action == "init":
            check = {"path": args.artifact, "fresh": True, "nonempty": True}
            if args.preset == "report-json":
                check.update({"required_keys": ["generated_at", "items"],
                              "content_changed": True, "min_items": {"items": args.minimum_items},
                              "timestamp_max_age_seconds": {"generated_at": args.max_age_seconds}})
            if args.preset == "report-markdown":
                check.update({"content_changed": True, "min_markdown_headings": args.minimum_headings,
                              "mtime_max_age_seconds": args.max_age_seconds})
            spec = validate_contract({"job": args.job, "timeout_seconds": 60, "checks": [check]})
            with args.contract.open("x", encoding="utf-8") as file:
                file.write(json.dumps(spec, indent=2) + "\n")
            report, code = {"contract": str(args.contract), "created": True}, 0
        elif args.action == "audit":
            contract = args.contract.resolve()
            report = audit_contract(load_contract(contract), observation_root(contract, args.root))
            code = 0 if report["verdict"] == "OBSERVED_PASS" else exit_for(report["verdict"])
        elif args.action == "check-file":
            report = check_file.inspect(args.file, args.preset, args.max_age_seconds,
                                        args.minimum_headings, args.minimum_items)
            code = 0 if report["verdict"] == "OBSERVED_PASS" else exit_for(report["verdict"])
        elif args.action == "templates":
            report, code = [
                {"preset": "file", "checks": ["exists", "nonempty", "fresh"]},
                {"preset": "report-json", "checks": ["exists", "nonempty", "fresh",
                    "content_changed", "required generated_at/items keys", "minimum items (array)", "generated_at timestamp age"]},
                {"preset": "report-markdown", "checks": ["exists", "nonempty", "fresh", "content_changed",
                    "UTF-8 ATX heading count outside fenced code", "file modification age"]}
            ], 0
        elif args.action == "history":
            if not 1 <= args.limit <= 1000:
                raise ValueError("limit must be 1–1000")
            report, code = history(args.db, args.job, args.limit), 0
        elif args.action == "due":
            if not math.isfinite(args.within_seconds) or args.within_seconds <= 0:
                raise ValueError("within-seconds must be positive and finite")
            report = due(args.db, args.job, args.within_seconds)
            code = 0 if report["status"] == "RECENT_VERIFIED" else 1
        elif args.action == "expect":
            contract = args.contract.resolve()
            report = protocol.expect(args.db, load_contract(contract), observation_root(contract, args.root),
                                     protocol.parse_deadline(args.due_at), args.id)
            code = 0
        elif args.action == "begin":
            report, code = protocol.begin(args.db, args.id), 0
        elif args.action == "finish":
            report = protocol.finish(args.db, args.id, args.exit_code)
            code = exit_for(report["verdict"])
        elif args.action == "status":
            report, code = protocol.status(args.db, args.id), 0
        elif args.action == "abandon":
            report = protocol.abandon(args.db, args.id, args.confirm_stopped)
            code = 0  # operation succeeded, task verdict remains ABANDONED
        elif args.action == "schedule-create":
            contract = args.contract.resolve()
            report = schedules.create(args.db, args.id, load_contract(contract), observation_root(contract, args.root),
                                      protocol.parse_deadline(args.first_due_at), args.every_seconds, args.count)
            code = 0
        elif args.action == "schedule-extend":
            report, code = schedules.extend(args.db, args.id, args.additional_count, args.request_id), 0
        elif args.action == "schedule-show":
            report, code = schedules.status(args.db, args.id), 0
        elif args.action == "schedule-run":
            command = args.command
            if command and command[0] == "--":
                command = command[1:]
            report = schedules.run_slot(args.db, args.id, command)
            code = exit_for(report["receipt"]["verdict"]) if report["status"] == "FINISHED" else 1
        elif args.action == "scan":
            report = protocol.scan(args.db)
            code = int(any(item["status"] in ("MISSED_START", "OVERDUE_RUNNING") for item in report["pending"]))
        elif args.action == "alerts":
            report, code = protocol.alerts(args.db, args.after, args.limit), 0
        elif args.action == "watch-health":
            report = protocol.watch_health(args.db, args.consumer, args.max_age_seconds)
            code = 0 if report["status"] == "RECENT" else 1
        elif args.action == "dashboard":
            if args.export is not None:
                report, code = {"exported": str(dashboard.export(args.db, args.export, args.observer_max_age)),
                                "scope": "read_only_snapshot"}, 0
            else:
                dashboard.serve(args.db, 8765 if args.port is None else args.port, args.observer_max_age)
                return 0
        else:
            if not math.isfinite(args.interval) or not .1 <= args.interval <= 3600:
                raise ValueError("watch interval must be between 0.1 and 3600 seconds")
            if args.cycles is not None and args.cycles < 1:
                raise ValueError("watch cycles must be positive")
            if args.after is not None and args.after < 0:
                raise ValueError("alert cursor must be nonnegative")
            cursor = (protocol.consumer_cursor(args.db, args.consumer)
                      if args.consumer is not None else args.after or 0)
            cycles = 0
            while args.cycles is None or cycles < args.cycles:
                protocol.scan(args.db)
                # Replay all unread events in bounded batches.
                while True:
                    batch = protocol.alerts(args.db, cursor, 100)
                    if not batch:
                        break
                    for alert in batch:
                        emit({"type": "local_alert", **alert}, pretty=False)
                        cursor = alert["alert_id"]
                        if args.consumer is not None:
                            protocol.checkpoint(args.db, args.consumer, cursor)
                if args.consumer is not None:
                    protocol.heartbeat(args.db, args.consumer)
                cycles += 1
                if args.cycles is None or cycles < args.cycles:
                    time.sleep(args.interval)
            return 0
    except (ValueError, OSError, sqlite3.Error, RuntimeError) as exc:
        print("Outlory: " + str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    emit(report)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
