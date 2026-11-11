"""Live check: a lost episode is still recalled and marked `(lost)`.

Read-only demo against the live store (~/.engram): no node, evidence row or
episode file is created, changed or removed. Usage:

    PYTHONIOENCODING=utf-8 python -X utf8 demo-lost-recall.py
"""

from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))

from engram import recall  # noqa: E402
from engram.config import resolve_paths  # noqa: E402
from engram.store import Store  # noqa: E402


def main() -> int:
    home = pathlib.Path.home() / ".engram"
    paths = resolve_paths(home)
    store = Store(paths)
    try:
        result = recall.recall(store, "DSH 插件配置", limit=3)
        print(result["text"])
        print("\n--- JSON ---")
        print(json.dumps(result["cards"], ensure_ascii=False, indent=2))
        marked = [card for card in result["cards"] if card["evidence_lost"]]
        print(f"\ncards={len(result['cards'])} with lost evidence={len(marked)}")
        for card in marked:
            print(f"  {card['id']} lost={card['evidence_lost']} prov={card['evidence_provenance']}")
        return 0 if marked else 1
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
