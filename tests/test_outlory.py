import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from outlory.engine import load_contract, run_contract, snapshot, verify, MAX_BYTES
from outlory.store import due, history, record

REPO = Path(__file__).resolve().parents[1]


class OutloryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.file = self.root / "report.json"
        self.contract = self.root / "contract.json"
        self.db = self.root / "runs.sqlite3"
        self.spec = {"job": "report", "timeout_seconds": 3,
                     "checks": [{"path": "report.json", "required_keys": ["items"]}]}

    def tearDown(self):
        self.temp.cleanup()

    def run_code(self, code):
        return run_contract(self.spec, self.root, [sys.executable, "-c", code])

    def test_new_file(self):
        r = self.run_code("open('report.json','w').write('{\"items\": []}')")
        self.assertEqual(r["verdict"], "VERIFIED")
        self.assertEqual(r["execution"], "COMPLETED")
        self.assertIn("sha256", r["checks"][0]["evidence"])

    def test_exit_zero_missing_file(self):
        r = self.run_code("pass")
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual(r["verdict"], "FAILED")
        self.assertIn("missing_file", r["checks"][0]["reasons"])

    def test_stale_file(self):
        self.file.write_text('{"items": []}')
        r = self.run_code("pass")
        self.assertIn("unchanged_since_start", r["checks"][0]["reasons"])
        self.assertEqual(r["verdict"], "FAILED")

    def test_updated_file(self):
        self.file.write_text('{"items": []}')
        r = self.run_code("open('report.json','w').write('{\"items\": [1]}')")
        self.assertEqual(r["verdict"], "VERIFIED")

    def test_empty_file(self):
        r = self.run_code("open('report.json','w').close()")
        self.assertIn("empty_file", r["checks"][0]["reasons"])
        self.assertEqual(r["verdict"], "FAILED")

    def test_invalid_json(self):
        r = self.run_code("open('report.json','w').write('not json')")
        self.assertIn("not_json_object", r["checks"][0]["reasons"])

    def test_missing_keys(self):
        r = self.run_code("open('report.json','w').write('{}')")
        self.assertIn("required_keys_missing", r["checks"][0]["reasons"])

    def test_exit_nonzero_even_with_output(self):
        r = self.run_code("open('report.json','w').write('{\"items\": []}'); raise SystemExit(7)")
        self.assertEqual(r["verdict"], "EXIT_ERROR")
        self.assertEqual(r["checks"][0]["status"], "VERIFIED")

    def test_timeout(self):
        self.spec["timeout_seconds"] = .1
        self.assertEqual(self.run_code("import time; time.sleep(3)")["verdict"], "TIMED_OUT")

    def test_start_error(self):
        self.assertEqual(run_contract(self.spec, self.root, ["not-a-real-executable-12345"])["verdict"], "START_ERROR")

    def test_large_file_unknown(self):
        with self.file.open("wb") as f:
            f.truncate(MAX_BYTES + 1)
        r = self.run_code("pass")
        self.assertEqual(r["verdict"], "UNKNOWN")
        self.assertEqual(r["checks"][0]["reasons"], ["file_too_large"])

    def test_path_escape(self):
        with tempfile.TemporaryDirectory() as outside:
            other = Path(outside) / "secret"
            other.write_text("secret")
            self.file.symlink_to(other)
            self.assertEqual(snapshot(self.root, "report.json")["reason"], "path_outside_root")
            self.assertEqual(self.run_code("pass")["verdict"], "UNKNOWN")

    def test_multiple_checks_failure(self):
        self.spec["checks"].append({"path": "second.json"})
        r = self.run_code("open('report.json','w').write('{\"items\": []}')")
        self.assertEqual(r["verdict"], "FAILED")
        self.assertEqual([x["status"] for x in r["checks"]], ["VERIFIED", "FAILED"])

    def test_fresh_disabled(self):
        self.file.write_text('{"items": []}')
        self.spec["checks"][0]["fresh"] = False
        self.assertEqual(self.run_code("pass")["verdict"], "VERIFIED")

    def test_direct_call_rejects_empty_contract_before_execution(self):
        self.spec["checks"] = []
        with self.assertRaises(ValueError):
            self.run_code("open('report.json','w').close()")
        self.assertFalse(self.file.exists())

    def test_disappearing_baseline_cannot_verify_unchanged_output(self):
        self.file.write_text('{"items": []}')
        with patch("outlory.engine.os.open", side_effect=FileNotFoundError):
            before = snapshot(self.root, self.file.name)
        self.assertEqual(before, {"state": "unknown", "reason": "file_changed_during_read"})
        result = verify(self.root, self.spec["checks"][0], before)
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["reasons"], ["baseline_unavailable"])

    def test_clock_rollback_never_creates_verified_receipt(self):
        for times in ((100, 99, 101), (100, 101, 98)):
            with self.subTest(times=times), patch("outlory.engine.time.time", side_effect=times):
                result = self.run_code("open('report.json','w').write('{\"items\": []}')")
                self.assertEqual(result["execution"], "COMPLETED")
                self.assertEqual(result["verdict"], "UNKNOWN")
                self.assertEqual(result["checks"][0]["reasons"], ["observer_clock_regressed"])
                self.file.unlink()
                record(self.db, result)
                self.assertEqual(due(self.db, "report", 60, now=102)["status"], "NO_RECENT_VERIFIED")

    def test_contract_rejects_invalid_values(self):
        self.spec["checks"][0]["path"] = "../escape"
        self.contract.write_text(json.dumps(self.spec))
        with self.assertRaises(ValueError):
            load_contract(self.contract)

    def test_history_and_due(self):
        self.assertEqual(due(self.db, "report", 60)["status"], "NO_RECENT_VERIFIED")
        r = self.run_code("open('report.json','w').write('{\"items\": []}')")
        record(self.db, r)
        self.assertEqual(due(self.db, "report", 60, now=r["finished_at"] + 1)["status"], "RECENT_VERIFIED")
        bad = self.run_code("pass")
        record(self.db, bad)
        self.assertEqual(len(history(self.db, "report")), 2)
        recent = due(self.db, "report", 60, now=r["finished_at"] + 1)
        self.assertEqual(recent["status"], "LATEST_RUN_NOT_VERIFIED")
        self.assertEqual(recent["latest_verdict"], "FAILED")
        self.assertEqual(due(self.db, "report", 60, now=r["finished_at"] + 61)["status"], "NO_RECENT_VERIFIED")

    def test_cli_end_to_end(self):
        self.contract.write_text(json.dumps(self.spec))
        base = [sys.executable, "-m", "outlory", "--db", str(self.db)]
        good = subprocess.run(base + ["run", str(self.contract), "--", sys.executable, "-c",
                                       "open('report.json','w').write('{\"items\": []}')"],
                              cwd=REPO, capture_output=True, text=True)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(json.loads(good.stdout)["verdict"], "VERIFIED")
        bad = subprocess.run(base + ["run", str(self.contract), "--", sys.executable, "-c", "pass"],
                             cwd=REPO, capture_output=True, text=True)
        self.assertEqual(bad.returncode, 1)
        self.assertEqual(json.loads(bad.stdout)["verdict"], "FAILED")

    def test_metadata_does_not_store_contents_or_args(self):
        r = self.run_code("open('report.json','w').write('{\"items\": [\"secret-12345\"]}')")
        record(self.db, r)
        self.assertNotIn("secret-12345", json.dumps(history(self.db)))
        self.assertNotIn("open('report.json'", json.dumps(history(self.db)))


if __name__ == "__main__":
    unittest.main()
