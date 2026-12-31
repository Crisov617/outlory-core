"""Single-file, read-only first-use check with minimal shareable output."""
from pathlib import Path

from .engine import audit_contract


def inspect(path, preset="auto", max_age=86400, minimum_headings=2, minimum_items=1):
    # Filesystem exceptions can include private user names and absolute paths.
    # Keep the final component unresolved so snapshot can check containment.
    try:
        path = Path(path).expanduser()
        root = path.parent.resolve()
        if not root.is_dir():
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        raise ValueError("the selected output directory must exist and be accessible") from None
    if not path.name or path.name == "..":
        raise ValueError("select one named output file")
    if preset == "auto":
        preset = {".md": "report-markdown", ".markdown": "report-markdown",
                  ".json": "report-json"}.get(path.suffix.lower(), "file")
    if preset not in ("file", "report-markdown", "report-json"):
        raise ValueError("unsupported file preset")
    rules = {"path": path.name, "nonempty": True, "fresh": True, "content_changed": True}
    if preset == "report-json":
        rules.update({"required_keys": ["generated_at", "items"],
                      "min_items": {"items": minimum_items},
                      "timestamp_max_age_seconds": {"generated_at": max_age}})
        assessed = ["exists", "nonempty", "json_object", "required_keys",
                    "minimum_items", "generated_at_age"]
    else:
        rules["mtime_max_age_seconds"] = max_age
        assessed = ["exists", "nonempty", "mtime_age"]
        if preset == "report-markdown":
            rules["min_markdown_headings"] = minimum_headings
            assessed.append("minimum_markdown_headings")
    audit = audit_contract({"job": "single-file-check", "checks": [rules]}, root)
    check = audit["checks"][0]
    # Explicitly select fields, rather than deleting known-sensitive keys.
    return {"schema_version": 1, "preset": preset, "verdict": audit["verdict"],
            "reasons": check["reasons"], "configured_checks": assessed,
            "unassessed": check["unassessed"], "scope": audit["scope"],
            "max_age_seconds": max_age}
