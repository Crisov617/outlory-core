from datetime import date
from pathlib import Path
import json

Path("report.json").write_text(json.dumps({"date": date.today().isoformat(), "items": ["Example item"]}) + "\n", encoding="utf-8")
