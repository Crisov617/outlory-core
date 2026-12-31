"""Self-contained offline demo in a new user-specified directory."""
import json
import sys
import time
from pathlib import Path

from . import dashboard, protocol, schedules
from .engine import audit_contract


def run(directory):
    """Never overwrite a directory, run outside it or start a permanent process."""
    requested = Path(directory).expanduser().absolute()
    if requested.is_symlink():
        raise ValueError("demo directory must not be a symlink")
    requested.mkdir(mode=0o700, exist_ok=False)
    folder = requested.resolve()
    db, artifact = folder / "demo.sqlite3", folder / "report.md"
    contract, page = folder / "contract.json", folder / "dashboard.html"
    spec = {"job": "example-report", "timeout_seconds": 10, "checks": [
        {"path": artifact.name, "fresh": True, "nonempty": True, "content_changed": True,
         "min_markdown_headings": 2, "mtime_max_age_seconds": 3600}]}
    contract.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    now = time.time()
    schedules.create(db, "demo-normal", spec, folder, now+30, 60, 2)
    # Real process writes an intentionally synthetic fixture, never user data.
    command = [sys.executable, "-c",
               "from pathlib import Path; Path('report.md').write_text('# Example report\\n\\n## Results\\n\\nExample items: 3\\n',encoding='utf-8')"]
    normal = schedules.run_slot(db, "demo-normal", command)
    if normal.get("receipt", {}).get("verdict") != "VERIFIED":
        raise RuntimeError("demo fixture did not pass the expected verification")
    passive = audit_contract(spec, folder)
    if passive["verdict"] != "OBSERVED_PASS":
        raise RuntimeError("demo passive observation did not pass")
    stale_spec = {**spec, "job": "example-stale"}
    schedules.create(db, "demo-stale", stale_spec, folder, time.time()+30, 60, 1)
    stale = schedules.run_slot(db, "demo-stale", [sys.executable, "-c", "pass"])
    if stale.get("receipt", {}).get("verdict") != "FAILED":
        raise RuntimeError("demo stale file was not rejected")
    missed_spec = {**spec, "job": "example-missed"}
    deadline = time.time() + .25
    protocol.expect(db, missed_spec, folder, deadline, "demo-missed")
    time.sleep(max(0, deadline + .05 - time.time()))
    protocol.scan(db)
    events = protocol.alerts(db)
    if [a["detail"] for a in events] != ["FAILED", "MISSED_START"]:
        raise RuntimeError("demo fault alerts did not match expectations")
    dashboard.export(db, page)
    return {"directory": str(folder), "dashboard": str(page), "database": str(db),
            "verified_fixture": normal["receipt"]["verdict"], "passive_snapshot": passive["verdict"],
            "unchanged_file": stale["receipt"]["verdict"],
            "alerts": [a["detail"] for a in events],
            "scope": "local_fixture_demo_not_real_user_workflow_or_remote_delivery"}
