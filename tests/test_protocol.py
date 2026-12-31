import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from outlory import protocol
from outlory.engine import run_contract, validate_contract
from outlory.store import due, history

REPO = Path(__file__).resolve().parents[1]


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "db.sqlite3"
        self.spec = {"job": "report", "checks": [{"path": "report.json",
                     "required_keys": ["items"], "min_items": {"items": 1},
                     "content_changed": True}]}
        self.artifact = self.root / "report.json"
        self.contract = self.root / "contract.json"
        self.contract.write_text(json.dumps(self.spec))

    def expect(self, ident="daily", deadline=1000):
        return protocol.expect(self.db, self.spec, self.root, deadline, ident, now=900)

    def good(self):
        self.artifact.write_text('{"items":[1]}')

    def test_success(self):
        self.assertEqual(self.expect()["status"], "WAITING")
        self.assertEqual(protocol.begin(self.db, "daily", now=950)["status"], "RUNNING")
        self.good()
        result = protocol.finish(self.db, "daily", 0, now=999)
        self.assertEqual(result["verdict"], "VERIFIED")
        self.assertEqual(result["execution"], "REPORTED_EXIT")
        self.assertFalse(result["late"])
        self.assertEqual(protocol.status(self.db, "daily", now=1001)["status"], "VERIFIED_ON_TIME")
        self.assertEqual(protocol.alerts(self.db), [])
        self.assertEqual(due(self.db, "report", 60, now=1000)["status"], "RECENT_VERIFIED")

    def test_missed_start_and_dedup(self):
        self.expect()
        self.assertEqual(protocol.scan(self.db, now=1000)["pending"][0]["status"], "WAITING")
        self.assertEqual(protocol.alerts(self.db), [])
        self.assertEqual(protocol.scan(self.db, now=1001)["pending"][0]["status"], "MISSED_START")
        protocol.scan(self.db, now=1100)
        alerts = protocol.alerts(self.db)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["kind"], "DEADLINE_MISSED")
        self.assertEqual(alerts[0]["detail"], "MISSED_START")

    def test_running_overdue_and_late_pass_not_green(self):
        self.expect()
        protocol.begin(self.db, "daily", now=990)
        self.assertEqual(protocol.scan(self.db, now=1001)["pending"][0]["status"], "OVERDUE_RUNNING")
        self.good()
        result = protocol.finish(self.db, "daily", 0, now=1002)
        self.assertTrue(result["late"])
        self.assertEqual(result["verdict"], "VERIFIED_LATE")
        self.assertEqual(protocol.status(self.db, "daily", now=1003)["status"], "VERIFIED_LATE")
        self.assertEqual(due(self.db, "report", 60, now=1003)["status"], "NO_RECENT_VERIFIED")
        self.assertEqual(history(self.db)[0], result)
        self.assertEqual([a["kind"] for a in protocol.alerts(self.db)], ["DEADLINE_MISSED", "LATE_VERIFIED"])

    def test_late_start_records_miss_without_scan(self):
        self.expect()
        protocol.begin(self.db, "daily", now=1001)
        self.assertEqual(protocol.alerts(self.db)[0]["detail"], "MISSED_START")

    def test_late_finish_records_miss_without_scan(self):
        self.expect()
        protocol.begin(self.db, "daily", now=980)
        self.good()
        protocol.finish(self.db, "daily", 0, now=1001)
        self.assertEqual(protocol.alerts(self.db)[0]["detail"], "OVERDUE_RUNNING")

    def test_clock_rollback_cannot_turn_a_recorded_miss_into_success(self):
        self.expect()
        protocol.begin(self.db, "daily", now=950)
        protocol.scan(self.db, now=1002)
        self.good()
        self.assertEqual(protocol.status(self.db, "daily", now=999)["status"], "OVERDUE_RUNNING")
        self.assertEqual(protocol.scan(self.db, now=999)["pending"][0]["status"], "OVERDUE_RUNNING")
        self.assertEqual(self.expect()["status"], "OVERDUE_RUNNING")
        with self.assertRaisesRegex(ValueError, "clock"):
            protocol.finish(self.db, "daily", 0, now=1000)
        self.assertEqual(history(self.db), [])
        self.assertEqual(protocol.finish(self.db, "daily", 0, now=1003)["verdict"], "VERIFIED_LATE")
        self.assertEqual([a["kind"] for a in protocol.alerts(self.db)], ["DEADLINE_MISSED", "LATE_VERIFIED"])

    def test_finish_uses_observer_time_for_artifact_age(self):
        self.spec["checks"][0]["mtime_max_age_seconds"] = 30
        self.expect()
        protocol.begin(self.db, "daily", now=950)
        self.good()
        os.utime(self.artifact, (955, 955))
        with patch("outlory.engine.time.time", return_value=960):
            result = protocol.finish(self.db, "daily", 0, now=990)
        self.assertEqual(result["verdict"], "FAILED")
        self.assertIn("mtime_too_old", result["checks"][0]["reasons"])

    def test_failed_late_completion_cannot_reuse_prior_success(self):
        self.expect("early", deadline=980)
        protocol.begin(self.db, "early", now=950)
        self.good()
        protocol.finish(self.db, "early", 0, now=975)
        self.expect()
        protocol.begin(self.db, "daily", now=990)
        receipt = protocol.finish(self.db, "daily", 1, now=1001)
        self.assertEqual(receipt["verdict"], "EXIT_ERROR")
        self.assertTrue(receipt["late"])
        self.assertEqual(due(self.db, "report", 60, now=1002)["status"], "LATEST_RUN_NOT_VERIFIED")
        self.assertEqual([a["kind"] for a in protocol.alerts(self.db)],
                         ["DEADLINE_MISSED", "OUTCOME_NOT_VERIFIED"])

    def test_missing_artifact_failure_alert(self):
        self.expect()
        protocol.begin(self.db, "daily", now=950)
        self.assertEqual(protocol.finish(self.db, "daily", 0, now=999)["verdict"], "FAILED")
        self.assertEqual(protocol.alerts(self.db)[0]["kind"], "OUTCOME_NOT_VERIFIED")

    def test_unknown_observation_is_not_pass(self):
        self.expect()
        protocol.begin(self.db, "daily", now=950)
        self.artifact.mkdir()
        result = protocol.finish(self.db, "daily", 0, now=999)
        self.assertEqual(result["verdict"], "UNKNOWN")
        self.assertEqual(protocol.alerts(self.db)[0]["detail"], "UNKNOWN")

    def test_finish_without_begin_rejected(self):
        self.expect()
        self.good()
        with self.assertRaises(ValueError):
            protocol.finish(self.db, "daily", 0, now=999)
        self.assertEqual(history(self.db), [])

    def test_idempotent_expect_begin_and_finish(self):
        self.expect()
        protocol.begin(self.db, "daily", now=950)
        self.good()
        self.assertEqual(protocol.begin(self.db, "daily", now=960)["started_at"], 950)
        self.assertEqual(self.expect()["occurrence_id"], "daily")
        result = protocol.finish(self.db, "daily", 0, now=999)
        self.assertEqual(protocol.finish(self.db, "daily", 0, now=1001), result)
        self.assertEqual(len(history(self.db)), 1)
        with self.assertRaises(ValueError):
            protocol.finish(self.db, "daily", 1, now=1002)
        with self.assertRaises(ValueError):
            self.expect(deadline=1005)

    def test_concurrent_scans_one_alert(self):
        self.expect()
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda n: protocol.scan(self.db, now=1001+n), range(12)))
        self.assertEqual(len(protocol.alerts(self.db)), 1)

    def test_alert_cursor(self):
        self.expect("a")
        self.expect("b")
        protocol.scan(self.db, now=1001)
        first = protocol.alerts(self.db, limit=1)
        rest = protocol.alerts(self.db, after=first[0]["alert_id"])
        self.assertEqual(len(rest), 1)
        self.assertGreater(rest[0]["alert_id"], first[0]["alert_id"])

    def test_no_backdating(self):
        with self.assertRaises(ValueError):
            self.expect(deadline=899)

    def test_parse_timezone(self):
        self.assertEqual(protocol.parse_deadline("2027-01-01T09:00:00-08:00"),
                         protocol.parse_deadline("2027-01-01T17:00:00Z"))
        for value in ("2027-01-01T09:00:00", "2027-01-01T09:00:00+00:60",
                      "2027-01-01T09:00:00-08:00:60", "2027-01-01!09:00:00Z"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                protocol.parse_deadline(value)

    def test_same_content_touch_fail(self):
        self.good()
        self.expect()
        protocol.begin(self.db, "daily", now=950)
        os.utime(self.artifact, ns=(self.artifact.stat().st_atime_ns, self.artifact.stat().st_mtime_ns + 10**9))
        r = protocol.finish(self.db, "daily", 0, now=999)
        self.assertEqual(r["verdict"], "FAILED")
        self.assertIn("content_unchanged_since_start", r["checks"][0]["reasons"])

    def test_empty_array_rejected(self):
        self.expect()
        protocol.begin(self.db, "daily", now=950)
        self.artifact.write_text('{"items":[]}')
        r = protocol.finish(self.db, "daily", 0, now=999)
        self.assertIn("minimum_items_not_met", r["checks"][0]["reasons"])
        self.assertEqual(r["verdict"], "FAILED")

    def test_json_rule_can_require_array_without_required_keys(self):
        self.spec["checks"][0].pop("required_keys")
        result = run_contract(self.spec, self.root, [sys.executable, "-c",
                              "open('report.json','w').write('{\"items\":0}')"])
        self.assertIn("minimum_items_not_met", result["checks"][0]["reasons"])

    def test_invalid_item_limits(self):
        for invalid in (-1, True, 1.1, "1"):
            self.spec["checks"][0]["min_items"] = {"items": invalid}
            with self.assertRaises(ValueError):
                validate_contract(self.spec)

    def test_report_does_not_store_json_values(self):
        self.expect()
        protocol.begin(self.db, "daily", now=950)
        self.artifact.write_text('{"items":["secret-abc"]}')
        result = protocol.finish(self.db, "daily", 0, now=999)
        self.assertNotIn("secret-abc", json.dumps(result))
        self.assertNotIn("secret-abc", self.db.read_bytes().decode("latin1"))

    def test_watch_detects_missed_without_manual_scan(self):
        now = time.time()
        protocol.expect(self.db, self.spec, self.root, now + .3, "never", now=now)
        result = subprocess.run([sys.executable, "-m", "outlory", "--db", str(self.db),
                                 "watch", "--cycles", "6", "--interval", ".1"],
                                cwd=REPO, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        events = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["detail"], "MISSED_START")
        self.assertEqual(len(protocol.alerts(self.db)), 1)

    def test_nonstandard_json_rejected(self):
        self.expect()
        protocol.begin(self.db, "daily", now=950)
        self.artifact.write_text('{"items":[NaN]}')
        result = protocol.finish(self.db, "daily", 0, now=999)
        self.assertEqual(result["verdict"], "FAILED")
        self.assertIn("not_json_object", result["checks"][0]["reasons"])

    def test_exact_deadline_is_on_time(self):
        self.expect()
        protocol.begin(self.db, "daily", now=950)
        self.good()
        result = protocol.finish(self.db, "daily", 0, now=1000)
        self.assertEqual(result["verdict"], "VERIFIED")
        self.assertEqual(protocol.alerts(self.db), [])

    def test_cli_zipapp_exit_and_offline_execution(self):
        archive = self.root / "outlory.pyz"
        subprocess.run([sys.executable, str(REPO / "scripts/build_zipapp.py"), "--output", str(archive)],
                       cwd=self.root, check=True, capture_output=True)
        base = [sys.executable, str(archive), "--db", str(self.db)]
        run = lambda args: subprocess.run(base+args, cwd=self.root, text=True, capture_output=True)
        valid = run(["run", str(self.contract), "--", sys.executable, "-c",
                     "open('report.json','w').write('{\"items\":[1]}')"])
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertEqual(json.loads(valid.stdout)["verdict"], "VERIFIED")
        stale = run(["run", str(self.contract), "--", sys.executable, "-c", "pass"])
        self.assertEqual(stale.returncode, 1)
        self.assertEqual(json.loads(stale.stdout)["verdict"], "FAILED")
        init = self.root / "init.json"
        self.assertEqual(run(["init", str(init), "--job", "example", "--artifact", "out.json"]).returncode, 0)
        self.assertEqual(run(["init", str(init), "--job", "overwrite", "--artifact", "out.json"]).returncode, 2)
        stamp = datetime.fromtimestamp(time.time() + 30, timezone.utc).isoformat()
        self.assertEqual(run(["expect", str(self.contract), "--due-at", stamp, "--id", "second"]).returncode, 0)
        self.assertEqual(run(["begin", "second"]).returncode, 0)
        self.assertEqual(run(["finish", "second", "--exit-code", "0"]).returncode, 1)
        notify = run(["watch", "--cycles", "1"])
        self.assertEqual(notify.returncode, 0)
        event = json.loads(notify.stdout)
        self.assertEqual(event["type"], "local_alert")
        self.assertEqual(event["kind"], "OUTCOME_NOT_VERIFIED")
        self.assertEqual(run(["watch", "--cycles", "1", "--after", str(event["alert_id"])]).stdout, "")


if __name__ == "__main__":
    unittest.main()
