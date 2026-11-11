"""Prove the provenance-aware `emergence.support` rule on a copy of the live DB.

Cases (no writes to the live home):
  A. every draft `p3b-fact` insight is reviewed as job_emergence would queue it
     -> must be `accepted` (one session is the honest support for a fact);
  B. the same insight after dropping `source` from its body (what a reflect-path
     abstraction looks like) -> must be `rejected`;
  C. a payload that self-declares `source: p3b-fact` on a node without it
     -> must be `rejected` (provenance comes from the node).

Uses `Connection.backup()` for the snapshot because the store is in WAL mode.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from engram.config import resolve_paths  # noqa: E402
from engram.sleep import list_proposals, record_proposal, review_proposal  # noqa: E402
from engram.store import Store  # noqa: E402

LIVE = Path(os.environ["USERPROFILE"]) / ".engram"
OUT = Path(__file__).resolve().parent
WORK = OUT / "verify-home"
CASE = {"n": 0}


def snapshot(dst_home: Path) -> None:
    dst_home.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{(LIVE / 'engram.db').as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(str(dst_home / "engram.db"))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    episodes = dst_home / "episodes"
    if episodes.exists():
        shutil.rmtree(episodes)
    if (LIVE / "episodes").exists():
        shutil.copytree(LIVE / "episodes", episodes)


def proposal_for(store: Store, node: dict, *, payload_source: str | None = None) -> dict:
    body = node["body"] if isinstance(node["body"], dict) else json.loads(node["body"])
    payload = {
        "insight": node["id"],
        "pattern": body.get("pattern", node.get("title", "")),
        "supported_by": body.get("supported_by", []),
        "counter_hint": body.get("counter_hint", ""),
    }
    if payload_source is not None:
        payload["source"] = payload_source
    return {"kind": "emergence", "payload": payload}


def verdict(store: Store, node: dict, **kwargs) -> tuple[str, dict]:
    # review_proposal writes its verdict back onto the proposal row, and the row
    # needs a real sleep_run, so build both instead of a hand-made dict.
    CASE["n"] += 1
    store.conn.execute(
        "INSERT OR IGNORE INTO sleep_run (id, started_at, status, budget) VALUES (?, ?, ?, ?)",
        ("u1-verify-run", "2026-10-25T00:00:00Z", "done", 0),
    )
    built = proposal_for(store, node, **kwargs)
    proposal_id = record_proposal(
        store,
        run_id="u1-verify-run",
        kind=built["kind"],
        subject=node["id"],
        payload=built["payload"],
        confidence=0.6,
        fingerprint=f"u1-verify-{CASE['n']}",
    )
    proposal = next(item for item in list_proposals(store) if item["id"] == proposal_id)
    outcome = review_proposal(store, proposal)
    rules = {rule["rule"]: rule for rule in outcome["rules"]}
    return outcome["verdict"], rules


def facts(home: Path):
    store = Store(resolve_paths(home))
    ids = [
        row["id"]
        for row in store.conn.execute(
            "SELECT id FROM node WHERE type = 'insight' AND status = 'draft' ORDER BY id"
        )
    ]
    return store, [store.get_node(node_id) for node_id in ids]


def main() -> int:
    snapshot(WORK)
    store, nodes = facts(WORK)
    fact_nodes = [
        node
        for node in nodes
        if isinstance(node["body"], dict) and node["body"].get("source") == "p3b-fact"
    ]
    print(f"draft insights: {len(nodes)}, p3b-fact: {len(fact_nodes)}, home: {WORK}")

    failures = 0
    for node in fact_nodes:
        v, rules = verdict(store, node)
        support = rules["emergence.support"]
        print(
            f"\nA  {node['id']}  verdict={v}  support={support['passed']}"
            f"  detail={support['detail']!r}"
        )
        print(f"   supports={node['body'].get('supported_by')}")
        for name in ("nodes.exist", "episodes.exist", "quote.literal", "emergence.evidence"):
            print(f"   {name}: {'ok' if rules[name]['passed'] else 'FAIL ' + rules[name]['detail']}")
        if v != "accepted":
            failures += 1

    # B: the same node without provenance -> a cross-session claim, needs two.
    if fact_nodes:
        node = fact_nodes[0]
        body = dict(node["body"])
        body.pop("source", None)
        store.conn.execute(
            "UPDATE node SET body = ? WHERE id = ?",
            (json.dumps(body, ensure_ascii=False, sort_keys=True), node["id"]),
        )
        node["body"] = body
        vb, rules_b = verdict(store, node)
        ok_b = vb == "rejected" and not rules_b["emergence.support"]["passed"]
        print(f"\nB  stripped provenance -> verdict={vb}  expected=rejected  {'ok' if ok_b else 'FAIL'}")
        print(f"   detail={rules_b['emergence.support']['detail']!r}")
        failures += 0 if ok_b else 1

        # C: payload self-declaration must not lower the bar (node still stripped).
        vc, rules_c = verdict(store, node, payload_source="p3b-fact")
        ok_c = vc == "rejected"
        print(f"\nC  payload claims p3b-fact -> verdict={vc}  expected=rejected  {'ok' if ok_c else 'FAIL'}")
        failures += 0 if ok_c else 1

    print(f"\n{'ALL OK' if failures == 0 else f'{failures} FAILED'}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
