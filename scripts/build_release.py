"""Build a portable offline evaluation kit. Does not publish."""
import argparse
import hashlib
import json
from pathlib import Path

from build_zipapp import app_bytes, archive_bytes, source_bytes, write_archive, license_names

PAYLOAD = ("outlory.pyz", "START_HERE.md", "report-markdown.contract.json", "FEEDBACK_TEMPLATE.md") + license_names()


def kit_payload():
    payload = {
        "outlory.pyz": app_bytes(),
        "START_HERE.md": source_bytes("docs/START_HERE.md"),
        "FEEDBACK_TEMPLATE.md": source_bytes("docs/FEEDBACK_TEMPLATE.md"),
        "report-markdown.contract.json": (json.dumps({
            "job": "example-markdown", "timeout_seconds": 60, "checks": [
                {"path": "report.md", "fresh": True, "nonempty": True,
                 "content_changed": True, "min_markdown_headings": 2,
                 "mtime_max_age_seconds": 86400}]}, indent=2) + "\n").encode("utf-8"),
    }
    payload.update({name: source_bytes(name) for name in license_names()})
    return payload


def build_kit(destination):
    payload = kit_payload()
    manifest = "".join(f"{hashlib.sha256(payload[name]).hexdigest()}  {name}\n" for name in PAYLOAD)
    payload["SHA256SUMS.txt"] = manifest.encode("ascii")
    return write_archive(destination, archive_bytes(payload))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(build_kit(args.output))
