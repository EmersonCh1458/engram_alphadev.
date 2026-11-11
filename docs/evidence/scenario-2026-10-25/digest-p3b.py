"""One-screen digest of a p3b run log: stages, calls, summaries, drops, insights."""

import json
import sys
from collections import Counter
from pathlib import Path

path = Path(sys.argv[1])
rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
print("events", dict(Counter(row["event"] for row in rows)))
for row in rows:
    kind = row["event"]
    if kind in ("llm_call", "model_switch", "cooldown_done", "stage", "done",
                "fact_written", "fact_dropped", "insight_written", "output_incomplete",
                "generalizations", "summary", "summary_skipped", "summary_begin"):
        keep = {k: v for k, v in row.items()
                if k in ("stage", "to", "reason", "result", "summaries", "n", "experience",
                         "completion_tokens", "tok_s", "text", "finish", "problems", "items")}
        text = json.dumps(keep, ensure_ascii=False)
        print(f"  {kind:18} {text[:200]}")
