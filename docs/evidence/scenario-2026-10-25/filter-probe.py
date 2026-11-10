"""P3 filtering probe: exercise the filter surface over HTTP and compare with the DB.

Run against a read-only `engram serve` (port 8766) and write filter-probe.json.
Every check is recorded as {name, ok, detail} so the report can quote it.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8766"
HOME = Path(os.environ.get("USERPROFILE", "")) / ".engram"
DB = HOME / "engram.db"
OUT = Path(__file__).resolve().parent
REPO = OUT.parents[2]
sys.path.insert(0, str(REPO))
checks: list[dict] = []


def get(path: str, **params) -> tuple[int, object, float]:
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=30) as resp:
            body = resp.read()
            status = resp.status
    except urllib.error.HTTPError as exc:
        body, status = exc.read(), exc.code
    elapsed = (time.perf_counter() - start) * 1000
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        payload = body.decode("utf-8", "replace")[:200]
    return status, payload, round(elapsed, 1)


def check(name: str, ok: bool, detail: object) -> None:
    checks.append({"name": name, "ok": bool(ok), "detail": detail})
    print(f"[{'ok' if ok else 'FAIL'}] {name}")


def db_rows(query: str, *args) -> list:
    conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    try:
        return conn.execute(query, args).fetchall()
    finally:
        conn.close()


def main() -> int:
    total = db_rows("select count(*) from node")[0][0]
    by_type = dict(db_rows("select type, count(*) from node group by type"))
    by_status = dict(db_rows("select status, count(*) from node group by status"))
    by_host = dict(db_rows("select host, count(*) from node group by host"))
    by_project = dict(db_rows("select project, count(*) from node group by project"))

    # 1. Facets must agree with the DB (the dropdowns are built from them).
    status, facets, ms = get("/api/facets")
    body = facets.get("facets", {}) if isinstance(facets, dict) else {}
    check("facets:200", status == 200, {"status": status, "ms": ms})
    for key, truth in (("types", by_type), ("statuses", by_status), ("hosts", by_host)):
        got = sorted(v for v in body.get(key, []) if v)
        check(f"facets:{key}_match_db", got == sorted(truth), {"api": got, "db": sorted(truth)})

    # 2. No filter == every node, in one page.
    status, all_nodes, ms = get("/api/nodes", limit=1000)
    items = all_nodes.get("items", []) if isinstance(all_nodes, dict) else []
    check("nodes:unfiltered_total", len(items) == total, {"api": len(items), "db": total, "ms": ms})

    # 3. Type filter.
    status, payload, ms = get("/api/nodes", type="experience", limit=1000)
    items = payload.get("items", []) if isinstance(payload, dict) else []
    check(
        "nodes:type=experience",
        len(items) == by_type.get("experience", 0) and all(i["type"] == "experience" for i in items),
        {"api": len(items), "db": by_type.get("experience", 0), "ms": ms},
    )

    # 4. Type + status combined.
    status, payload, ms = get("/api/nodes", type="experience", status="draft", limit=1000)
    items = payload.get("items", []) if isinstance(payload, dict) else []
    truth = db_rows("select count(*) from node where type='experience' and status='draft'")[0][0]
    check(
        "nodes:type+status",
        len(items) == truth and all(i["type"] == "experience" and i["status"] == "draft" for i in items),
        {"api": len(items), "db": truth, "ms": ms},
    )

    # 5. Host filter.
    status, payload, ms = get("/api/nodes", host="dsh", limit=1000)
    items = payload.get("items", []) if isinstance(payload, dict) else []
    check("nodes:host=dsh", len(items) == by_host.get("dsh", 0), {"api": len(items), "db": by_host.get("dsh", 0), "ms": ms})

    # 6. Pagination: walk 7-at-a-time, no duplicates, every node once, has_more honest.
    seen: list[str] = []
    offset = 0
    pages = 0
    while True:
        status, payload, ms = get("/api/nodes", limit=7, offset=offset)
        items = payload.get("items", []) if isinstance(payload, dict) else []
        seen.extend(i["id"] for i in items)
        pages += 1
        if not payload.get("has_more"):
            break
        offset += 7
        if pages > 40:
            break
    check(
        "nodes:pagination_walk",
        len(seen) == total and len(set(seen)) == total,
        {"pages": pages, "rows": len(seen), "unique": len(set(seen)), "db": total},
    )

    # 7. Search: the index is a projection (store.node_text), not the raw JSON
    # body, so truth is computed with the same projection. ASCII and 2-char CJK
    # (the LIKE fallback) both recorded with timing.
    from engram.model import node_text

    projection: dict[str, str] = {}
    for nid, ntype, body in db_rows("select id, type, body from node"):
        try:
            projection[nid] = node_text(ntype, json.loads(body))
        except (TypeError, ValueError):
            projection[nid] = ""
    for query in ("engram", "筛", "人格"):
        status, payload, ms = get("/api/nodes", q=query, limit=1000)
        items = payload.get("items", []) if isinstance(payload, dict) else []
        truth = sorted(nid for nid, text in projection.items() if query.lower() in text.lower())
        got = sorted(i["id"] for i in items)
        check(
            f"nodes:q={query}",
            status == 200 and got == truth,
            {"api": len(got), "projection": len(truth), "ms": ms, "missing": sorted(set(truth) - set(got))[:3]},
        )


    # 8. A type with no rows returns an empty page (no phantom "all" fallback).
    status, payload, ms = get("/api/nodes", type="entity", limit=1000)
    items = payload.get("items", []) if isinstance(payload, dict) else []
    check("nodes:type=entity_empty", status == 200 and items == [], {"api": len(items), "ms": ms})

    # 9. Unknown node id (deep link to a node that does not exist).
    status, payload, ms = get("/api/node/ghost-node")
    check("node:unknown_is_404", status == 404, {"status": status, "body": payload if not isinstance(payload, dict) else payload.get("error")})

    # 10. A node outside the current filter window is still reachable by id (deep link).
    draft_lesson = db_rows("select id from node where type='lesson' and status='draft' limit 1")
    if draft_lesson:
        node_id = draft_lesson[0][0]
        status, payload, ms = get(f"/api/node/{node_id}")
        check(
            "node:deep_link_outside_filter",
            status == 200 and isinstance(payload, dict) and (payload.get("node") or {}).get("id") == node_id,
            {"id": node_id, "status": status, "keys": sorted(payload)[:6] if isinstance(payload, dict) else None},
        )

    # 11. Proposals filter used by the review queue.
    for wanted in ("denied", "approved", "pending_review"):
        status, payload, ms = get("/api/proposals", status=wanted)
        items = payload.get("items", []) if isinstance(payload, dict) else []
        truth = db_rows("select count(*) from proposal where status=?", wanted)[0][0]
        check(f"proposals:status={wanted}", len(items) == truth, {"api": len(items), "db": truth, "ms": ms})

    failed = [c["name"] for c in checks if not c["ok"]]
    summary = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "base": BASE,
        "db": {"nodes": total, "by_type": by_type, "by_status": by_status, "by_host": by_host, "by_project": by_project},
        "checks": checks,
        "failed": failed,
    }
    (OUT / "filter-probe.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{len(checks) - len(failed)}/{len(checks)} checks passed -> filter-probe.json")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
