"""Read-only integrity check for a source ZIP, GitHub ZIP, or clean checkout.

A checksum manifest is not a signature. Use an independently trusted manifest
when comparing a downloaded snapshot to a previously reviewed candidate.
Nothing is extracted or executed.
"""
import argparse
import hashlib
import json
import re
import stat
import zipfile
from pathlib import Path

MANIFEST = "SHA256SUMS.txt"
MAX_MEMBERS = 256
MAX_BYTES = 5 * 1024 * 1024
SAFE_NAME = re.compile(r"[A-Za-z0-9._/-]+")
LINE = re.compile(r"([a-f0-9]{64})  (.+)")


def safe_name(name):
    if not SAFE_NAME.fullmatch(name) or any(p in ("", ".", "..") for p in name.split("/")):
        raise ValueError("unsafe member or manifest path")
    return name


def parse_manifest(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError("oversized manifest")
    entries = {}
    for line in raw.decode("ascii").splitlines():
        match = LINE.fullmatch(line)
        if not match:
            raise ValueError("malformed manifest")
        digest, name = match.groups()
        safe_name(name)
        if name == MANIFEST or name in entries:
            raise ValueError("self-referential or duplicate manifest member")
        entries[name] = digest
    if not entries or len(entries) > MAX_MEMBERS:
        raise ValueError("invalid manifest member count")
    return entries


def read_file(root, name):
    path = root
    for part in safe_name(name).split("/"):
        path = path / part
        if path.is_symlink():
            raise ValueError("symlink in checkout")
    if not path.is_file():
        return None
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("oversized checkout member")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("oversized checkout member")
    return data


def compare(entries, get, actual_names=None):
    missing, changed = [], []
    for name, digest in sorted(entries.items()):
        data = get(name)
        if data is None:
            missing.append(name)
        elif hashlib.sha256(data).hexdigest() != digest:
            changed.append(name)
    unexpected = sorted(actual_names - set(entries) - {MANIFEST}) if actual_names is not None else []
    return missing, changed, unexpected


def verify(target, expected_manifest=None):
    target = Path(target)
    if target.is_symlink():
        raise ValueError("symlink target")
    if expected_manifest is not None:
        reference = Path(expected_manifest)
        if reference.is_symlink() or not reference.is_file() or reference.stat().st_size > MAX_BYTES:
            raise ValueError("invalid independent manifest")
        expected = reference.read_bytes()
    else:
        expected = None

    def check(get, names, scope):
        embedded = get(MANIFEST)
        if embedded is None:
            raise ValueError("embedded SHA256SUMS.txt missing")
        parse_manifest(embedded)
        entries = parse_manifest(expected if expected is not None else embedded)
        missing, changed, unexpected = compare(entries, get, names)
        manifest_matches = expected is None or expected == embedded
        return {
            "verified": not (missing or changed or unexpected or not manifest_matches),
            "reference": "independent_manifest" if expected is not None else "embedded_manifest",
            "manifest_matches_reference": manifest_matches,
            "payload_files": len(entries),
            "missing": missing, "changed": changed, "unexpected": unexpected,
            "scope": scope,
            "checksums_not_signatures": True,
        }

    if target.is_dir():
        return check(lambda name: read_file(target, name), None,
                     "listed checkout files only; extra working files not checked")
    with zipfile.ZipFile(target) as archive:
        members = archive.infolist()
        if len(members) > MAX_MEMBERS * 2:
            raise ValueError("too many ZIP entries")
        seen, files = set(), {}
        for info in members:
            name = safe_name(info.filename.rstrip("/") if info.is_dir() else info.filename)
            mode = stat.S_IFMT(info.external_attr >> 16)
            valid_modes = (0, stat.S_IFDIR) if info.is_dir() else (0, stat.S_IFREG)
            if name in seen or mode not in valid_modes:
                raise ValueError("duplicate or non-regular ZIP member")
            seen.add(name)
            if not info.is_dir():
                if info.file_size > MAX_BYTES:
                    raise ValueError("oversized ZIP member")
                files[name] = info
        if len(files) > MAX_MEMBERS or sum(i.file_size for i in files.values()) > 20 * MAX_BYTES:
            raise ValueError("ZIP size or file count exceeded")
        if MANIFEST not in files:
            tops = {name.split("/")[0] for name in seen}
            if len(tops) != 1:
                raise ValueError("expected one ZIP wrapper")
            prefix = next(iter(tops)) + "/"
            if any(not name.startswith(prefix) for name in files):
                raise ValueError("invalid ZIP wrapper")
            files = {name[len(prefix):]: info for name, info in files.items()}
        return check(lambda name: archive.read(files[name]) if name in files else None,
                     set(files), "exact ZIP file inventory; no extraction or execution")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--expected-manifest", type=Path)
    args = parser.parse_args()
    try:
        result = verify(args.target, args.expected_manifest)
    except (OSError, ValueError, UnicodeError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        print(json.dumps({"verified": False, "error": "invalid_or_unreadable_source"}))
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result["verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
