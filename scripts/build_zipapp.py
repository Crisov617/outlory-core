"""Build a portable, standard-library-only executable Python archive."""
import argparse
import io
import os
import stat
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("__init__", "__main__", "check_file", "dashboard", "demo", "engine",
           "protocol", "schedules", "store")
SOURCE_LIMIT = 512 * 1024


def source_bytes(name):
    """Read only reviewed text inputs, without following checkout symlinks."""
    path = ROOT
    for part in Path(name).parts:
        path = path / part
        if path.is_symlink():
            raise ValueError("symlink in portable source: " + name)
    if not path.is_file():
        raise ValueError("missing or non-regular portable source: " + name)
    with path.open("rb") as stream:
        content = stream.read(SOURCE_LIMIT + 1)
    if len(content) > SOURCE_LIMIT:
        raise ValueError("oversized portable source: " + name)
    content.decode("utf-8")
    return content


def archive_bytes(payload, prefix=b""):
    """Use fixed metadata so a local rebuild can verify the exact executable."""
    buffer = io.BytesIO()
    buffer.write(prefix)
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in sorted(payload):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, payload[name], compress_type=zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def license_names():
    names = ("LICENSE", "NOTICE")
    present = [name for name in names if (ROOT / name).exists() or (ROOT / name).is_symlink()]
    if present and len(present) != len(names):
        raise ValueError("LICENSE and NOTICE must be supplied together")
    return tuple(present)


def app_bytes():
    names = (f"outlory/{module}.py" for module in MODULES)
    payload = {name: source_bytes(name) for name in names}
    payload.update({name: source_bytes(name) for name in license_names()})
    payload["__main__.py"] = b"from outlory.__main__ import main\nraise SystemExit(main())\n"
    return archive_bytes(payload, prefix=b"#!/usr/bin/env python3\n")


def write_archive(destination, content, *, executable=False, replace=False):
    destination = Path(destination).expanduser().absolute()
    if destination.is_symlink() or destination.parent.is_symlink():
        raise ValueError("refusing symlink output or output directory")
    if destination.exists() and not (replace and destination.is_file()):
        raise FileExistsError(f"refusing to overwrite {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Stage beside the destination. Custom paths are always create-only,
    # even if another writer claims the name during the build.
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        staged = Path(scratch) / "archive"
        staged.write_bytes(content)
        staged.chmod(0o700 if executable else 0o600)
        if replace:
            staged.replace(destination)
        else:
            os.link(staged, destination)
    return destination


def build(destination=None):
    if destination is None:
        return write_archive(ROOT / "dist/outlory.pyz", app_bytes(), executable=True, replace=True)
    return write_archive(destination, app_bytes(), executable=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="New file only. Omit to rebuild dist/outlory.pyz.")
    print(build(parser.parse_args().output))
