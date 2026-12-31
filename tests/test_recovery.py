"""Regression tests for recovery, extension and persistent local observers."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from outlory import protocol, schedules
from outlory.store import connect, history, due, record

REPO = Path(__file__).resolve().parents[1]


class StoreTests(unittest.TestCase):
    def test_due_blocks_negative_receipt_in_either_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "receipts.db"
            for job, first, second in (("backwards", "VERIFIED", "UNKNOWN"),
                                       ("delayed", "FAILED", "VERIFIED")):
                for verdict, stamp in ((first, 99), (second, 98)):
                    record(db, {"job": job, "run_id": job + verdict,
                                "finished_at": stamp, "verdict": verdict})
                result = due(db, job, 60, now=102)
                self.assertEqual(result["status"], "LATEST_RUN_NOT_VERIFIED")
                self.assertEqual(result["latest_verdict"], "UNKNOWN" if job == "backwards" else "FAILED")
                record(db, {"job": job, "run_id": job + "recovered",
                            "finished_at": 101, "verdict": "VERIFIED"})
                self.assertEqual(due(db, job, 60, now=102)["status"], "RECENT_VERIFIED")

    def test_memory_database_stays_in_memory(self):
        with closing(connect(":memory:")) as db:
            self.assertEqual(db.execute("PRAGMA database_list").fetchone()[2], "")

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_parallel_first_open_is_private_and_existing_modes_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private history" / "runs #1?.sqlite3"
            with ThreadPoolExecutor(max_workers=6) as pool:
                self.assertEqual(list(pool.map(history, [path] * 6)), [[]] * 6)
            self.assertEqual(path.stat().st_mode & 0o177, 0)
            self.assertEqual(path.parent.stat().st_mode & 0o077, 0)
            path.chmod(0o640)
            path.parent.chmod(0o750)
            self.assertEqual(history(path), [])
            self.assertEqual(path.stat().st_mode & 0o777, 0o640)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o750)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "test.sqlite3"
        self.spec = {"job": "daily", "checks": [{"path": "report", "content_changed": True}]}
        self.plan = schedules.create(self.db, "daily", self.spec, self.root, 110, 10, 2, now=100)
        self.first = "daily:slot:0001"

    def test_abandon_never_verifies_even_with_fresh_file(self):
        schedules.claim(self.db, "daily", now=101)
        (self.root / "report").write_text("fresh")
        result = protocol.abandon(self.db, self.first, True, now=105)
        self.assertEqual(result["verdict"], "ABANDONED")
        self.assertEqual(result["checks"], [])
        self.assertIsNone(result["exit_code"])
        self.assertEqual(history(self.db), [result])
        self.assertEqual(due(self.db, "daily", 30, now=106)["status"], "NO_RECENT_VERIFIED")
        self.assertEqual(protocol.status(self.db, self.first, now=106)["status"], "ABANDONED")

    def test_abandon_requires_confirmation_and_started_slot(self):
        with self.assertRaises(ValueError):
            protocol.abandon(self.db, self.first, True, now=101)
        schedules.claim(self.db, "daily", now=101)
        with self.assertRaises(ValueError):
            protocol.abandon(self.db, self.first, now=102)
        with self.assertRaises(ValueError):
            protocol.abandon(self.db, self.first, True, now=99)
        self.assertEqual(protocol.status(self.db, self.first, now=103)["status"], "RUNNING")

    def test_damaged_baseline_cannot_skip_checks(self):
        schedules.claim(self.db, "daily", now=101)
        for baseline in ("[]", '[{"state":"invalid"}]', '[{"state":"present"}]',
                         '[{"state":"present","mtime_ns":null,"sha256":""}]',
                         '[{"state":"present","mtime_ns":123,"sha256":"bad"}]',
                         '[{"state":"present","state":"missing"}]',
                         '[{"state":"missing","mtime_ns":123}]'):
            with self.subTest(baseline=baseline):
                with closing(sqlite3.connect(self.db)) as db, db:
                    db.execute("UPDATE expectations SET baseline=? WHERE occurrence_id=?",
                               (baseline, self.first))
                with self.assertRaisesRegex(ValueError, "baseline"):
                    protocol.finish(self.db, self.first, 0, now=105)
                self.assertEqual(history(self.db), [])
        self.assertEqual(protocol.abandon(self.db, self.first, True, now=106)["verdict"], "ABANDONED")

    def test_due_does_not_mix_pre_and_post_commit_receipts(self):
        # The old snapshot has only a stale success. The new one atomically
        # adds a fresh success and a later failure. Neither should be green.
        path = self.db
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("INSERT INTO runs VALUES ('old','daily',10,'VERIFIED','{}')")

        class Reader(sqlite3.Connection):
            committed = False

            def execute(self, sql, *args):
                cursor = super().execute(sql, *args)
                if not self.committed:
                    with closing(sqlite3.connect(path)) as writer, writer:
                        writer.execute("INSERT INTO runs VALUES ('new','daily',95,'VERIFIED','{}')")
                        writer.execute("INSERT INTO runs VALUES ('failed','daily',96,'FAILED','{}')")
                    self.committed = True
                return cursor

        reader = sqlite3.connect(path, factory=Reader)
        with patch("outlory.store.connect", return_value=reader):
            self.assertEqual(due(path, "daily", 10, now=100)["status"], "NO_RECENT_VERIFIED")
        self.assertEqual(due(path, "daily", 10, now=100)["status"], "LATEST_RUN_NOT_VERIFIED")

    def test_overdue_not_auto_released_recovery_preserves_events(self):
        schedules.claim(self.db, "daily", now=101)
        protocol.scan(self.db, now=111)
        with self.assertRaisesRegex(ValueError, "clock"):
            protocol.abandon(self.db, self.first, True, now=109)
        self.assertEqual(schedules.claim(self.db, "daily", now=112)["status"], "PREVIOUS_UNFINISHED")
        r = protocol.abandon(self.db, self.first, True, now=113)
        self.assertEqual(protocol.abandon(self.db, self.first, True, now=114), r)
        self.assertEqual(len(history(self.db)), 1)
        self.assertEqual([a["detail"] for a in protocol.alerts(self.db)], ["OVERDUE_RUNNING", "ABANDONED"])
        self.assertEqual(schedules.claim(self.db, "daily", now=115)["slot"], 2)
        self.assertEqual(protocol.status(self.db, self.first, now=116)["status"], "ABANDONED")
        with self.assertRaises(ValueError):
            protocol.finish(self.db, self.first, 0, now=116)

    def test_abandon_cannot_overwrite_success(self):
        schedules.claim(self.db, "daily", now=101)
        (self.root / "report").write_text("fresh")
        protocol.finish(self.db, self.first, 0, now=105)
        with self.assertRaises(ValueError):
            protocol.abandon(self.db, self.first, True, now=106)

    def test_concurrent_abandon_once(self):
        schedules.claim(self.db, "daily", now=101)
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: protocol.abandon(self.db, self.first, True, now=102), range(6)))
        self.assertEqual(len({r["run_id"] for r in results}), 1)
        self.assertEqual(len(history(self.db)), 1)
        self.assertEqual(len(protocol.alerts(self.db)), 1)

    def test_extension_preserves_ids_cadence_and_original_create(self):
        new = schedules.extend(self.db, "daily", 2, "renew-1", now=105)
        self.assertEqual(new["slots"][:2], self.plan["slots"])
        self.assertEqual([s["due_at"] for s in new["slots"]], [110, 120, 130, 140])
        self.assertEqual(new["slots"][2]["registered_at"], 105)
        self.assertEqual(schedules.extend(self.db, "daily", 2, "renew-1", now=106)["count"], 4)
        self.assertEqual(schedules.create(self.db, "daily", self.spec, self.root, 110, 10, 2, now=106)["count"], 4)
        with self.assertRaises(ValueError):
            schedules.extend(self.db, "daily", 3, "renew-1", now=106)
        self.assertEqual(schedules.extend(self.db, "daily", 1, "renew-2", now=107)["count"], 5)

    def test_extension_rejects_backdating_and_invalid_inputs(self):
        for count, key, now in ((0, "r", 105), (367, "r", 105), (True, "r", 105),
                                (1, "", 105), (1, "r", 130), (1, "r", 99)):
            with self.subTest(count=count, key=key, now=now), self.assertRaises(ValueError):
                schedules.extend(self.db, "daily", count, key, now=now)
        self.assertEqual(schedules.status(self.db, "daily", now=105)["count"], 2)

    def test_extension_collision_rolls_back_all(self):
        protocol.expect(self.db, self.spec, self.root, 140, "daily:slot:0004", now=105)
        with self.assertRaises(sqlite3.IntegrityError):
            schedules.extend(self.db, "daily", 2, "renew", now=106)
        self.assertEqual(schedules.status(self.db, "daily", now=106)["count"], 2)
        with self.assertRaises(ValueError):
            protocol.status(self.db, "daily:slot:0003", now=106)

    def test_concurrent_extension_request_once(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            counts = list(pool.map(lambda _: schedules.extend(self.db, "daily", 1, "same", now=105)["count"], range(6)))
        self.assertEqual(counts, [3] * 6)

    def test_extension_can_claim_new_slot(self):
        schedules.extend(self.db, "daily", 1, "renew", now=125)
        self.assertEqual(schedules.claim(self.db, "daily", now=126)["slot"], 3)

    def test_checkpoint_monotonic_and_independent_names(self):
        protocol.scan(self.db, now=121)
        first, second = [a["alert_id"] for a in protocol.alerts(self.db)]
        self.assertEqual(protocol.consumer_cursor(self.db, "watcher"), 0)
        protocol.checkpoint(self.db, "watcher", second)
        protocol.checkpoint(self.db, "watcher", first)
        self.assertEqual(protocol.consumer_cursor(self.db, "watcher"), second)
        self.assertEqual(protocol.consumer_cursor(self.db, "other"), 0)
        with self.assertRaises(ValueError):
            protocol.checkpoint(self.db, "watcher", second+1)

    def test_heartbeat_distinguishes_missing_stale_and_clock_skew(self):
        self.assertEqual(protocol.watch_health(self.db, "w", 5, now=110)["status"], "NEVER_SEEN")
        protocol.heartbeat(self.db, "w", now=110)
        self.assertEqual(protocol.watch_health(self.db, "w", 5, now=115)["status"], "RECENT")
        self.assertEqual(protocol.watch_health(self.db, "w", 5, now=116)["status"], "STALE")
        self.assertEqual(protocol.watch_health(self.db, "w", 5, now=109)["status"], "CLOCK_SKEW")
        with self.assertRaises(ValueError):
            protocol.watch_health(self.db, "w", 0, now=110)

    def test_named_watch_restart_and_health_cli(self):
        protocol.scan(self.db, now=121)
        base = [sys.executable, "-m", "outlory", "--db", str(self.db)]
        def call(*args):
            return subprocess.run(base + list(args), cwd=REPO, capture_output=True, text=True, timeout=10)
        first = call("watch", "--consumer", "w", "--cycles", "1")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(len(first.stdout.splitlines()), 2)
        second = call("watch", "--consumer", "w", "--cycles", "1")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(second.stdout, "")
        health = call("watch-health", "--consumer", "w")
        self.assertEqual(json.loads(health.stdout)["status"], "RECENT")
        self.assertEqual(call("watch-health", "--consumer", "absent").returncode, 1)
        self.assertEqual(call("watch", "--consumer", "w", "--after", "0").returncode, 2)
        self.assertEqual(call("watch", "--consumer", "", "--cycles", "1").returncode, 2)
        self.assertEqual(len(call("watch", "--cycles", "1").stdout.splitlines()), 2)

    def test_additive_migration_preserves_prior_receipt_and_schedule(self):
        schedules.claim(self.db, "daily", now=101)
        (self.root / "report").write_text("old version evidence")
        prior = protocol.finish(self.db, self.first, 0, now=105)
        # Simulate the prior version schema, which lacked these two tables.
        with sqlite3.connect(self.db) as db:
            db.execute("DROP TABLE schedule_extensions")
            db.execute("DROP TABLE alert_consumers")
        self.assertEqual(history(self.db), [prior])
        self.assertEqual(schedules.extend(self.db, "daily", 1, "upgrade", now=106)["count"], 3)
        self.assertEqual(protocol.status(self.db, self.first, now=107)["status"], "VERIFIED_ON_TIME")
        self.assertEqual(protocol.consumer_cursor(self.db, "upgrade"), 0)

    def test_checkpoint_rejects_out_of_range(self):
        for ident in (0, -1, True, 2**63):
            with self.subTest(ident=ident), self.assertRaises(ValueError):
                protocol.checkpoint(self.db, "w", ident)
        with self.assertRaises(ValueError):
            protocol.alerts(self.db, after=2**63)

    def test_cli_abandon_confirmation(self):
        schedules.claim(self.db, "daily", now=101)
        base = [sys.executable, "-m", "outlory", "--db", str(self.db), "abandon", self.first]
        missing = subprocess.run(base, cwd=REPO, capture_output=True, text=True)
        self.assertEqual(missing.returncode, 2)
        result = subprocess.run(base + ["--confirm-stopped"], cwd=REPO, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["verdict"], "ABANDONED")


if __name__ == "__main__":
    unittest.main()
