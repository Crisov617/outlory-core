"""Portable demo and private release archive tests."""
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from outlory import demo

ROOT = Path(__file__).resolve().parents[1]
MODULES = {"__init__", "__main__", "check_file", "dashboard", "demo", "engine",
           "protocol", "schedules", "store"}


LICENSES = {name for name in ("LICENSE", "NOTICE") if (ROOT / name).is_file()}


class PortableTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def _checkout(self):
        for folder, files in (
                ("scripts", ["build_zipapp.py", "build_release.py"]),
                ("outlory", [module + ".py" for module in MODULES]),
                ("docs", ["START_HERE.md", "FEEDBACK_TEMPLATE.md"])):
            (self.root / folder).mkdir()
            for name in files:
                shutil.copyfile(ROOT / folder / name, self.root / folder / name)

        for name in LICENSES:
            shutil.copyfile(ROOT / name, self.root / name)

    def _build(self, script, *args):
        return subprocess.run([sys.executable, str(self.root / "scripts" / script), *args],
                              cwd=self.root, capture_output=True, text=True, timeout=20)

    def test_default_rebuild_only_includes_reviewed_modules(self):
        self._checkout()
        package = self.root / "outlory"
        (package / "unreviewed.py").write_text("extra")
        (package / "fixture.txt").write_text("synthetic")
        (package / "alias").symlink_to(package / "fixture.txt")
        app = self.root / "dist/outlory.pyz"
        proc = self._build("build_zipapp.py")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with zipfile.ZipFile(app) as archive:
            self.assertCountEqual(archive.namelist(), ["__main__.py"] +
                                  [f"outlory/{module}.py" for module in MODULES] + sorted(LICENSES))
        before = app.read_bytes()
        app.write_bytes(b"old build")
        proc = self._build("build_zipapp.py")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(app.read_bytes(), before)

    def test_license_and_notice_must_be_paired(self):
        self._checkout()
        (self.root / "LICENSE").write_text("synthetic")
        if (self.root / "NOTICE").exists():
            (self.root / "NOTICE").unlink()
        result = self._build("build_zipapp.py")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must be supplied together", result.stderr)

    def test_zipapp_refuses_existing_custom_path_and_symlink(self):
        self._checkout()
        target = self.root / "keep.pyz"
        target.write_bytes(b"keep")
        link = self.root / "alias.pyz"
        link.symlink_to(target)
        for output in (link, target):
            proc = self._build("build_zipapp.py", "--output", str(output))
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(target.read_bytes(), b"keep")
        self.assertTrue(link.is_symlink())

    def test_release_refuses_symlinked_module_or_doc(self):
        self._checkout()
        output = self.root / "bundle.zip"
        for name in ("outlory/demo.py", "docs/START_HERE.md"):
            path = self.root / name
            path.unlink()
            path.symlink_to(ROOT / name)
            proc = self._build("build_release.py", "--output", str(output))
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("symlink in portable source", proc.stderr)
            self.assertFalse(output.exists())
            path.unlink()
            shutil.copyfile(ROOT / name, path)

    def test_smoke_rejects_modified_app_even_with_updated_manifest(self):
        self._checkout()
        original, altered = self.root / "original.zip", self.root / "altered.zip"
        proc = self._build("build_release.py", "--output", str(original))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with zipfile.ZipFile(original) as source, zipfile.ZipFile(altered, "x") as out:
            app = io.BytesIO(source.read("outlory.pyz"))
            with zipfile.ZipFile(app, "a") as inner:
                inner.writestr("extra.txt", "synthetic")
            old_digest = hashlib.sha256(source.read("outlory.pyz")).hexdigest()
            new_digest = hashlib.sha256(app.getvalue()).hexdigest()
            for info in source.infolist():
                data = source.read(info)
                if info.filename == "outlory.pyz":
                    data = app.getvalue()
                elif info.filename == "SHA256SUMS.txt":
                    data = data.replace(old_digest.encode(), new_digest.encode())
                out.writestr(info, data)
        proc = subprocess.run([sys.executable, str(ROOT / "scripts/release_smoke.py"), str(altered)],
                              cwd=self.root, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("differs from the local rebuild", proc.stderr)

    def test_new_directory_demo_real_faults(self):
        folder = self.root / "demo"
        result = demo.run(folder)
        self.assertEqual(result["verified_fixture"], "VERIFIED")
        self.assertEqual(result["passive_snapshot"], "OBSERVED_PASS")
        self.assertEqual(result["unchanged_file"], "FAILED")
        self.assertEqual(result["alerts"], ["FAILED", "MISSED_START"])
        self.assertTrue((folder / "dashboard.html").exists())

    def test_existing_directory_never_overwritten(self):
        folder = self.root / "exists"
        folder.mkdir()
        sentinel = folder / "sentinel"
        sentinel.write_text("do not touch")
        with self.assertRaises(FileExistsError):
            demo.run(folder)
        self.assertEqual(list(folder.iterdir()), [sentinel])

    def test_demo_rejects_symlink(self):
        missing = self.root / "missing"
        symlink = self.root / "link"
        symlink.symlink_to(missing, target_is_directory=True)
        with self.assertRaises(ValueError):
            demo.run(symlink)
        self.assertFalse(missing.exists())

    def test_release_destination_symlink_not_followed(self):
        path = self.root / "missing.zip"
        link = self.root / "link.zip"
        link.symlink_to(path)
        proc = subprocess.run([sys.executable, str(ROOT / "scripts/build_release.py"), "--output", str(link)],
                              cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(path.exists())

    def test_release_bundle_contains_allowlisted_files_and_checksums(self):
        archive = self.root / "private.zip"
        proc = subprocess.run([sys.executable, str(ROOT / "scripts/build_release.py"), "--output", str(archive)],
                              cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with zipfile.ZipFile(archive) as bundle:
            self.assertEqual(set(bundle.namelist()), {"outlory.pyz", "START_HERE.md",
                                                         "report-markdown.contract.json", "FEEDBACK_TEMPLATE.md", "SHA256SUMS.txt"} | LICENSES)
            if LICENSES:
                with zipfile.ZipFile(io.BytesIO(bundle.read("outlory.pyz"))) as app:
                    for name in LICENSES:
                        self.assertEqual(app.read(name), (ROOT / name).read_bytes())
                        self.assertEqual(bundle.read(name), (ROOT / name).read_bytes())
        before = archive.read_bytes()
        repeat = subprocess.run([sys.executable, str(ROOT / "scripts/build_release.py"), "--output", str(archive)],
                                cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(repeat.returncode, 0)
        self.assertEqual(archive.read_bytes(), before)
        smoke = subprocess.run([sys.executable, str(ROOT / "scripts/release_smoke.py"), str(archive)],
                               cwd=self.root, capture_output=True, text=True, timeout=30)
        self.assertEqual(smoke.returncode, 0, smoke.stderr)
        self.assertTrue(json.loads(smoke.stdout)["offline_demo_passed"])


if __name__ == "__main__":
    unittest.main()
