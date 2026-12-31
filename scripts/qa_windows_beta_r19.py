"""Independent smoke test of the frozen public Outlory beta (synthetic data only).

No user data, credentials, telemetry, package installation, or managed services.
Run with --archive to verify local known bytes or --download for an unauthenticated
HTTPS GET of the official public release asset. Only exact reviewed bytes execute.
Not a full Windows compatibility or security certification.
"""
import argparse
import hashlib
import json
import locale
import os
import platform
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

URL = "https://github.com/Crisov617/outlory-core/releases/download/v0.1.0-beta.1/Outlory-v0.1.0-beta.1.zip"
DIGEST = "8852990320a880b1c6d9eccfd4b1dfcb62482604e35a17f5790de8d39e225e2c"
VERSION = "0.1.0-beta.1"
PAYLOAD = {"outlory.pyz", "START_HERE.md", "report-markdown.contract.json", "FEEDBACK_TEMPLATE.md", "LICENSE", "NOTICE"}
EXPECTED_SIZE = 39437


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def download(path):
    # urllib starts with a new opener, no cookie jar, no token, no auth headers.
    # Do not print redirect target, which may contain ephemeral signed query data.
    request = urllib.request.Request(URL, headers={"User-Agent": "Outlory-release-QA/1"})
    with urllib.request.urlopen(request, timeout=35) as response:
        require(response.status == 200, "download did not return HTTP 200")
        require(response.geturl().startswith("https://"), "download did not finish over HTTPS")
        data = response.read(EXPECTED_SIZE + 1)
    require(len(data) == EXPECTED_SIZE and sha(data) == DIGEST, "download bytes differ from frozen release")
    path.write_bytes(data)


def unpack(archive, folder):
    data = archive.read_bytes()
    require(len(data) == EXPECTED_SIZE and sha(data) == DIGEST, "not the reviewed frozen beta archive")
    with zipfile.ZipFile(archive) as kit:
        require(sorted(kit.namelist()) == sorted(PAYLOAD | {"SHA256SUMS.txt"}), "bundle inventory mismatch")
        require(all(stat.S_ISREG(z.external_attr >> 16) and z.file_size < 512 * 1024
                    for z in kit.infolist()), "nonregular or oversized ZIP entry")
        contents = {name: kit.read(name) for name in PAYLOAD}
        checksums = kit.read("SHA256SUMS.txt").decode("ascii").splitlines()
        require(sorted(checksums) == sorted(f"{sha(value)}  {name}" for name, value in contents.items()),
                "manifest mismatch")
        folder.mkdir()
        for name, value in contents.items():
            (folder / name).write_bytes(value)
    return len(contents)


def cli(folder, *args, code=0):
    # Deliberately keep default stdout encoding so a redirected Unicode-path
    # demo exercises the platform default. No path or raw output is logged.
    p = subprocess.run([sys.executable, "outlory.pyz", *map(str, args)], cwd=folder,
                       capture_output=True, timeout=30)
    require(p.returncode == code, f"{args[0]} returned {p.returncode}, expected {code}")
    require(not p.stderr, f"{args[0]} reported unexpected stderr")
    return p.stdout.decode(locale.getpreferredencoding(False))


def json_cli(folder, *args, code=0):
    return json.loads(cli(folder, *args, code=code))


def assert_demo(folder, directory):
    d = json_cli(folder, "demo", "--directory", directory)
    require(d["verified_fixture"] == "VERIFIED", "verified fixture verdict")
    require(d["passive_snapshot"] == "OBSERVED_PASS", "passive verdict")
    require(d["unchanged_file"] == "FAILED", "unchanged file not detected")
    require(d["alerts"] == ["FAILED", "MISSED_START"], "missing expected alerts")
    html = (folder / directory / "dashboard.html").read_text(encoding="utf-8")
    require(all(s in html for s in ("Saved snapshot", "Outcome not verified", "Deadline missed")),
            "dashboard content unavailable")


