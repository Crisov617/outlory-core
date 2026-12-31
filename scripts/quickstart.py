"""Create an isolated, real local quickstart with receipts and an HTML view.

Runs the project's existing regression workflow, simulates two safe faults,
writes only to .outlory, and leaves no background process.
"""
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


def main():
    if not __debug__:
        raise SystemExit("This pilot requires assertions. Run without -O or PYTHONOPTIMIZE.")
    scratch = ROOT / ".outlory"
    scratch.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="quickstart-", dir=scratch))
    archive, db, contract = folder / "outlory.pyz", folder / "demo.sqlite3", folder / "contract.json"
    artifact, view = folder / "ci-report.json", folder / "dashboard.html"
    subprocess.run([sys.executable, str(ROOT / "scripts/build_zipapp.py"),
                    "--output", str(archive)], check=True, capture_output=True)
    base = [sys.executable, str(archive), "--db", str(db)]

    def call(*args, expected=0):
        result = subprocess.run(base + list(args), cwd=folder, text=True,
                                capture_output=True, timeout=100)
        if result.returncode != expected:
            raise RuntimeError(f"{args[0]} exit {result.returncode}: {result.stderr} {result.stdout}")
        return result.stdout if args[0] == "watch" else json.loads(result.stdout)

    call("init", str(contract), "--job", "ci-regression-suite", "--artifact", artifact.name,
         "--preset", "report-json", "--minimum-items", "5", "--max-age-seconds", "300")
    call("schedule-create", str(contract), "--id", "hourly-ci", "--first-due-at",
         iso(time.time() + 50), "--every-seconds", "3600", "--count", "3")
    normal = call("schedule-run", "hourly-ci", "--", sys.executable,
                  str(ROOT / "scripts/ci_report.py"), "--out", str(artifact))
    assert normal["receipt"]["verdict"] == "VERIFIED"
    actual_report = json.loads(artifact.read_text())
    assert actual_report["suite_passed"] is True
    # A separate isolated demonstration plan, same file, no new output despite exit zero.
    stale_spec = folder / "stale.json"
    spec = json.loads(contract.read_text())
    spec["job"] = "stale-report"
    stale_spec.write_text(json.dumps(spec), encoding="utf-8")
    call("schedule-create", str(stale_spec), "--id", "demo-stale", "--first-due-at",
         iso(time.time() + 40), "--every-seconds", "60", "--count", "1")
    stale = call("schedule-run", "demo-stale", "--", sys.executable, "-c", "pass", expected=1)["receipt"]
    assert stale["verdict"] == "FAILED"
    # Independently registered task never starts.
    missed_spec = folder / "missed.json"
    spec = json.loads(contract.read_text())
    spec["job"] = "missed-report"
    missed_spec.write_text(json.dumps(spec), encoding="utf-8")
    deadline = time.time() + .4
    call("expect", str(missed_spec), "--id", "demo-missed", "--due-at", iso(deadline))
    time.sleep(max(0, deadline + .15 - time.time()))
    line = call("watch", "--consumer", "quickstart", "--cycles", "1")
    alerts = [json.loads(row) for row in line.splitlines()]
    assert [a["detail"] for a in alerts] == ["FAILED", "MISSED_START"], alerts
    call("dashboard", "--export", str(view))
    print(json.dumps({"quickstart_passed": True, "folder": str(folder),
                      "database": str(db), "html": str(view),
                      "verified_real_tests": actual_report["items"][0]["value"],
                      "unchanged_artifact_verdict": stale["verdict"],
                      "persisted_alerts": [a["detail"] for a in alerts],
                      "scope": "local demo; no external Agent or hosted delivery"}, indent=2))
    print(f"Live view on a host that allows local listening:\n  {sys.executable!r} {str(archive)!r} --db {str(db)!r} dashboard", flush=True)


if __name__ == "__main__":
    main()
