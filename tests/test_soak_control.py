"""Safety regression for the local bounded-trial controller; no long process."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("soak_control", ROOT / "scripts/soak_control.py")
control = importlib.util.module_from_spec(spec)
spec.loader.exec_module(control)


class SoakControlTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pointer = self.root / "weekly-trial.json"
        self.addCleanup(patch.stopall)
        patch.object(control, "SCRATCH", self.root).start()
        patch.object(control, "POINTER", self.pointer).start()

    def create(self):
        folder = self.root / "soak-live-test"
        folder.mkdir()
        self.pointer.write_text(json.dumps({"folder": folder.name, "pid": 1, "started_at": 100}))
        return folder

    def test_not_started(self):
        self.assertEqual(control.describe()["status"], "NOT_STARTED")

    def test_assertion_based_pilots_refuse_optimized_mode(self):
        # Copy scripts alone so that a regression cannot start a real pilot.
        for name in ("ci_observer_pilot", "pilot", "quickstart", "recovery_pilot", "schedule_pilot"):
            with self.subTest(name=name):
                source = ROOT / "scripts" / (name + ".py")
                folder = self.root / "scripts"
                folder.mkdir(exist_ok=True)
                script = folder / source.name
                script.write_bytes(source.read_bytes())
                result = subprocess.run([sys.executable, "-O", str(script)], cwd=self.root,
                                        capture_output=True, text=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("requires assertions", result.stderr)
                self.assertFalse((self.root / ".outlory").exists())

    def test_status_uses_runner_activity_not_claim_of_liveness(self):
        folder = self.create()
        self.assertEqual(control.describe()["status"], "STARTING_OR_UNCONFIRMED")
        (folder / "runner-heartbeat.json").write_text(json.dumps({"at": time.time()}))
        self.assertEqual(control.describe()["status"], "RECENT_RUNNER_ACTIVITY")
        (folder / "runner-heartbeat.json").write_text(json.dumps({"at": time.time()-121}))
        self.assertEqual(control.describe()["status"], "STALE_OR_CLOCK_SKEW")

    def test_duplicate_trial_refused(self):
        self.create()
        with patch.object(control.subprocess, "Popen") as process:
            with self.assertRaises(ValueError):
                control.start()
            process.assert_not_called()

    def test_stop_marker_no_process_signal(self):
        folder = self.create()
        with patch.object(control.os, "kill") as kill:
            self.assertEqual(control.stop()["status"], "STOP_REQUESTED")
            self.assertTrue((folder / "STOP").exists())
            kill.assert_not_called()

    def test_summary_controls_completion(self):
        folder = self.create()
        (folder / "summary.json").write_text('{"completed":false,"passed":false}')
        self.assertEqual(control.describe()["status"], "NOT_PASSED")
        (folder / "summary.json").write_text('{"completed":true,"passed":true}')
        self.assertEqual(control.describe()["status"], "PASSED")

    def test_pointer_cannot_escape_scratch(self):
        self.pointer.write_text('{"folder":"../soak-live-bad","pid":1,"started_at":100}')
        with self.assertRaises(ValueError):
            control.describe()


if __name__ == "__main__":
    unittest.main()
