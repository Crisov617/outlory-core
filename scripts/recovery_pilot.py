"""Wall-clock Make/Git pilot with real SIGINT, recovery, and watch restart.

Runs only in an isolated temporary directory under .outlory. POSIX + make
+ git required. The worker produces an actual read-only Git metrics report.
No scheduler installation, networking, user task changes or persistent service.
"""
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


def wait_for(fn, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(.05)
    raise RuntimeError("pilot condition timed out")


def wait_until(t):
    time.sleep(max(0, t - time.time()))


def pilot():
    if not __debug__:
        raise SystemExit("This pilot requires assertions. Run without -O or PYTHONOPTIMIZE.")
    make = shutil.which("make")
    if not make or os.name != "posix":
        raise RuntimeError("pilot requires POSIX and make")
    scratch = ROOT / ".outlory"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pilot-r4-", dir=scratch) as temp:
        folder = Path(temp)
        archive, db = folder / "outlory.pyz", folder / "watch.sqlite3"
        contract, artifact = folder / "contract.json", folder / "report.json"
        marker = folder / "worker.pid"
        subprocess.run([sys.executable, str(ROOT / "scripts/build_zipapp.py"),
                        "--output", str(archive)], check=True, capture_output=True)
        base = [sys.executable, str(archive), "--db", str(db)]
        env = dict(os.environ, REPORT_PYTHON=sys.executable,
                   REPORT_SCRIPT=str(ROOT / "examples/repo_health_report.py"),
                   REPORT_REPO=str(ROOT), REPORT_OUT=str(artifact))
        make_report = [make, "-f", str(ROOT / "examples/Makefile.outlory"), "report"]

        def call(*args, expected=0):
            proc = subprocess.run(base + list(args), cwd=folder, env=env,
                                  capture_output=True, text=True, timeout=10)
            if proc.returncode != expected:
                raise RuntimeError(f"{args[0]} exit {proc.returncode}: {proc.stderr}\n{proc.stdout}")
            if args[0] == "watch":
                return [json.loads(line) for line in proc.stdout.splitlines()]
            return json.loads(proc.stdout) if proc.stdout.strip() else None

        def stop(proc):
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
            stdout, stderr = proc.communicate(timeout=10)
            if stderr:
                raise RuntimeError(stderr)
            return [json.loads(line) for line in stdout.splitlines()]

        call("init", str(contract), "--job", "git-make-report", "--artifact", artifact.name,
             "--preset", "report-json", "--minimum-items", "3", "--max-age-seconds", "60")
        interval = 4
        start = time.time() + .5
        first_due = datetime.fromtimestamp(start + interval, timezone.utc).isoformat()
        call("schedule-create", str(contract), "--id", "r4", "--first-due-at", first_due,
             "--every-seconds", str(interval), "--count", "2")
        extended = call("schedule-extend", "r4", "--additional-count", "2", "--request-id", "pilot-renew")
        assert extended["count"] == 4
        assert call("schedule-extend", "r4", "--additional-count", "2", "--request-id", "pilot-renew")["count"] == 4

        watch_args = ["watch", "--consumer", "pilot-observer", "--interval", ".15"]
        processes = []
        def spawn(args):
            p = subprocess.Popen(base + args, cwd=folder, env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
            processes.append(p)
            return p

        try:
            observer = spawn(watch_args)
            wait_until(start + .2)
            normal = call("schedule-run", "r4", "--", *make_report)
            assert normal["receipt"]["verdict"] == "VERIFIED"
            first_report = artifact.read_bytes()

            wait_until(start + interval + .2)
            worker = spawn(["schedule-run", "r4", "--", sys.executable, "-c",
                            "import os,pathlib,time;pathlib.Path('worker.pid').write_text(str(os.getpid()));time.sleep(45)"])
            pid = wait_for(lambda: int(value) if (value := marker.read_text().strip() if marker.exists() else "") else None)
            # A real keyboard interrupt: wrapper must stop its direct child.
            worker.send_signal(signal.SIGINT)
            worker.communicate(timeout=10)
            assert worker.returncode == 130, worker.returncode
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise RuntimeError("interrupted test worker is still alive; refusing to abandon")
            assert artifact.read_bytes() == first_report

            wait_until(start + interval * 2 + .2)
            blocked = call("schedule-run", "r4", "--", *make_report, expected=1)
            assert blocked["status"] == "PREVIOUS_UNFINISHED"
            abandoned = call("abandon", "r4:slot:0002", "--confirm-stopped")
            assert abandoned["verdict"] == "ABANDONED" and abandoned["checks"] == []
            recovered = call("schedule-run", "r4", "--", *make_report)
            assert recovered["receipt"]["verdict"] == "VERIFIED"
            assert artifact.read_bytes() != first_report
            # Wait for the observer to finish a poll after persisting both alert checkpoints.
            wait_for(lambda: call("watch-health", "--consumer", "pilot-observer")["last_alert_id"] >= 2, timeout=3)
            first_events = stop(observer)
            assert [e["detail"] for e in first_events] == ["OVERDUE_RUNNING", "ABANDONED"], first_events

            observer = spawn(watch_args)
            # Intentionally skip slot four while the independent restarted observer runs.
            wait_until(start + interval * 4 + .3)
            wait_for(lambda: len(call("alerts")) == 3, timeout=3)
            wait_for(lambda: call("watch-health", "--consumer", "pilot-observer")["last_alert_id"] >= 3, timeout=3)
            second_events = stop(observer)
            assert [e["detail"] for e in second_events] == ["MISSED_START"], second_events
            statuses = [x["status"] for x in call("schedule-show", "r4")["slots"]]
            assert statuses == ["VERIFIED_ON_TIME", "ABANDONED", "VERIFIED_ON_TIME", "MISSED_START"], statuses
            assert call("watch", "--consumer", "pilot-observer", "--cycles", "1") == []
            health = call("watch-health", "--consumer", "pilot-observer")
            assert health["status"] == "RECENT"
            print(json.dumps({"pilot_ok": True, "automation": "make target running actual local Git metrics",
                              "plan_slots": statuses, "extension_count": 4,
                              "interrupted_wrapper_exit": worker.returncode,
                              "guard_before_recovery": blocked["status"],
                              "first_observer_alerts": [e["detail"] for e in first_events],
                              "restarted_observer_alerts": [e["detail"] for e in second_events],
                              "replayed_alerts": 0,
                              "last_poll": health["status"],
                              "report_items": len(json.loads(artifact.read_text())["items"]),
                              "scope": "short local pilot; not an OS daemon, real user deployment or seven-day run"}, indent=2))
        finally:
            for proc in processes:
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                    try:
                        proc.communicate(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.communicate()


if __name__ == "__main__":
    pilot()
