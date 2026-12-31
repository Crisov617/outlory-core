"""Real, read-only local Git repository health report (no remote calls)."""
import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def generate(repo, out):
    repo = Path(repo).resolve()
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True)
    # Collect counts only; no commit subjects, author names, diffs, or source contents.
    commits = git("rev-list", "--count", "HEAD").strip()
    changes = git("status", "--porcelain").splitlines()
    tracked_files = git("ls-files", "-z").split("\0")
    report = {"generated_at": datetime.now(timezone.utc).isoformat(),
              "items": [{"metric": "commit_count", "value": int(commits)},
                        {"metric": "working_tree_change_entries", "value": len(changes)},
                        {"metric": "tracked_files", "value": sum(bool(f) for f in tracked_files)}]}
    Path(out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    generate(a.repo, a.out)
