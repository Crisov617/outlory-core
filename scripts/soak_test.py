"""Opt-in foreground seven-day Make/Git trial with a separate local observer.

The default 168 hourly slots take seven days. Only local test output is written
under .outlory; no service is installed. Ctrl-C stops the trial.
"""
import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def trial(slots, interval, poll, run_dir=None):
    if os.name != "posix" or not shutil.which("make"):
        raise ValueError("trial requires POSIX and make")
    scratch = ROOT / ".outlory"
    scratch.mkdir(exist_ok=True)
    if run_dir is None:
        folder = Path(tempfile.mkdtemp(prefix="soak-", dir=scratch))
    else:
        folder = Path(run_dir).resolve()
        if folder.parent != scratch.resolve() or not folder.name.startswith("soak-live-") or not folder.is_dir():
            raise ValueError("run directory must be a new local soak-live directory under .outlory")
        # Claim exactly once. Never resume or overwrite previous evidence.
        with (folder / "started.lock").open("x", encoding="utf-8") as lock:
            lock.write("started\n")
    print(f"Local trial data: {folder}", flush=True)
    archive, db = folder / "outlory.pyz", folder / "trial.sqlite3"
    contract, artifact = folder / "contract.json", folder / "report.json"
    output, errors = folder / "observer.jsonl", folder / "observer.stderr"
    events_path, summary_path = folder / "producer.jsonl", folder / "summary.json"
    subprocess.run([sys.executable, str(ROOT / "scripts/build_zipapp.py"),
                    "--output", str(archive)], check=True, capture_output=True)
    base = [sys.executable, str(archive), "--db", str(db)]
    env = dict(os.environ, REPORT_PYTHON=sys.executable,
               REPORT_SCRIPT=str(ROOT / "examples/repo_health_report.py"),
               REPORT_REPO=str(ROOT), REPORT_OUT=str(artifact))
    make_report = [shutil.which("make"), "-f", str(ROOT / "examples/Makefile.outlory"), "report"]
    observer = None
    complete = False
    started_at = time.time()
    last_heartbeat = 0
    def update_runner():
        nonlocal last_heartbeat
        now = time.time()
        if (folder / "STOP").exists():
            raise KeyboardInterrupt
        if now - last_heartbeat >= 30 or last_heartbeat == 0:
            value = {"pid": os.getpid(), "at": now, "scope": "last_runner_activity_not_liveness"}
            temporary = folder / "runner-heartbeat.tmp"
            temporary.write_text(json.dumps(value) + "\n", encoding="utf-8")
            temporary.replace(folder / "runner-heartbeat.json")
            last_heartbeat = now

    def wait_until(when):
        while True:
            update_runner()
            remaining = when - time.time()
            if remaining <= 0:
                return
            time.sleep(min(1, remaining))

    def call(*args, codes=(0,)):
        result = subprocess.run(base + list(args), cwd=folder, env=env,
                                capture_output=True, text=True, timeout=90)
        if result.returncode not in codes:
            raise RuntimeError(f"{args[0]} exit {result.returncode}: {result.stderr} {result.stdout}")
        return json.loads(result.stdout)

    def log(value):
        with events_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(value) + "\n")
        print(json.dumps(value), flush=True)

    def launch_observer():
        with output.open("a", encoding="utf-8") as out, errors.open("a", encoding="utf-8") as err:
            return subprocess.Popen(base + ["watch", "--consumer", "soak",
                                    "--interval", str(poll)], cwd=folder, env=env,
                                    stdout=out, stderr=err)

    def stop_observer(proc):
        if proc and proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if proc and proc.returncode != 130:
            raise RuntimeError(f"observer exited unexpectedly: {proc.returncode}")

    try:
        update_runner()
        call("init", str(contract), "--job", "soak-make-git", "--artifact", artifact.name,
             "--preset", "report-json", "--minimum-items", "3",
             "--max-age-seconds", str(max(60, interval)))
        start = time.time() + .5
        due_at = datetime.fromtimestamp(start + interval, timezone.utc).isoformat()
        call("schedule-create", str(contract), "--id", "soak", "--first-due-at", due_at,
             "--every-seconds", str(interval), "--count", str(slots))
        observer = launch_observer()
        restart_at = None
        for slot in range(1, slots + 1):
            opens = start + interval * (slot - 1)
            deadline = opens + interval
            wait_until(opens + .2)
            if slot == 5:
                stop_observer(observer)
                observer = None
                log({"slot": slot, "action": "planned_observer_offline_and_skipped_worker"})
                wait_until(deadline + .15)
                restart_at = time.time()
                observer = launch_observer()
                continue
            if slot == 2:
                log({"slot": slot, "action": "planned_skip"})
                continue
            if time.time() >= deadline:
                log({"slot": slot, "action": "unexpected_window_missed"})
                continue
            if observer.poll() is not None:
                raise RuntimeError("observer stopped unexpectedly")
            update_runner()
            result = call("schedule-run", "soak", "--",
                          *([sys.executable, "-c", "pass"] if slot == 4 else make_report),
                          codes=(0, 1, 2))
            log({"slot": slot, "action": "planned_stale" if slot == 4 else "make_report",
                 "status": result.get("receipt", {}).get("verdict", result["status"])})
        wait_until(start + slots * interval + poll * 2 + .2)
        stop_observer(observer)
        observer = None
        plan = call("schedule-show", "soak")
        alerts = call("alerts")
        printed = [json.loads(line) for line in output.read_text().splitlines()]
        expected = ["MISSED_START" if i in (2, 5) else "FAILED" if i == 4 else "VERIFIED_ON_TIME"
                    for i in range(1, slots + 1)]
        actual = [s["status"] for s in plan["slots"]]
        id_match = [e["alert_id"] for e in printed] == [e["alert_id"] for e in alerts]
        expected_details = ["MISSED_START", "FAILED", "MISSED_START"]
        by_slot = {s["occurrence_id"]: s for s in plan["slots"]}
        delays = []
        for event in alerts:
            slot = by_slot[event["occurrence_id"]]
            detected_from = (restart_at if slot["slot"] == 5 else slot["finished_at"]
                             if event["kind"] == "OUTCOME_NOT_VERIFIED" else slot["due_at"])
            delays.append({"slot": slot["slot"], "seconds": round(event["created_at"] - detected_from, 3)})
        delay_ok = all(0 <= e["seconds"] <= 2 * poll + 2 for e in delays)
        summary = {"completed": True, "passed": actual == expected and id_match and delay_ok
                   and [e["detail"] for e in alerts] == expected_details,
                   "started_at": started_at, "elapsed_seconds": round(time.time() - started_at, 3),
                   "slots": slots, "expected": expected, "actual": actual, "alert_count": len(alerts),
                   "unique_output_matches_inbox": id_match, "detection_delays_seconds": delays,
                   "delay_target_seconds": 2 * poll + 2, "scope": "local observer only"}
        summary_path.write_text(json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary, indent=2), flush=True)
        complete = True
        return 0 if summary["passed"] else 1
    finally:
        try:
            if observer is not None:
                stop_observer(observer)
        finally:
            if not complete:
                summary_path.write_text(json.dumps({"completed": False, "passed": False,
                                                    "started_at": started_at, "scope": "partial local trial"}, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slots", type=int, default=168)
    parser.add_argument("--interval", type=float, default=3600)
    parser.add_argument("--poll", type=float, default=5)
    parser.add_argument("--confirm-long-run", action="store_true")
    parser.add_argument("--run-dir", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 6 <= args.slots <= 168 or not 3 <= args.interval <= 3600 or not .1 <= args.poll <= min(5, args.interval / 3):
        parser.error("slots 6–168, interval 3–3600 seconds, poll .1–min(5, interval/3)")
    if args.slots * args.interval > 3600 and not args.confirm_long_run:
        parser.error("long foreground run requires --confirm-long-run (no service is installed)")
    try:
        raise SystemExit(trial(args.slots, args.interval, args.poll, args.run_dir))
    except KeyboardInterrupt:
        raise SystemExit(130)
