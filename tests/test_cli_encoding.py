"""Regression tests for Unicode paths and redirected CLI JSON output.

All subprocesses use synthetic new directories; no data, credentials or services.
These tests validate an encoding candidate, not comprehensive Windows support.
"""
import json
import locale
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CliEncodingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="outlory-encoding-qa-")
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        cls.app = cls.scratch / "candidate.pyz"
        subprocess.run([sys.executable, str(ROOT / "scripts/build_zipapp.py"),
                        "--output", str(cls.app)], cwd=ROOT, capture_output=True, check=True, timeout=30)

    def demo(self, portable, codec):
        with tempfile.TemporaryDirectory(dir=self.scratch, prefix="scenario-") as temp:
            work = Path(temp) / "Unicode \u6d4b\u8bd5 folder"
            work.mkdir()
            requested = work / "\u4e2d\u6587 demo"
            env = dict(os.environ)
            env.pop("PYTHONIOENCODING", None)
            if codec:
                env["PYTHONIOENCODING"] = codec
            cmd = [sys.executable, str(self.app)] if portable else [sys.executable, "-m", "outlory"]
            proc = subprocess.run(cmd + ["demo", "--directory", str(requested)],
                                  cwd=work if portable else ROOT, env=env,
                                  capture_output=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("ascii", errors="replace"))
            self.assertEqual(proc.stderr, b"")
            encoding = codec or locale.getpreferredencoding(False)
            text = proc.stdout.decode(encoding)
            result = json.loads(text)
            self.assertEqual(Path(result["directory"]), requested.resolve())
            self.assertEqual(result["verified_fixture"], "VERIFIED")
            self.assertEqual(result["passive_snapshot"], "OBSERVED_PASS")
            self.assertEqual(result["unchanged_file"], "FAILED")
            self.assertEqual(result["alerts"], ["FAILED", "MISSED_START"])
            self.assertEqual(result["scope"], "local_fixture_demo_not_real_user_workflow_or_remote_delivery")
            self.assertTrue((requested / "dashboard.html").is_file())
            if codec == "cp1252":
                self.assertIn(r"\u4e2d\u6587", proc.stdout.decode("ascii"))
            elif codec == "utf-8":
                self.assertIn("\u4e2d\u6587 demo", text)

    def test_source_legacy_pipe(self):
        self.demo(False, "cp1252")

    def test_source_utf8_pipe(self):
        self.demo(False, "utf-8")

    def test_portable_default_pipe(self):
        self.demo(True, None)

    def test_portable_legacy_pipe(self):
        self.demo(True, "cp1252")

    def test_portable_utf8_pipe(self):
        self.demo(True, "utf-8")

    def test_portable_static_unicode_file_check(self):
        with tempfile.TemporaryDirectory(dir=self.scratch) as temp:
            work = Path(temp) / "Unicode \u6d4b\u8bd5 folder"
            work.mkdir()
            report = work / "\u4e2d\u6587 report.md"
            report.write_text("# Synthetic\n\n## Result\n\nData: 1\n", encoding="utf-8")
            snapshot = (report.read_bytes(), report.stat().st_mtime_ns)
            env = dict(os.environ, PYTHONIOENCODING="cp1252")
            for path, expected, code in [(report, "OBSERVED_PASS", 0), (work / "\u7f3a\u5931 report.md", "FAILED", 1)]:
                p = subprocess.run([sys.executable, str(self.app), "check-file", str(path)], cwd=work,
                                   env=env, capture_output=True, timeout=10)
                self.assertEqual(p.returncode, code, p.stderr.decode("ascii", errors="replace"))
                self.assertEqual(p.stderr, b"")
                result = json.loads(p.stdout.decode("ascii"))
                self.assertEqual(result["verdict"], expected)
                self.assertEqual(result["scope"], "static_snapshot_only_no_execution_or_delivery")
                self.assertNotIn("path", result)
                self.assertNotIn("sha256", result)
            self.assertEqual((report.read_bytes(), report.stat().st_mtime_ns), snapshot)
            self.assertFalse((work / "\u7f3a\u5931 report.md").exists())


if __name__ == "__main__":
    unittest.main()
