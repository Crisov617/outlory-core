"""Passive snapshot and separate-root integration regression tests."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from outlory import protocol, schedules
from outlory.engine import MAX_CONTRACT_BYTES, audit_contract, load_contract, validate_contract, run_contract, snapshot

ROOT = Path(__file__).resolve().parents[1]


class AuditTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.external = self.root / "external-output"
        self.external.mkdir()
        self.contract = self.root / "contract.json"
        self.artifact = self.external / "report.md"
        self.db = self.root / "monitor.sqlite3"
        self.spec = {"job": "daily-markdown", "checks": [
            {"path": "report.md", "fresh": True, "content_changed": True,
             "min_markdown_headings": 2, "mtime_max_age_seconds": 60}]}
        self.contract.write_text(json.dumps(self.spec))

    def write(self, text="# Main\n## Section\nSensitive fixture value\n"):
        self.artifact.write_text(text, encoding="utf-8")

    def audit(self, now=None):
        return audit_contract(self.spec, self.external, now=now)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "outlory", "--db", str(self.db), *args],
                              cwd=ROOT, capture_output=True, text=True, timeout=30)

    def test_passive_observation_never_verifies_task_or_creates_db(self):
        self.write()
        before = self.artifact.read_bytes()
        result = self.cli("audit", str(self.contract), "--root", str(self.external))
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["verdict"], "OBSERVED_PASS")
        self.assertEqual(data["checks"][0]["status"], "OBSERVED_PASS")
        self.assertEqual(data["checks"][0]["unassessed"], ["fresh", "content_changed"])
        self.assertEqual(data["checks"][0]["evidence"]["markdown_headings"], 2)
        self.assertNotIn("Sensitive fixture value", result.stdout)
        self.assertNotIn(str(self.external), result.stdout)
        self.assertFalse(self.db.exists())
        self.assertEqual(self.artifact.read_bytes(), before)

    def test_passive_json_report_checks_structure_and_timestamp(self):
        from datetime import datetime, timezone
        path = self.external / "report.json"
        path.write_text(json.dumps({"generated_at": datetime.now(timezone.utc).isoformat(),
                                    "items": ["private report value"]}))
        spec = {"job": "json", "checks": [{"path": path.name, "required_keys": ["items"],
                    "min_items": {"items": 1}, "timestamp_max_age_seconds": {"generated_at": 60},
                    "content_changed": True}]}
        report = audit_contract(spec, self.external)
        self.assertEqual(report["verdict"], "OBSERVED_PASS")
        self.assertNotIn("private report value", json.dumps(report))
        path.write_text(json.dumps({"items": []}))
        self.assertEqual(audit_contract(spec, self.external)["verdict"], "FAILED")

    def test_missing_artifact_is_failure(self):
        self.assertEqual(self.audit()["verdict"], "FAILED")
        self.assertIn("missing_file", self.audit()["checks"][0]["reasons"])

    def test_short_read_of_stable_file_is_unknown(self):
        self.write()
        with self.artifact.open("rb") as stream:
            # Simulate a short read without changing the file metadata.
            stream.seek(1)
            with patch("outlory.engine.os.open", return_value=stream.fileno()), \
                 patch("outlory.engine.os.fdopen", return_value=stream):
                result = self.audit()
        self.assertEqual(result["verdict"], "UNKNOWN")
        self.assertEqual(result["checks"][0]["reasons"], ["file_changed_during_read"])

    def test_timestamp_rejects_invalid_offset_or_separator(self):
        spec = {"job": "json", "checks": [{"path": self.artifact.name,
                "timestamp_max_age_seconds": {"generated_at": 60}}]}
        for stamp, expected in (
                ("2026-12-30T10:00:00Z", "OBSERVED_PASS"),
                ("2026-12-30 04:30:00-05:30", "OBSERVED_PASS"),
                ("2026-12-30X10:00:00Z", "FAILED"),
                ("2026-12-30T11:00:00+00:60", "FAILED"),
                ("2026-12-30T10:01:00+00:00:60", "FAILED")):
            with self.subTest(stamp=stamp):
                self.write(json.dumps({"generated_at": stamp}))
                result = audit_contract(spec, self.external, now=1798624800)
                self.assertEqual(result["verdict"], expected)
                if expected == "FAILED":
                    self.assertEqual(result["checks"][0]["reasons"], ["invalid_json_timestamp"])

    def test_semantic_claims_and_count_match(self):
        spec = {"job": "json", "checks": [{"path": self.artifact.name,
                "expected_values": {"complete": True, "kind": "synthetic-private"},
                "array_count_matches": {"items": "total"}}]}
        for payload, verdict, reason in [
                ({"complete": True, "kind": "synthetic-private", "items": [], "total": 0},
                 "OBSERVED_PASS", None),
                ({"complete": False, "kind": "synthetic-private", "items": [1], "total": 1},
                 "FAILED", "json_expected_values_not_met"),
                ({"complete": 1, "kind": "synthetic-private", "items": [], "total": 0},
                 "FAILED", "json_expected_values_not_met"),
                ({"complete": True, "kind": "synthetic-private", "items": [1], "total": 5},
                 "FAILED", "json_array_count_mismatch"),
                ({"complete": True, "kind": "synthetic-private", "items": [], "total": False},
                 "FAILED", "json_array_count_mismatch"),
                ({"complete": True, "kind": "synthetic-private", "total": 0},
                 "FAILED", "json_array_count_mismatch"),
                ({"complete": True, "items": [], "total": 0},
                 "FAILED", "json_expected_values_not_met")]:
            with self.subTest(payload=payload):
                self.write(json.dumps(payload))
                observed = audit_contract(spec, self.external)
                self.assertEqual(observed["verdict"], verdict)
                if reason:
                    self.assertIn(reason, observed["checks"][0]["reasons"])
                self.assertNotIn("synthetic-private", json.dumps(observed))

    def test_semantic_claims_require_valid_rules(self):
        for field, value in [
                ("expected_values", {"kind": ["not-scalar"]}),
                ("expected_values", {"kind": float("inf")}),
                ("expected_values", {"kind": 2**53}),
                ("expected_values", {"kind": "x" * 1025}),
                ("array_count_matches", {"items": 1}),
                ("array_count_matches", {"items": "items"}),
                ("array_count_matches", {"": "total"})]:
            with self.subTest(field=field, value=str(value)[:30]), self.assertRaises(ValueError):
                validate_contract({"job": "test", "checks": [{"path": "result.json", field: value}]})

    def test_null_is_distinct_from_missing_expected_field(self):
        spec = {"job": "json", "checks": [{"path": self.artifact.name,
                "expected_values": {"warning": None}}]}
        self.write('{"warning":null}')
        self.assertEqual(audit_contract(spec, self.external)["verdict"], "OBSERVED_PASS")
        self.write('{}')
        self.assertEqual(audit_contract(spec, self.external)["verdict"], "FAILED")

    def test_run_checks_incomplete_fresh_report(self):
        spec = {"job": "json", "checks": [{"path": self.artifact.name,
                "expected_values": {"complete": True},
                "array_count_matches": {"items": "total"}}]}
        command = [sys.executable, "-c",
                   "from pathlib import Path; Path(" + repr(self.artifact.name) +
                   ").write_text('{\"complete\": false, \"items\": [], \"total\": 1}')"]
        outcome = run_contract(spec, self.external, command)
        self.assertEqual(outcome["execution"], "COMPLETED")
        self.assertEqual(outcome["verdict"], "FAILED")
        self.assertIn("json_expected_values_not_met", outcome["checks"][0]["reasons"])
        self.assertIn("json_array_count_mismatch", outcome["checks"][0]["reasons"])

    def test_stale_and_future_mtime(self):
        self.write()
        now = time.time()
        os.utime(self.artifact, (now - 61, now - 61))
        self.assertIn("mtime_too_old", self.audit(now)["checks"][0]["reasons"])
        os.utime(self.artifact, (now + 6, now + 6))
        self.assertIn("mtime_in_future", self.audit(now)["checks"][0]["reasons"])

    def test_fenced_headings_not_counted(self):
        self.write("# Main\n~~~python\n## Not a heading\n~~~\n")
        result = self.audit()
        self.assertEqual(result["verdict"], "FAILED")
        self.assertEqual(result["checks"][0]["evidence"]["markdown_headings"], 1)

    def test_invalid_utf8(self):
        self.artifact.write_bytes(b"\xff\xfe")
        self.assertIn("invalid_utf8_markdown", self.audit()["checks"][0]["reasons"])

    def test_valid_utf8_chinese_and_bom(self):
        self.artifact.write_text("# 今日简报\n## 市场动态\n", encoding="utf-8-sig")
        self.assertEqual(self.audit()["verdict"], "OBSERVED_PASS")

    def test_absolute_root_does_not_permit_relative_escape(self):
        other = self.root / "outside.md"
        other.write_text("# Main\n## Section")
        self.artifact.symlink_to(other)
        result = self.audit()
        self.assertEqual(result["verdict"], "UNKNOWN")
        self.assertIn("path_outside_root", result["checks"][0]["reasons"])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX FIFO")
    def test_fifo_is_unknown_without_blocking(self):
        os.mkfifo(self.artifact)
        self.assertEqual(self.audit()["verdict"], "UNKNOWN")
        self.assertIn("not_regular_file", self.audit()["checks"][0]["reasons"])

    def test_inside_root_symlink_still_usable(self):
        original = self.external / "original.md"
        original.write_text("# Main\n## Section")
        self.artifact.symlink_to(original)
        self.assertEqual(self.audit()["verdict"], "OBSERVED_PASS")

    def test_invalid_new_contract_fields(self):
        for key, bad in [("min_markdown_headings", True), ("min_markdown_headings", 0),
                         ("min_markdown_headings", 1.5), ("mtime_max_age_seconds", float("inf")),
                         ("mtime_max_age_seconds", -1), ("mtime_max_age_seconds", True)]:
            spec = json.loads(json.dumps(self.spec))
            spec["checks"][0][key] = bad
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                validate_contract(spec)

    def test_contract_size_limit(self):
        self.contract.write_bytes(b" " * (MAX_CONTRACT_BYTES + 1))
        with self.assertRaises(ValueError):
            load_contract(self.contract)

    def test_contract_invalid_utf8(self):
        self.contract.write_bytes(b"\xff\xfe")
        with self.assertRaises(ValueError):
            load_contract(self.contract)

    def test_contract_rejects_repeated_rule_before_overwrite(self):
        self.contract.write_text('{"job":"daily","checks":['
                                 '{"path":"report.md","fresh":true,"fresh":false}]}')
        with self.assertRaisesRegex(ValueError, "duplicate JSON object key"):
            load_contract(self.contract)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX FIFO")
    def test_contract_fifo_is_refused(self):
        self.contract.unlink()
        os.mkfifo(self.contract)
        with self.assertRaises(ValueError):
            load_contract(self.contract)

    def test_contract_key_and_path_bounds(self):
        for change in ({"path": "a"*1025}, {"path": "bad\x00name"},
                       {"required_keys": ["a"*257]}, {"required_keys": ["a"]*129},
                       {"min_items": {"a"*257: 1}}, {"timestamp_max_age_seconds": {"": 1}}):
            spec = {"job": "test", "checks": [{"path": "report.md", **change}]}
            with self.subTest(change=str(change)[:50]), self.assertRaises(ValueError):
                validate_contract(spec)

    def test_scheduled_explicit_root_keeps_contract_outside(self):
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time()+25))
        response = self.cli("schedule-create", str(self.contract), "--root", str(self.external),
                            "--id", "separate", "--first-due-at", stamp, "--every-seconds", "60", "--count", "1")
        self.assertEqual(response.returncode, 0, response.stderr)
        run = self.cli("schedule-run", "separate", "--", sys.executable, "-c",
                       "from pathlib import Path;Path('report.md').write_text('# Main\\n## Result')")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(self.artifact.exists())
        self.assertFalse((self.root / "report.md").exists())
        self.assertEqual(json.loads(run.stdout)["receipt"]["verdict"], "VERIFIED")

    def test_run_explicit_root_and_preset(self):
        contract = self.root / "generated.json"
        init = self.cli("init", str(contract), "--job", "demo", "--artifact", "report.md",
                        "--preset", "report-markdown", "--minimum-headings", "2", "--max-age-seconds", "60")
        self.assertEqual(init.returncode, 0, init.stderr)
        response = self.cli("run", "--root", str(self.external), str(contract), "--", sys.executable,
                            "-c", "from pathlib import Path;Path('report.md').write_text('# Main\\n## Result')")
        self.assertEqual(response.returncode, 0, response.stderr)
        stale = self.cli("run", "--root", str(self.external), str(contract), "--", sys.executable, "-c", "pass")
        self.assertEqual(stale.returncode, 1, stale.stderr)

    def test_invalid_external_root_does_not_create(self):
        path = self.root / "nonexistent"
        result = self.cli("audit", str(self.contract), "--root", str(path))
        self.assertEqual(result.returncode, 2)
        self.assertFalse(path.exists())
        self.assertFalse(self.db.exists())

    def test_passive_audit_cannot_change_history_or_due(self):
        self.write()
        protocol.expect(self.db, self.spec, self.external, time.time()+30, occurrence_id="one")
        before = self.db.read_bytes()
        self.assertEqual(self.cli("audit", str(self.contract), "--root", str(self.external)).returncode, 0)
        self.assertEqual(self.db.read_bytes(), before)
        response = self.cli("due", "--job", "daily-markdown", "--within-seconds", "3600")
        self.assertEqual(response.returncode, 1)
        self.assertEqual(json.loads(response.stdout)["status"], "NO_RECENT_VERIFIED")


if __name__ == "__main__":
    unittest.main()