def check(folder, path, verdict, code, *extra, reason=None):
    raw = cli(folder, "check-file", path, *extra, code=code)
    x = json.loads(raw)
    require(x["verdict"] == verdict, "unexpected static file verdict")
    if reason is not None:
        require(reason in x["reasons"], "expected reason missing")
    require(x["scope"] == "static_snapshot_only_no_execution_or_delivery", "incorrect scope")
    require(not any(k in x for k in ("path", "sha256", "content", "command")), "private identity field leaked")
    require(str(path) not in raw and path.name not in raw, "private file identity leaked")
    return x


def probes(archive, base, mode):
    results = []
    folder = base / "portable"

    def run(name, action):
        try:
            action()
            results.append({"probe": name, "passed": True})
            return True
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, KeyError, zipfile.BadZipFile) as e:
            # Deliberate safe short messages; don't dump raw stderr or tracebacks.
            detail = str(e) if type(e) is ValueError else type(e).__name__
            results.append({"probe": name, "passed": False, "reason": detail[:120]})
            return False

    if not run("exact_zip_and_six_manifest_members", lambda: require(unpack(archive, folder) == 6, "payload count")):
        return results
    run("version", lambda: require(cli(folder, "--version").strip() == VERSION, "wrong version"))
    run("ascii_path_demo_and_dashboard", lambda: assert_demo(folder, "demo"))
    run("unicode_space_path_demo_and_dashboard", lambda: assert_demo(folder, "Unicode \u6d4b\u8bd5 demo"))

    fixture = folder / "Unicode \u6d4b\u8bd5 files"
    fixture.mkdir()
    md = fixture / "Report \u62a5\u544a 1.md"
    md.write_text("# Synthetic report\n\n## Results\n\nExample value: 3\n", encoding="utf-8")
    before = (sha(md.read_bytes()), md.stat().st_mtime_ns)

    def read_only():
        check(folder, md, "OBSERVED_PASS", 0)
        require((sha(md.read_bytes()), md.stat().st_mtime_ns) == before, "source changed during read-only check")
    run("unicode_space_real_file_snapshot_read_only", read_only)

    missing = fixture / "Missing report.md"
    def absent():
        check(folder, missing, "FAILED", 1, reason="missing_file")
        require(not missing.exists(), "missing file created")
    run("missing_local_file", absent)

    stale = fixture / "Stale report.md"
    stale.write_bytes(md.read_bytes())
    old = time.time() - 600
    os.utime(stale, (old, old))
    run("stale_local_file", lambda: check(folder, stale, "FAILED", 1, "--max-age-seconds", "60", reason="mtime_too_old"))

    valid = fixture / "Data report.json"
    valid.write_text(json.dumps({"generated_at": datetime.now(timezone.utc).isoformat(), "items": [1]}), encoding="utf-8")
    run("valid_json_local_output", lambda: check(folder, valid, "OBSERVED_PASS", 0))
    broken = fixture / "Bad report.json"
    broken.write_text("{}", encoding="utf-8")
    run("incomplete_json_local_output", lambda: check(folder, broken, "FAILED", 1, reason="required_keys_missing"))
    run("no_default_db_side_effect", lambda: require(not (folder / ".outlory").exists(), "default DB directory created"))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--archive", type=Path)
    group.add_argument("--download", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="outlory-r19-qa-") as scratch:
        base = Path(scratch)
        mode = "local_archive" if args.archive else "network_get_no_credentials"
        archive = args.archive
        if args.download:
            archive = base / "frozen.zip"
            try:
                download(archive)
                print("Anonymous public release download: verified SHA-256 and size", flush=True)
            except (OSError, ValueError) as e:
                print(json.dumps({"mode": mode, "download_verified": False, "error_type": type(e).__name__}), flush=True)
                return 1
        results = probes(archive, base, mode)
        summary = {"platform": platform.system(), "python": platform.python_version(), "mode": mode,
                   "scope": "synthetic released portable smoke only; no full platform support claim",
                   "probes": results, "passed": sum(r["passed"] for r in results), "total": len(results)}
        print(json.dumps(summary, indent=2))
        return 0 if len(results) == 10 and all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
