"""Read-only first-use regression tests, including privacy and honest verdicts."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

from outlory.check_file import inspect

ROOT = Path(__file__).resolve().parents[1]


class CheckFileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "private-user-name.md"
        self.db = self.folder / "should-not-exist.sqlite3"

    def write(self, body="# Heading\n## Another\nPRIVATE-TEXT\n"):
        self.path.write_text(body, encoding="utf-8")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "outlory", "--db",
                               str(self.db), "check-file", *args], cwd=ROOT,
                              capture_output=True, text=True, timeout=10)

    def test_markdown_auto_no_contract_or_db_and_minimal_output(self):
        self.write()
        before = self.path.stat().st_mtime_ns, self.path.read_bytes()
        result = self.cli(str(self.path))
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["verdict"], "OBSERVED_PASS")
        self.assertEqual(data["preset"], "report-markdown")
        self.assertEqual(data["unassessed"], ["fresh", "content_changed"])
        for forbidden in (str(self.folder), self.path.name, "PRIVATE-TEXT", "sha256",
                          hashlib.sha256(before[1]).hexdigest(), "observed_at"):
            self.assertNotIn(forbidden, result.stdout)
        self.assertEqual((self.path.stat().st_mtime_ns, self.path.read_bytes()), before)
        self.assertEqual(list(self.folder.iterdir()), [self.path])

    def test_missing_and_stale(self):
        result = self.cli(str(self.path))
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing_file", json.loads(result.stdout)["reasons"])
        self.write()
        os.utime(self.path, (time.time()-100, time.time()-100))
        result = self.cli(str(self.path), "--max-age-seconds", "60")
        self.assertEqual(result.returncode, 1)
        self.assertIn("mtime_too_old", json.loads(result.stdout)["reasons"])

    def test_auto_json_checks_embedded_timestamp(self):
        path = self.folder / "report.JSON"
        path.write_text(json.dumps({"generated_at": datetime.now(timezone.utc).isoformat(), "items": [1]}))
        self.assertEqual(inspect(path)["verdict"], "OBSERVED_PASS")
        path.write_text(json.dumps({"generated_at": "2020-01-01T00:00:00+00:00", "items": [1]}))
        self.assertIn("json_timestamp_too_old", inspect(path)["reasons"])
        path.write_text("{}")
        self.assertEqual(inspect(path)["verdict"], "FAILED")

    def test_generic_file_checks_mtime(self):
        path = self.folder / "report.txt"
        path.write_text("test")
        self.assertEqual(inspect(path)["preset"], "file")
        self.assertEqual(inspect(path)["verdict"], "OBSERVED_PASS")
        os.utime(path, (time.time()-120, time.time()-120))
        self.assertIn("mtime_too_old", inspect(path, max_age=60)["reasons"])

    def test_ambiguous_or_nonfinite_json_never_passes(self):
        path = self.folder / "private.json"
        stamp = datetime.now(timezone.utc).isoformat()
        for fields in ('"items":[],"items":["private"]',
                       '"items":[{"private":1,"private":2}]',
                       '"items":[1e9999]', '"items":[NaN]'):
            with self.subTest(fields=fields):
                path.write_text('{"generated_at":"' + stamp + '",' + fields + '}')
                result = inspect(path)
                self.assertEqual(result["verdict"], "FAILED")
                self.assertEqual(result["reasons"], ["not_json_object"])
                self.assertNotIn("private", json.dumps(result))

    def test_unresolvable_parent_omits_private_identity_on_stderr(self):
        loop = self.folder / "private-loop"
        loop.symlink_to(loop, target_is_directory=True)
        result = self.cli(str(loop / self.path.name))
        self.assertEqual(result.returncode, 2)
        self.assertIn("directory", result.stderr)
        for forbidden in (str(self.folder), loop.name, self.path.name, "Traceback"):
            self.assertNotIn(forbidden, result.stdout + result.stderr)
        self.assertFalse(self.db.exists())

    def test_override_and_malformed_markdown(self):
        self.write("not headings")
        self.assertEqual(inspect(self.path)["verdict"], "FAILED")
        self.assertEqual(inspect(self.path, preset="file")["verdict"], "OBSERVED_PASS")

    def test_directory_unknown(self):
        self.path.mkdir()
        report = inspect(self.path)
        self.assertEqual(report["verdict"], "UNKNOWN")
        self.assertIn("not_regular_file", report["reasons"])

    def test_oversized_file_unknown(self):
        self.path.write_bytes(b"x" * (8 * 1024 * 1024 + 1))
        result = inspect(self.path)
        self.assertEqual(result["verdict"], "UNKNOWN")
        self.assertIn("file_too_large", result["reasons"])

    def test_symlink_escape_unknown(self):
        external = self.folder / "external"
        external.mkdir()
        target = external / "outside.md"
        target.write_text("# Main\n## Other")
        local = self.folder / "local"
        local.mkdir()
        link = local / "link.md"
        link.symlink_to(target)
        result = self.cli(str(link))
        self.assertEqual(result.returncode, 2)
        self.assertIn("path_outside_root", json.loads(result.stdout)["reasons"])

    def test_invalid_age_or_missing_parent_does_not_write(self):
        self.write()
        for args in ((str(self.path), "--max-age-seconds", "nan"),
                     (str(self.folder / "not-created" / "report.md"),)):
            result = self.cli(*args)
            self.assertEqual(result.returncode, 2)
        self.assertEqual(list(self.folder.iterdir()), [self.path])
