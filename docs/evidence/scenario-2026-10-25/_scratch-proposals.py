"""Inspect scratch-home sleep proposals and their reviewer verdicts."""

import json
import os
import sqlite3
import sys
from pathlib import Path

home = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "scratch-home"
db = home / "engram.db"
conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
for row in conn.execute(
    "select id, run_id, kind, status, subject, reviewer from proposal order by created_at"
):
    reviewer = json.loads(row["reviewer"] or "null")
    problems = (reviewer or {}).get("problems", [])
    rules = (reviewer or {}).get("rules") or (reviewer or {}).get("checks") or []
    print(f"{row['kind']:14} {row['status']:14} {row['id']}  {row['subject'][:34]}")
    if problems:
        for problem in problems[:4]:
            print(f"      - {problem}")
    if rules:
        print(f"      rules: {json.dumps(rules, ensure_ascii=False)[:300]}")
