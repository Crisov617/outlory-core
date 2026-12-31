"""Bounded real-time Python sched producer + independent watch process.

No OS scheduler registration, remote calls, permanent service, or test data
retention. Run from any working directory using the repository Python.
"""
import json
import sched
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pilot():
    if not __debug__:
        raise SystemExit("This pilot requires assertions. Run without -O or PYTHONOPTIMIZE.")
    scratch = ROOT / ".outlory"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pilot-r3-", dir=scratch) as temp:
        folder = Path(temp)
        archive = folder / "outlory.pyz"
        contract = folder / "contract.json"
        artifact = folder / "report.json"
        db = folder / "schedule.sqlite3"
        subprocess.run([sys.executable, str(ROOT / "scripts/build_zipapp.py"),
                        "--output", str(archive)], check=True, capture_output=True)
        base = [sys.executable, str(archive), "--db", str(db)]

        def call(*args, expected=0):
            proc = subprocess.run(base + list(args), cwd=folder, capture_output=True, text=True, timeout=10)
            if proc.returncode != expected:
                raise RuntimeError(f"{args[0]} unexpected exit {proc.returncode}: {proc.stderr}\n{proc.stdout}")
            return json.loads(proc.stdout) if proc.stdout.strip() else None

        call("init", str(contract), "--job", "repo-health", "--artifact", artifact.name,
             "--preset", "report-json", "--minimum-items", "3", "--max-age-seconds", "60")
        # A generous 3-second cadence keeps the short actual-time pilot reproducible.
        interval = 3
        start = time.time() + .5
        first_due = start + interval
        call("schedule-create", str(contract), "--id", "pilot", "--first-due-at",
             datetime.fromtimestamp(first_due, timezone.utc).isoformat(),
             "--every-seconds", str(interval), "--count", "3")
        watcher = subprocess.Popen(base + ["watch", "--interval", ".15"], cwd=folder,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        results = {}
        producer = sched.scheduler(time.time, time.sleep)

        def first():
            results["normal"] = call("schedule-run", "pilot", "--", sys.executable,
                                     str(ROOT / "examples/repo_health_report.py"),
                                     "--repo", str(ROOT), "--out", str(artifact))
        def duplicate():
            results["duplicate"] = call("schedule-run", "pilot", "--", sys.executable,
                                        "-c", "open('duplicate-marker','w').write('bad')", expected=1)
        def stale():
            results["stale"] = call("schedule-run", "pilot", "--", sys.executable, "-c", "pass", expected=1)
        try:
            producer.enterabs(start+.25, 1, first)
            producer.enterabs(start+.8, 1, duplicate)
            # Intentionally no producer event in slot 2. Slot 3 runs but produces nothing.
            producer.enterabs(start+interval*2+.25, 1, stale)
            producer.run()
            deadline = time.monotonic() + 3
            observed = []
            while time.monotonic() < deadline:
                observed = call("alerts")
                if {x["kind"] for x in observed} >= {"DEADLINE_MISSED", "OUTCOME_NOT_VERIFIED"}:
                    break
                time.sleep(.1)
            assert results["normal"]["receipt"]["verdict"] == "VERIFIED"
            assert results["duplicate"]["status"] == "ALREADY_CLAIMED"
            assert not (folder/"duplicate-marker").exists()
            assert results["stale"]["receipt"]["verdict"] == "FAILED"
            # Give the independent process a chance to emit its persisted alerts.
            time.sleep(.3)
            watcher.terminate()
            stdout, stderr = watcher.communicate(timeout=5)
            if stderr:
                raise RuntimeError(stderr)
            events = [json.loads(line) for line in stdout.splitlines()]
            statuses = [x["status"] for x in call("schedule-show", "pilot")["slots"]]
            assert statuses == ["VERIFIED_ON_TIME", "MISSED_START", "FAILED"], statuses
            assert [x["kind"] for x in observed] == ["DEADLINE_MISSED", "OUTCOME_NOT_VERIFIED"], observed
            assert [x["kind"] for x in events] == ["DEADLINE_MISSED", "OUTCOME_NOT_VERIFIED"], events
            print(json.dumps({"scheduler": "Python stdlib sched (real wall-clock triggers)",
                              "observer": "separate foreground watch subprocess",
                              "plan_slots": statuses,
                              "duplicate_attempt": results["duplicate"]["status"],
                              "local_notifications": [x["kind"] for x in events],
                              "real_report": json.loads(artifact.read_text()),
                              "pilot_ok": True}, indent=2))
        finally:
            if watcher.poll() is None:
                watcher.terminate()
                try:
                    watcher.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    watcher.kill()
                    watcher.communicate()


if __name__ == "__main__":
    pilot()
