"""Integrity checks do not execute or extract the inspected source."""
import hashlib
import importlib.util
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("verify_source", ROOT / "scripts/verify_source.py")
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


class SourceVerificationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.good = {"README.md": b"example\n", "outlory/app.py": b"pass\n"}
        self.manifest = self.make_manifest(self.good)

    @staticmethod
    def make_manifest(files):
        return "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n"
                       for name, data in sorted(files.items())).encode("ascii")

    def bundle(self, files=None, manifest=None, prefix=""):
        files = self.good if files is None else files
        manifest = self.manifest if manifest is None else manifest
        path = self.root / "snapshot.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in {**files, "SHA256SUMS.txt": manifest}.items():
                archive.writestr(prefix + name, data)
        return path

    def test_plain_and_github_wrapped_archives(self):
        for prefix in ("", "outlory-main/"):
            report = verifier.verify(self.bundle(prefix=prefix))
            self.assertTrue(report["verified"])
            self.assertEqual(report["payload_files"], 2)

    def test_detect_changes_missing_and_extra(self):
        report = verifier.verify(self.bundle({"README.md": b"different", ".env": b"example"}))
        self.assertFalse(report["verified"])
        self.assertEqual(report["changed"], ["README.md"])
        self.assertEqual(report["missing"], ["outlory/app.py"])
        self.assertEqual(report["unexpected"], [".env"])

    def test_independent_manifest_detects_rewritten_manifest(self):
        files = {"README.md": b"changed"}
        snapshot = self.bundle(files, self.make_manifest(files))
        self.assertTrue(verifier.verify(snapshot)["verified"])
        reference = self.root / "trusted.txt"
        reference.write_bytes(self.manifest)
        result = verifier.verify(snapshot, reference)
        self.assertFalse(result["verified"])
        self.assertFalse(result["manifest_matches_reference"])

    def test_listed_checkout_files_and_no_writes(self):
        for name, data in {**self.good, "SHA256SUMS.txt": self.manifest}.items():
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
        self.assertTrue(verifier.verify(self.root)["verified"])
        (self.root / "README.md").write_bytes(b"tampered")
        self.assertEqual(verifier.verify(self.root)["changed"], ["README.md"])

    def test_checkout_symlink_rejected(self):
        (self.root / "SHA256SUMS.txt").write_bytes(self.manifest)
        (self.root / "README.md").symlink_to(self.root / "SHA256SUMS.txt")
        with self.assertRaises(ValueError):
            verifier.verify(self.root)

    def test_archive_traversal_rejected(self):
        path = self.bundle({**self.good, "../danger": b"never extract"})
        with self.assertRaises(ValueError):
            verifier.verify(path)

    def test_missing_manifest_rejected_for_checkout_and_archive(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            verifier.verify(self.root)
        archive_path = self.root / "missing.zip"
        with zipfile.ZipFile(archive_path, "x") as archive:
            archive.writestr("source/README.md", b"example")
        with self.assertRaisesRegex(ValueError, "missing"):
            verifier.verify(archive_path)

    def test_duplicate_member_rejected(self):
        path = self.bundle()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(path, "a") as archive:
                archive.writestr("README.md", b"duplicate")
        with self.assertRaises(ValueError):
            verifier.verify(path)

    def test_malformed_manifest_rejected(self):
        for raw in (b"", b"x  README.md\n", self.manifest + self.manifest,
                    b"0" * 64 + b"  ../bad\n"):
            with self.assertRaises(ValueError):
                verifier.verify(self.bundle(manifest=raw))


if __name__ == "__main__":
    unittest.main()
