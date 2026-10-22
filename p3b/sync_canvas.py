"""Keep `canvas/flow.json` in step with the canonical `p3b/flow.json`.

The canvas is a static page, so it can only fetch files that live under
`canvas/`. That forces one copy of the flow to be duplicated - and a duplicated
config silently diverging is exactly the kind of bug that costs an evening. This
script is the only sanctioned way to produce the copy, and it refuses to write a
file that `engram flow validate` would reject.

    python sync_canvas.py           # copy canonical -> canvas
    python sync_canvas.py --check   # exit 1 if they differ (for CI)
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CANONICAL = HERE / "flow.json"
CANVAS = HERE / "canvas" / "flow.json"

# The console here is GBK; printing ✓ explodes with UnicodeEncodeError and
# turns a successful sync into a traceback. Keep output ASCII-safe.
sys.stdout.reconfigure(errors="replace")

sys.path.insert(0, str(HERE.parents[0]))
from engram import flow as flowmod  # noqa: E402


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main(argv: list[str]) -> int:
    check_only = "--check" in argv
    if not CANONICAL.exists():
        print(f"missing {CANONICAL}", file=sys.stderr)
        return 1
    payload = _load(CANONICAL)
    problems = flowmod.validate(payload)
    if problems:
        print("flow validation failed; not copying:", file=sys.stderr)
        for problem in problems:
            print(f"  x {problem}", file=sys.stderr)
        return 1

    if check_only:
        if not CANVAS.exists():
            print("canvas/flow.json missing (run: python sync_canvas.py)")
            return 1
        # Compare PARSED structure, not bytes: the two files may differ in
        # whitespace while describing the same flow, and byte equality would
        # report a false mismatch forever.
        if _load(CANVAS) != payload:
            print("canvas/flow.json differs from p3b/flow.json (run: python sync_canvas.py)")
            return 1
        print("OK: canvas/flow.json is in sync")
        return 0

    CANVAS.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(CANONICAL, CANVAS)
    print(f"OK: synced {CANONICAL.name} -> canvas/{CANVAS.name} "
          f"({len(payload.get('nodes', []))} stages)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
