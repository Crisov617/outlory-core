"""Check the exact portable bundle, then run its trusted demo offline."""
import argparse
import hashlib
import json
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from build_release import PAYLOAD, kit_payload


def verify_kit(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular bundle file")
    with zipfile.ZipFile(path) as archive:
        if sorted(archive.namelist()) != sorted((*PAYLOAD, "SHA256SUMS.txt")):
            raise ValueError("unexpected or duplicate bundle members")
        if any(not stat.S_ISREG(item.external_attr >> 16) or item.file_size > 5 * 1024 * 1024
               for item in archive.infolist()):
            raise ValueError("non-regular or oversized bundle member")
        payload = {name: archive.read(name) for name in PAYLOAD}
        manifest = archive.read("SHA256SUMS.txt").decode("ascii")
        expected = "".join(f"{hashlib.sha256(payload[name]).hexdigest()}  {name}\n" for name in PAYLOAD)
        if manifest != expected:
            raise ValueError("bundle checksum mismatch")
        # A replacement payload can carry its own valid checksums.
        if payload != kit_payload():
            raise ValueError("bundle differs from the local rebuild")
        return payload


def smoke(path):
    payload = verify_kit(path)
    with tempfile.TemporaryDirectory(prefix="outlory-preview-smoke-") as scratch:
        folder = Path(scratch)
        for name, content in payload.items():
            (folder / name).write_bytes(content)
        app = folder / "outlory.pyz"
        version = subprocess.run([sys.executable, str(app), "--version"], cwd=folder,
                                 capture_output=True, text=True, check=True, timeout=10).stdout.strip()
        run = subprocess.run([sys.executable, str(app), "demo", "--directory", "tour"], cwd=folder,
                             capture_output=True, text=True, check=True, timeout=30)
        result = json.loads(run.stdout)
        if (result["verified_fixture"], result["passive_snapshot"], result["unchanged_file"], result["alerts"]) != (
                "VERIFIED", "OBSERVED_PASS", "FAILED", ["FAILED", "MISSED_START"]):
            raise ValueError("portable demo outcomes incorrect")
        html = (folder / "tour/dashboard.html").read_text(encoding="utf-8")
        if not all(text in html for text in ("Saved snapshot", "Outcome not verified", "Deadline missed")):
            raise ValueError("portable dashboard is incomplete")
        check = subprocess.run([sys.executable, str(app), "check-file", "tour/report.md"],
                               cwd=folder, capture_output=True, text=True, check=True, timeout=10)
        summary = json.loads(check.stdout)
        if summary["verdict"] != "OBSERVED_PASS" or "sha256" in check.stdout or "report.md" in check.stdout:
            raise ValueError("one-command private file check failed")
        missing = subprocess.run([sys.executable, str(app), "check-file", "tour/absent.md"],
                                 cwd=folder, capture_output=True, text=True, timeout=10)
        if missing.returncode != 1 or json.loads(missing.stdout)["verdict"] != "FAILED":
            raise ValueError("missing output detection failed")
        if (folder / ".outlory").exists():
            raise ValueError("unexpected default database created by check-file")
        if (folder / "outlory").exists():
            raise ValueError("unexpected unpacked source module")
        return {"kit_verified": True, "version": version, "checksums": len(PAYLOAD),
                "offline_demo_passed": True, "file_check_passed": True, "scope": "isolated portable synthetic fixture, not user agent"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path, help="Only run a trusted kit from this checkout and build environment")
    args = parser.parse_args()
    print(json.dumps(smoke(args.kit), indent=2))
