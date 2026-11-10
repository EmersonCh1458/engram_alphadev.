"""Pick a verbatim quote from a scratch episode using the product's own reader."""

import json
import os
import sys
from pathlib import Path

home = Path(__file__).resolve().parent / "scratch-home"
os.environ["ENGRAM_HOME"] = str(home)
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from engram.config import resolve_paths  # noqa: E402
from engram.episode import EpisodeStore  # noqa: E402

store = EpisodeStore(resolve_paths(home))
episodes = sorted(p.stem for p in (home / "episodes").rglob("*.jsonl"))
print(f"episodes: {len(episodes)}")
for episode in episodes:
    text = store.text(episode)
    if len(text) < 400:
        continue
    # Prefer a slice from the middle of the first long line: distinctive and verbatim.
    for line in text.splitlines():
        line = line.strip()
        candidate = ""
        if line.startswith("{"):
            try:
                payload = json.loads(line)
            except ValueError:
                payload = {}
            value = payload.get("text")
            if isinstance(value, str):
                candidate = " ".join(value.split())[:60]
        if not candidate and 60 <= len(line) <= 300:
            candidate = line[:60]
        if candidate and candidate in text:
            (Path(__file__).resolve().parent / "p5" / "quote.txt").write_text(candidate, encoding="utf-8")
            print(f"episode={episode}")
            print(f"quote={candidate}")
            sys.exit(0)
print("no usable episode")
sys.exit(1)

