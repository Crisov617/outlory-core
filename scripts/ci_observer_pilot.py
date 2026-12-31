"""Bounded prospective local CI workflow and separate observer (no OS changes)."""
import json
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def pilot():
    if not __debug__:
        raise SystemExit("This pilot requires assertions. Run without -O or PYTHONOPTIMIZE.")
    scratch = ROOT / ".outlory"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ci-observer-pilot-", dir=scratch) as temp:
        folder = Path(temp)
        app, db, contract = folder / "outlory.pyz", folder / "monitor.sqlite3", folder / "contract.json"
        artifact = folder / "ci-report.json"
        subprocess.run([sys.executable, str(ROOT / "scripts/build_zipapp.py"), "--output", str(app)],
                       check=True, capture_output=True, timeout=20)
        base = [sys.executable, str(app), "--db", str(db)]

        def call(*args, expected=0):
            p = subprocess.run(base + list(args), cwd=folder, capture_output=True, text=True, timeout=100)
            if p.returncode != expected:
                raise RuntimeError(f"{args[0]} exit {p.returncode}: {p.stdout} {p.stderr}")
            return json.loads(p.stdout)

        call("init", str(contract), "--job", "ci-report", "--artifact", artifact.name,
             "--preset", "report-json", "--minimum-items", "5", "--max-age-seconds", "120")
        # Two prospective, non-overlapping slots. Longer duration than measured CI.
        cadence = 14
        start = time.time() + .25
        due = start + cadence
        call("schedule-create", str(contract), "--id", "two-ci", "--first-due-at", iso(due),
             "--every-seconds", str(cadence), "--count", "2")
        # Independent absent task: register, intentionally never start.
        call("expect", str(contract), "--id", "omitted-ci", "--due-at", iso(time.time()+2))
        watcher = subprocess.Popen(base + ["watch", "--consumer", "ci-pilot", "--interval", ".2"],
                                   cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        reports = []
        try:
            for when in (start, due + .25):
                time.sleep(max(0, when - time.time()))
                response = call("schedule-run", "two-ci", "--", sys.executable,
                                str(ROOT / "scripts/ci_report.py"), "--out", str(artifact))
                assert response["receipt"]["verdict"] == "VERIFIED"
                report = json.loads(artifact.read_text())
                assert report["suite_passed"] and report["items"][0]["value"] > 0
                reports.append(report["items"][0]["value"])
            # A separate post-run claim, process exits zero but file never changes.
            call("expect", str(contract), "--id", "unchanged-ci", "--due-at", iso(time.time()+10))
            call("begin", "unchanged-ci")
            result = subprocess.run([sys.executable, "-c", "pass"], cwd=folder, timeout=5)
            stale = call("finish", "unchanged-ci", "--exit-code", str(result.returncode), expected=1)
            assert stale["verdict"] == "FAILED"
            end = time.monotonic() + 3
            while time.monotonic() < end:
                alerts = call("alerts")
                if len(alerts) == 2:
                    break
                time.sleep(.1)
            time.sleep(.3)
            watcher.terminate()
            out, err = watcher.communicate(timeout=5)
            assert not err, err
            events = [json.loads(line) for line in out.splitlines()]
            slots = [slot["status"] for slot in call("schedule-show", "two-ci")["slots"]]
            assert slots == ["VERIFIED_ON_TIME"] * 2, slots
            assert [e["detail"] for e in events] == ["MISSED_START", "FAILED"], events
            assert [e["alert_id"] for e in events] == [e["alert_id"] for e in alerts]
            health = call("watch-health", "--consumer", "ci-pilot", "--max-age-seconds", "10")
            assert health["status"] == "RECENT"
            passive = call("check-file", str(artifact))
            assert passive["verdict"] == "OBSERVED_PASS"
            print(json.dumps({"pilot_passed": True, "scope": "real own-project CI; not external user",
                              "actual_tests_per_report": reports, "recurring_slots": slots,
                              "independent_alerts": [e["detail"] for e in events],
                              "static_check": passive["verdict"], "observer_recent_poll": True,
                              "note": "two intentionally induced faults; no OS schedule or service"}, indent=2))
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
