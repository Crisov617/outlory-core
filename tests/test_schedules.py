import concurrent.futures
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from outlory import protocol, schedules
from outlory.engine import run_contract, validate_contract

ROOT = Path(__file__).resolve().parents[1]


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "test.sqlite3"
        self.spec = {"job": "daily", "checks": [{"path": "report", "content_changed": True}]}

    def tearDown(self):
        self.temp.cleanup()

    def create(self, **changes):
        values = {"path": self.db, "schedule_id": "daily", "spec": self.spec, "root": self.root,
                  "first_due_at": 120, "every_seconds": 10, "count": 3, "now": 100}
        values.update(changes)
        return schedules.create(**values)

    def test_prospective_windows_and_ids(self):
        plan = self.create()
        self.assertEqual([s["due_at"] for s in plan["slots"]], [120, 130, 140])
        self.assertEqual([s["opens_at"] for s in plan["slots"]], [110, 120, 130])
        self.assertEqual(plan["slots"][0]["occurrence_id"], "daily:slot:0001")
        self.assertTrue(all(s["status"] == "WAITING" for s in plan["slots"]))

    def test_idempotent_creation_after_deadline(self):
        self.create()
        old = self.create(now=135)
        self.assertEqual(old["registered_at"], 100)
        self.assertEqual(len(old["slots"]), 3)
        self.assertEqual(old["slots"][0]["status"], "MISSED_START")
        with self.assertRaises(ValueError):
            self.create(count=2)

    def test_reject_bad_inputs(self):
        for data in ({"first_due_at": 100}, {"count": 367}, {"count": True},
                     {"every_seconds": 0.1}, {"every_seconds": float("nan")},
                     {"schedule_id": "bad:id"}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.create(**data)

    def test_collision_atomic_rollback(self):
        protocol.expect(self.db, self.spec, self.root, 130, "daily:slot:0002", now=100)
        with self.assertRaises(sqlite3.IntegrityError):
            self.create()
        with self.assertRaises(ValueError):
            schedules.status(self.db, "daily", now=100)
        with self.assertRaises(ValueError):
            protocol.status(self.db, "daily:slot:0001", now=100)

    def test_before_and_after_plan_no_claim(self):
        self.create()
        self.assertEqual(schedules.claim(self.db, "daily", now=109)["status"], "NO_ACTIVE_SLOT")
        self.assertEqual(schedules.claim(self.db, "daily", now=140)["status"], "NO_ACTIVE_SLOT")

    def test_boundary_is_next_slot_not_retry(self):
        self.create()
        claim = schedules.claim(self.db, "daily", now=120)
        self.assertEqual(claim["slot"], 2)
        self.assertEqual(claim["status"], "CLAIMED")
        self.assertEqual(protocol.status(self.db, "daily:slot:0001", now=121)["status"], "MISSED_START")

    def test_fractional_cadence_has_contiguous_windows(self):
        for count in (2, 3):
            ident = f"cadence-{count}"
            plan = self.create(schedule_id=ident, first_due_at=110, every_seconds=1.1, count=count)
            if count == 2:
                plan = schedules.extend(self.db, ident, 1, "more", now=105)
            boundary = plan["slots"][1]["due_at"]
            self.assertEqual(plan["slots"][2]["opens_at"], boundary)
            self.assertEqual(schedules.claim(self.db, ident, now=boundary)["slot"], 3)

    def test_clock_rollback_cannot_reopen_missed_slot(self):
        self.create()
        protocol.scan(self.db, now=121)
        slots = schedules.status(self.db, "daily", now=119)["slots"]
        self.assertEqual(slots[0]["status"], "MISSED_START")
        self.assertEqual(slots[1]["status"], "WAITING")
        with self.assertRaisesRegex(ValueError, "clock"):
            schedules.claim(self.db, "daily", now=119)
        with self.assertRaisesRegex(ValueError, "clock"):
            protocol.begin(self.db, "daily:slot:0001", now=119)
        self.assertEqual(schedules.claim(self.db, "daily", now=122)["slot"], 2)

    def test_duplicate_claim_and_overlap(self):
        self.create()
        self.assertEqual(schedules.claim(self.db, "daily", now=111)["status"], "CLAIMED")
        self.assertEqual(schedules.claim(self.db, "daily", now=112)["status"], "ALREADY_CLAIMED")
        self.assertEqual(schedules.claim(self.db, "daily", now=121)["status"], "PREVIOUS_UNFINISHED")
        (self.root / "report").write_text("actual")
        self.assertEqual(protocol.finish(self.db, "daily:slot:0001", 0, now=122)["verdict"], "VERIFIED_LATE")
        self.assertEqual(schedules.claim(self.db, "daily", now=123)["status"], "CLAIMED")

    def test_concurrent_claim_exactly_one(self):
        self.create()
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            values = list(pool.map(lambda _: schedules.claim(self.db, "daily", now=111)["status"], range(8)))
        self.assertEqual(values.count("CLAIMED"), 1)
        self.assertEqual(values.count("ALREADY_CLAIMED"), 7)

    def test_manual_begin_respects_windows_and_overlap(self):
        self.create()
        with self.assertRaises(ValueError):
            protocol.begin(self.db, "daily:slot:0001", now=109)
        protocol.begin(self.db, "daily:slot:0001", now=111)
        with self.assertRaises(ValueError):
            protocol.begin(self.db, "daily:slot:0002", now=121)

    def test_registered_slots_survive_restart_and_dedup(self):
        self.create()
        protocol.scan(self.db, now=141)
        protocol.scan(self.db, now=150)
        alerts = protocol.alerts(self.db)
        self.assertEqual(len(alerts), 3)
        self.assertEqual({a["kind"] for a in alerts}, {"DEADLINE_MISSED"})
        self.assertEqual({a["detail"] for a in alerts}, {"MISSED_START"})

    def test_process_result_observed(self):
        now = time.time()
        self.create(first_due_at=now + 20, every_seconds=30, now=now, count=1)
        res = schedules.run_slot(self.db, "daily", [sys.executable, "-c", "open('report','w').write('actual')"])
        self.assertEqual(res["receipt"]["verdict"], "VERIFIED")
        self.assertEqual(res["receipt"]["execution"], "COMPLETED")
        self.assertEqual(res["receipt"]["scope"], "local_file_checks_with_observed_process")
        other = schedules.run_slot(self.db, "daily", [sys.executable, "-c", "open('duplicate','w').write('bad')"])
        self.assertEqual(other["status"], "ALREADY_CLAIMED")
        self.assertFalse((self.root / "duplicate").exists())

    def test_real_timeout(self):
        now = time.time()
        spec = {**self.spec, "timeout_seconds": .05}
        self.create(spec=spec, first_due_at=now+10, every_seconds=20, now=now, count=1)
        res = schedules.run_slot(self.db, "daily", [sys.executable, "-c", "import time; time.sleep(5)"])
        self.assertEqual(res["receipt"]["verdict"], "TIMED_OUT")
        self.assertEqual(protocol.alerts(self.db)[0]["kind"], "OUTCOME_NOT_VERIFIED")

    def test_real_start_error(self):
        now = time.time()
        self.create(first_due_at=now+10, every_seconds=20, now=now, count=1)
        res = schedules.run_slot(self.db, "daily", [str(self.root / "not-a-program")])
        self.assertEqual(res["receipt"]["verdict"], "START_ERROR")
        self.assertIsNone(res["receipt"]["exit_code"])

    def test_report_timestamp_rules(self):
        from datetime import datetime, timezone
        rule = {"path": "report", "timestamp_max_age_seconds": {"generated_at": 30}}
        spec = {"job": "time", "checks": [rule]}
        for value, verdict, reason in [
            (datetime.now(timezone.utc).isoformat(), "VERIFIED", None),
            ("2000-01-01T00:00:00Z", "FAILED", "json_timestamp_too_old"),
            ("2099-01-01T00:00:00Z", "FAILED", "json_timestamp_in_future"),
            ("bad-date", "FAILED", "invalid_json_timestamp"),
            ("2026-12-30T07:00:00", "FAILED", "invalid_json_timestamp"),
        ]:
            with self.subTest(value=value):
                command = [sys.executable, "-c",
                           "import sys,json; open('report','w').write(json.dumps({'generated_at':sys.argv[1]}))",
                           value]
                result = run_contract(spec, self.root, command)
                self.assertEqual(result["verdict"], verdict)
                if reason:
                    self.assertIn(reason, result["checks"][0]["reasons"])
                self.assertNotIn(value, json.dumps(result))

    def test_invalid_timestamp_rule(self):
        for value in (True, -1, float("nan"), float("inf"), "60", 10**1000):
            with self.subTest(value=str(value)[:20]), self.assertRaises(ValueError):
                validate_contract({"job": "x", "checks": [
                    {"path": "report", "timestamp_max_age_seconds": {"generated_at": value}}]})

    def test_template_and_cli_schedule(self):
        contract = self.root / "contract.json"
        base = [sys.executable, "-m", "outlory", "--db", str(self.db)]
        def call(*args):
            return subprocess.run(base + list(args), cwd=ROOT, capture_output=True, text=True)
        res = call("init", str(contract), "--job", "json", "--artifact", "report.json",
                   "--preset", "report-json", "--minimum-items", "3")
        self.assertEqual(res.returncode, 0, res.stderr)
        rule = json.loads(contract.read_text())["checks"][0]
        self.assertEqual(rule["min_items"], {"items": 3})
        self.assertTrue(rule["content_changed"])
        self.assertEqual(call("init", str(contract), "--job", "json", "--artifact", "report.json").returncode, 2)
        from datetime import datetime, timezone
        due = datetime.fromtimestamp(time.time()+20, timezone.utc).isoformat()
        created = call("schedule-create", str(contract), "--id", "reports", "--first-due-at", due,
                       "--every-seconds", "30", "--count", "1")
        self.assertEqual(created.returncode, 0, created.stderr)
        run = call("schedule-run", "reports", "--", sys.executable, "-c",
                   "import json, datetime; open('report.json','w').write(json.dumps({'generated_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'items':[1,2,3]}))")
        self.assertEqual(run.returncode, 0, run.stderr+run.stdout)
        shown = call("schedule-show", "reports")
        self.assertEqual(json.loads(shown.stdout)["slots"][0]["status"], "VERIFIED_ON_TIME")


if __name__ == "__main__":
    unittest.main()
