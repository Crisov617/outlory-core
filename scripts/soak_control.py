"""Start, inspect or request stop of ONE bounded local seven-day trial.

No login item, launchd, cron, sleep-setting changes, remote service or auto
restart. The child is a normal detached local process, not a managed daemon.
"""
import argparse
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT / ".outlory"
POINTER = SCRATCH / "weekly-trial.json"


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def folder_of(pointer):
    name = pointer["folder"]
    if not isinstance(name, str) or not name.startswith("soak-live-") or Path(name).name != name:
        raise ValueError("invalid local trial pointer")
    folder = (SCRATCH / name).resolve()
    if folder.parent != SCRATCH.resolve() or not folder.is_dir():
        raise ValueError("trial folder missing or invalid")
    return folder


def describe():
    pointer = read_json(POINTER)
    if pointer is None:
        return {"status": "NOT_STARTED"}
    folder = folder_of(pointer)
    summary = read_json(folder / "summary.json")
    runner = read_json(folder / "runner-heartbeat.json")
    age = None if runner is None else time.time() - runner["at"]
    if summary is not None:
        state = "PASSED" if summary.get("completed") and summary.get("passed") else "NOT_PASSED"
    elif (folder / "STOP").exists():
        state = "STOP_REQUESTED"
    elif age is None:
        state = "STARTING_OR_UNCONFIRMED"
    elif 0 <= age <= 120:
        state = "RECENT_RUNNER_ACTIVITY"
    else:
        state = "STALE_OR_CLOCK_SKEW"
    return {"status": state, "folder": str(folder), "pid": pointer["pid"],
            "started_at": pointer["started_at"], "expected_duration_hours": 168,
            "last_runner_activity_age_seconds": age, "summary": summary,
            "scope": "local activity only; not proof of live process or seven-day success"}


def start():
    SCRATCH.mkdir(exist_ok=True)
    with (SCRATCH / "weekly-control.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = read_json(POINTER)
        if previous is not None and read_json(folder_of(previous) / "summary.json") is None:
            raise ValueError("a prior trial is unfinished or unconfirmed; inspect/stop it before starting another")
        folder = Path(tempfile.mkdtemp(prefix="soak-live-", dir=SCRATCH))
        with (folder / "runner.log").open("x", encoding="utf-8") as log:
            child = subprocess.Popen([sys.executable, str(ROOT / "scripts/soak_test.py"),
                                      "--confirm-long-run", "--run-dir", str(folder)],
                                     cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log,
                                     stderr=subprocess.STDOUT, start_new_session=True,
                                     close_fds=True)
        pointer = {"folder": folder.name, "pid": child.pid, "started_at": time.time()}
        tmp = POINTER.with_suffix(".tmp")
        tmp.write_text(json.dumps(pointer) + "\n", encoding="utf-8")
        tmp.replace(POINTER)
        # Check startup without waiting through the trial. Early exit is honest.
        for _ in range(40):
            if child.poll() is not None or (folder / "runner-heartbeat.json").exists():
                break
            time.sleep(.1)
        if child.poll() is not None:
            raise RuntimeError(f"trial exited early ({child.returncode}); inspect {folder / 'runner.log'}")
        return describe()


def stop():
    SCRATCH.mkdir(exist_ok=True)
    with (SCRATCH / "weekly-control.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        pointer = read_json(POINTER)
        if pointer is None:
            return {"status": "NOT_STARTED"}
        folder = folder_of(pointer)
        if read_json(folder / "summary.json") is None:
            # No PID signal: a reused PID must never terminate an unrelated process.
            (folder / "STOP").touch(exist_ok=True)
        return describe()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "status", "stop"))
    parser.add_argument("--confirm-long-run", action="store_true")
    args = parser.parse_args()
    if args.action == "start" and not args.confirm_long_run:
        parser.error("start requires --confirm-long-run; may run for seven days")
    try:
        result = start() if args.action == "start" else stop() if args.action == "stop" else describe()
    except (ValueError, RuntimeError, OSError, json.JSONDecodeError) as exc:
        print(f"Outlory trial: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
