"""One bounded end-to-end pilot against the current local Git repository."""
import json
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
    with tempfile.TemporaryDirectory(prefix="pilot-r2-", dir=scratch) as temp:
        root = Path(temp)
        contract = root / "contract.json"
        artifact = root / "repo-report.json"
        db = root / "monitor.sqlite3"
        archive = root / "outlory.pyz"
        subprocess.run([sys.executable, str(ROOT / "scripts/build_zipapp.py"),
                        "--output", str(archive)], check=True, capture_output=True)
        contract.write_text(json.dumps({"job": "repo-health", "checks": [
            {"path": artifact.name, "required_keys": ["generated_at", "items"],
             "min_items": {"items": 3}, "content_changed": True}]}))
        base = [sys.executable, str(archive), "--db", str(db)]
        def invoke(*args, expected=0):
            result = subprocess.run(base + list(args), cwd=root, capture_output=True, text=True)
            if result.returncode != expected:
                raise RuntimeError(f"{args[0]} exited {result.returncode}: {result.stderr}\n{result.stdout}")
            return json.loads(result.stdout) if result.stdout.strip() else None
        def stamp(seconds):
            return datetime.fromtimestamp(time.time()+seconds, timezone.utc).isoformat()
        invoke("expect", str(contract), "--due-at", stamp(30), "--id", "real-report")
        invoke("begin", "real-report")
        process = subprocess.run([sys.executable, str(ROOT / "examples/repo_health_report.py"),
                                  "--repo", str(ROOT), "--out", str(artifact)], cwd=root)
        good = invoke("finish", "real-report", "--exit-code", str(process.returncode))
        assert good["verdict"] == "VERIFIED"
        report = json.loads(artifact.read_text())
        invoke("expect", str(contract), "--due-at", stamp(30), "--id", "stale-report")
        invoke("begin", "stale-report")
        stale = invoke("finish", "stale-report", "--exit-code", "0", expected=1)
        assert stale["verdict"] == "FAILED"
        # A separate monitor registers an expected occurrence. No producer starts it.
        invoke("expect", str(contract), "--due-at", stamp(1.0), "--id", "never-started")
        time.sleep(1.2)
        pending = invoke("scan", expected=1)
        assert any(row["status"] == "MISSED_START" for row in pending["pending"])
        local_alerts = invoke("alerts")
        assert [a["kind"] for a in local_alerts] == ["OUTCOME_NOT_VERIFIED", "DEADLINE_MISSED"]
        events = subprocess.run(base + ["watch", "--cycles", "2", "--interval", "0.1"],
                                cwd=root, capture_output=True, text=True, check=True)
        lines = [json.loads(line) for line in events.stdout.splitlines()]
        assert len(lines) == 2
        print(json.dumps({"actual_report": report, "verified": good["verdict"],
                          "false_success": stale["verdict"], "missed": "MISSED_START",
                          "local_alerts": [a["kind"] for a in local_alerts],
                          "watch_notifications": len(lines), "pilot_ok": True}, indent=2))


if __name__ == "__main__":
    pilot()
