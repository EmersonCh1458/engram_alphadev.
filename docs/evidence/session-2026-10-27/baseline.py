"""Baseline / after snapshot for the 2026-10-27 full-session ingest run.

Records the live DB counters and sha256+size of every DSH session log, so the
run can prove that capture only ever READ ~/.dsh (no move, no rewrite).

Usage: python baseline.py <out.json>
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from engram.capture import list_dsh_sessions  # noqa: E402

HOME = Path.home() / ".engram"
DB = HOME / "engram.db"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def db_state() -> dict:
    con = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    try:
        counts = {}
        for table in ("node", "edge", "node_evidence", "access_log", "sleep_run",
                      "proposal", "sleep_pool", "flow_run", "persona_version"):
            counts[table] = con.execute(f"select count(*) from {table}").fetchone()[0]
        by_type = dict(
            con.execute("select type, count(*) from node group by type order by type")
        )
        by_status = dict(
            con.execute("select status, count(*) from node group by status order by status")
        )
        episodes = sum(1 for _ in (HOME / "episodes").rglob("ep_*.jsonl"))
        return {
            "counts": counts,
            "by_type": by_type,
            "by_status": by_status,
            "episode_files": episodes,
            "db_bytes": DB.stat().st_size,
            "wal_bytes": (HOME / "engram.db-wal").stat().st_size
            if (HOME / "engram.db-wal").exists()
            else 0,
        }
    finally:
        con.close()


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else Path("baseline.json")
    sessions = list_dsh_sessions()
    rows = [
        {
            "session_id": item["session_id"],
            "path": item["path"],
            "version": item["version"],
            "bytes": item["bytes"],
            "mtime": datetime.fromtimestamp(item["mtime"], tz=timezone.utc).isoformat(),
            "sha256": sha256(Path(item["path"])),
        }
        for item in sessions
    ]
    payload = {
        "captured_at": datetime.now(tz=timezone.utc).isoformat(timespec="seconds"),
        "home": str(HOME),
        "db": db_state(),
        "session_count": len(rows),
        "session_bytes": sum(row["bytes"] for row in rows),
        "sessions": rows,
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {out} sessions={len(rows)} bytes={payload['session_bytes']}")
    print(json.dumps(payload["db"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
