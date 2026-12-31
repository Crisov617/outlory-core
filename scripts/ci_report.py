"""Produce structured evidence from this project's existing unittest workflow."""
import argparse
import json
import os
import sys
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    destination = args.out.resolve()
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    start = time.monotonic()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    ok = result.wasSuccessful() and result.testsRun > 0
    detail = {"generated_at": datetime.now(timezone.utc).isoformat(),
              "items": [{"metric": "tests_run", "value": result.testsRun},
                        {"metric": "failures", "value": len(result.failures)},
                        {"metric": "errors", "value": len(result.errors)},
                        {"metric": "skipped", "value": len(result.skipped)},
                        {"metric": "duration_seconds", "value": round(time.monotonic() - start, 3)}],
              "suite_passed": ok}
    destination.write_text(json.dumps(detail, indent=2) + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
