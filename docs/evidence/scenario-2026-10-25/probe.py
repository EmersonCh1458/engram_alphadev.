"""Scenario probe: DB/episode/session snapshots for the 2026-10-25 full-scenario run.

Sub-commands:
  before   -> before.json  (DB counts, node distribution, episode list, session hashes)
  after    -> after.json   (same shape; run again after the run)
  check    -> sessions-unchanged.json (recompute session hashes, diff against before.json)

Reads the live DB with mode=ro; never writes to ~/.dsh or the DB.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path

HOME = Path(os.environ.get("USERPROFILE", "")) / ".engram"
DB = HOME / "engram.db"
EPISODES = HOME / "episodes"
SESSIONS = Path(os.environ.get("USERPROFILE", "")) / ".dsh" / "sessions"
OUT = Path(__file__).resolve().parent


def db_counts() -> dict:
    conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    payload: dict = {"db_bytes": DB.stat().st_size, "db_mtime": DB.stat().st_mtime}
    payload["user_version"] = conn.execute("PRAGMA user_version").fetchone()[0]
    tables = [
        row[0]
        for row in conn.execute(
            "select name from sqlite_master where type='table' order by name"
        )
    ]
    payload["tables"] = tables
    for table in tables:
        try:
            payload[f"count_{table}"] = conn.execute(
                f'select count(*) from "{table}"'
            ).fetchone()[0]
        except sqlite3.Error as exc:  # pragma: no cover - diagnostics only
            payload[f"count_{table}"] = f"error: {exc}"
    payload["nodes_by_type_status"] = [
        dict(row)
        for row in conn.execute(
            "select type, status, count(*) as n from node group by type, status order by type, status"
        )
    ]
    payload["nodes_by_host_project"] = [
        dict(row)
        for row in conn.execute(
            "select host, project, count(*) as n from node group by host, project order by host, project"
        )
    ]
    payload["proposals_by_status"] = [
        dict(row)
        for row in conn.execute(
            "select status, kind, count(*) as n from proposal group by status, kind order by status, kind"
        )
    ]
    payload["sleep_runs"] = [
        dict(row)
        for row in conn.execute(
            "select id, status, started_at, finished_at from sleep_run order by started_at desc limit 5"
        )
    ]
    payload["pool_state"] = [
        dict(row)
        for row in conn.execute(
            "select state, count(*) as n from sleep_pool group by state"
        )
    ]
    # access_log has no `source` column: recall.record() packs it into detail JSON
    # as {"source": "cli"|"hook"|"console"|"mcp"|"test", ...}.
    payload["access_log_by_kind"] = [
        dict(row)
        for row in conn.execute(
            "select kind, count(*) as n from access_log group by kind order by n desc"
        )
    ]
    by_source: dict[str, int] = {}
    for (kind, detail) in conn.execute("select kind, detail from access_log"):
        source = "-"
        if detail:
            try:
                source = str(json.loads(detail).get("source") or "-")
            except ValueError:
                source = "-"
        key = f"{kind}:{source}"
        by_source[key] = by_source.get(key, 0) + 1
    payload["access_log_by_source"] = dict(sorted(by_source.items()))
    conn.close()
    return payload


def episode_list() -> list[dict]:
    items = []
    if EPISODES.exists():
        for path in sorted(EPISODES.rglob("*.jsonl")):
            stat = path.stat()
            items.append(
                {
                    "id": path.stem,
                    "bytes": stat.st_size,
                    "mtime": stat.st_mtime,
                    "rel": str(path.relative_to(HOME)),
                }
            )
    return items


def session_hashes() -> dict:
    """One entry per session directory at its newest schema version (capture's view)."""
    best: dict[str, tuple[int, Path]] = {}
    if not SESSIONS.exists():
        return {"root": str(SESSIONS), "exists": False, "sessions": []}
    for path in SESSIONS.glob("*/*/session*.jsonl.zstd"):
        digits = "".join(ch for ch in path.name if ch.isdigit())
        version = int(digits) if digits else 1
        key = str(path.parent)
        current = best.get(key)
        if current is None or version > current[0]:
            best[key] = (version, path)
    sessions = []
    for _key, (version, path) in sorted(
        best.items(), key=lambda kv: kv[1][1].stat().st_mtime, reverse=True
    ):
        digest = hashlib.sha256()
        size = 0
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
                size += len(chunk)
        stat = path.stat()
        sessions.append(
            {
                "session_id": path.parent.name,
                "path": str(path),
                "version": version,
                "bytes": size,
                "mtime": stat.st_mtime,
                "sha256": digest.hexdigest(),
            }
        )
    return {"root": str(SESSIONS), "exists": True, "sessions": sessions}


def snapshot() -> dict:
    return {
        "db": db_counts(),
        "episode_count": len(episode_list()),
        "episodes": episode_list(),
        "sessions": session_hashes(),
    }


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else "before"
    if command in {"before", "after"}:
        payload = snapshot()
        target = OUT / f"{command}.json"
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        db = payload["db"]
        print(f"wrote {target}")
        print(
            f"db  nodes={db.get('count_node')} edges={db.get('count_edge')} "
            f"proposals={db.get('count_proposal')} pool={db.get('count_sleep_pool')} "
            f"sleep_runs={db.get('count_sleep_run')} access={db.get('count_access_log')}"
        )
        print(f"episodes={payload['episode_count']} sessions={len(payload['sessions']['sessions'])}")
        return 0
    if command == "check":
        before = json.loads((OUT / "before.json").read_text(encoding="utf-8"))
        now = session_hashes()
        old = {item["session_id"]: item for item in before["sessions"]["sessions"]}
        new = {item["session_id"]: item for item in now["sessions"]}
        changed = []
        for key in sorted(set(old) & set(new)):
            if old[key]["sha256"] != new[key]["sha256"]:
                changed.append(
                    {
                        "session_id": key,
                        "before_sha": old[key]["sha256"],
                        "after_sha": new[key]["sha256"],
                        "before_bytes": old[key]["bytes"],
                        "after_bytes": new[key]["bytes"],
                    }
                )
        missing = sorted(set(old) - set(new))
        added = sorted(set(new) - set(old))
        panel = {
            "checked": len(old),
            "changed": changed,
            "missing_in_sessions": missing,
            "added_in_sessions": added,
            "ok": not changed and not missing and not added,
        }
        target = OUT / "sessions-unchanged.json"
        target.write_text(json.dumps(panel, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({k: panel[k] for k in ("checked", "ok")}, ensure_ascii=False))
        print(f"changed={len(changed)} missing={len(missing)} added={len(added)} -> {target}")
        return 0 if panel["ok"] else 2
    raise SystemExit(f"unknown command: {command}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
