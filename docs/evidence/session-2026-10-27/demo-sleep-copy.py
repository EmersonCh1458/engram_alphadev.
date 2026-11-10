"""End-to-end check on a *copy* of the live store.

Runs one real sleep cycle (rules only, no local model) against a temporary copy
of ~/.engram so the live database is never written. It answers one question:
does a proposal that cites a lost episode now pass the deterministic review?

Usage:
    PYTHONIOENCODING=utf-8 python -X utf8 demo-sleep-copy.py
"""

from __future__ import annotations

import json
import pathlib
import shutil
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))

from engram import sleep  # noqa: E402
from engram.config import resolve_paths  # noqa: E402
from engram.store import Store  # noqa: E402


def copy_home(dest: pathlib.Path) -> None:
    live = pathlib.Path.home() / ".engram"
    dest.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(str(live / "engram.db"))
    target = sqlite3.connect(str(dest / "engram.db"))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    shutil.copytree(live / "episodes", dest / "episodes")
    for name in ("install.json", "settings.json"):
        if (live / name).exists():
            shutil.copy2(live / name, dest / name)


def main() -> int:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="engram-copy-"))
    try:
        copy_home(tmp / "home")
        paths = resolve_paths(tmp / "home")
        report = sleep.run_sleep(paths, budget=200, skip_emergence=True)
        print(json.dumps({"run": report["run"], "status": report["status"],
                          "jobs": report.get("jobs")}, ensure_ascii=False, indent=2))
        store = Store(paths)
        try:
            for proposal in sleep.list_proposals(store):
                if proposal["run_id"] != report["run"]:
                    continue
                reviewer = proposal.get("reviewer") or {}
                print(
                    f'{proposal["kind"]:<14} {proposal["status"]:<9} '
                    f'evidence={reviewer.get("evidence")} '
                    f'problems={reviewer.get("problems")}'
                )
            return 0
        finally:
            store.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
