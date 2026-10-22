"""Forget: make a memory stop being used, everywhere it was used.

Two levels, deliberately separated because one of them is irreversible:

* **soft (default)** - the node becomes `expired`, which removes it from
  recall (expired is in the dead-status set) and from the next published
  block. Nothing is deleted; the node is still inspectable with `explain`.
* **purge** - the node, its own evidence, its edges and its FTS index rows are
  deleted. Every edge is deleted by `ON DELETE CASCADE`, including edges owned
  by *other* nodes, so the impact is measured first and must be confirmed
  explicitly. Episode files are retained: they are immutable evidence.

The persona is never touched: forgetting a memory cannot change identity.
"""

from __future__ import annotations

from typing import Any

from .model import EngramError
from .store import Store

PROTECTED_TYPES = ("persona",)


def impact(store: Store, node_id: str) -> dict[str, Any]:
    """Describe exactly what a purge would remove, before removing it."""
    node = store.require_node(node_id)
    edges_in = store.list_edges(node_id, direction="in")
    edges_out = store.list_edges(node_id, direction="out")
    evidence = store.list_evidence(node_id)
    neighbours = {edge["src"] for edge in edges_in} | {edge["dst"] for edge in edges_out}
    # An edge owned by another node would be removed by the cascade even
    # though the other node is not being forgotten; name them.
    foreign = sorted(
        {
            edge["src"] if edge["src"] != node_id else edge["dst"]
            for edge in edges_in + edges_out
            if node_id in (edge["src"], edge["dst"])
        }
        - {node_id}
    )
    return {
        "node": node_id,
        "type": node["type"],
        "status": node["status"],
        "edges_in": len(edges_in),
        "edges_out": len(edges_out),
        "evidence": len(evidence),
        "episodes_untouched": len({item["episode_id"] for item in evidence}),
        "neighbours_affected": foreign,
        "protected": node["type"] in PROTECTED_TYPES,
    }


def forget(
    store: Store,
    node_id: str,
    *,
    purge: bool = False,
    confirm: bool = False,
    reason: str = "user forget",
) -> dict[str, Any]:
    facts = impact(store, node_id)
    if facts["protected"]:
        raise EngramError(
            f"{node_id} 是 {facts['type']}，不能 forget：身份不是可遗忘的记忆"
        )
    if not purge:
        with store.tx():
            store.conn.execute(
                "UPDATE node SET status = 'expired', updated_at = ? WHERE id = ?",
                (_now(), node_id),
            )
            store.conn.execute(
                "INSERT INTO access_log (ts, kind, subject, detail) VALUES (?,?,?,?)",
                (_now(), "forget", node_id, _json({"purge": False, "reason": reason})),
            )
        return {
            "status": "forgotten",
            "node": node_id,
            "mode": "soft",
            "note": "已从 recall 与下次发布中消失；库内记录保留，可 explain 查看",
            "next": "如需彻底删除：engram forget <id> --purge --yes",
        }
    if not confirm:
        raise EngramError(
            "purge 会永久删除节点、它的证据，以及所有指向它的边"
            f"（涉及 {len(facts['neighbours_affected'])} 个其它节点）；"
            "确认影响后加 --yes"
        )
    with store.tx():
        store.unindex(node_id)
        store.conn.execute("DELETE FROM node WHERE id = ?", (node_id,))
        store.conn.execute(
            "INSERT INTO access_log (ts, kind, subject, detail) VALUES (?,?,?,?)",
            (_now(), "forget", node_id, _json({"purge": True, "reason": reason, "impact": facts})),
        )
    return {
        "status": "purged",
        "node": node_id,
        "mode": "purge",
        "impact": facts,
        "note": "已永久删除节点、证据与检索索引；episode 文件本身保留（不可变证据，不做静默删除）",
    }


def _now() -> str:
    from .model import now_iso

    return now_iso()


def _json(value: Any) -> str:
    import json

    return json.dumps(value, ensure_ascii=False, sort_keys=True)
