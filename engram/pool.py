"""The sleep pool: which experiences are worth spending model time on.

Tagging is a *decision*, not a fact, so it lives in its own table instead of on
the node. An experience keeps its tag history of one row, and the state machine
tracks whether a night's run has already consumed it.

Two producers:
  * `manual` -- the user (through an agent in a session, possibly with an
    online model) decides which sessions are worth consolidating.
  * `auto`   -- a local small model screens the last week of sessions plus the
    project's git activity.

Both write the SAME format, so nothing downstream cares who tagged it.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from .db import ensure_schema
from .model import EngramError, new_id, now_iso
from .store import Store

POOL_STATES = ("pending", "claimed", "done", "skipped", "failed")
POOL_TAGS = ("worth_sleep", "trivial", "duplicate", "sensitive")
POOL_SOURCES = ("manual", "auto")

TAG_PROTOCOL_VERSION = 1


def _age_days(stamp: str) -> float | None:
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return round((datetime.now(timezone.utc) - when).total_seconds() / 86400.0, 3)


def parse_tag_payload(payload: Any) -> tuple[str, list[dict[str, Any]]]:
    """Validate a whole tagging batch before writing any of it.

    Validation is deliberately all-or-nothing: a batch that names one unknown
    experience is rejected entirely, because writing half a batch leaves the
    pool in a state nobody asked for and is impossible to reason about later.
    """
    if not isinstance(payload, dict):
        raise EngramError("打标输入必须是 JSON 对象，形如 {\"items\": [...]}")
    version = payload.get("version", TAG_PROTOCOL_VERSION)
    if version != TAG_PROTOCOL_VERSION:
        raise EngramError(f"打标协议版本 {version} 不受支持，当前只支持 {TAG_PROTOCOL_VERSION}")
    source = str(payload.get("source", "manual"))
    if source not in POOL_SOURCES:
        raise EngramError(f"未知打标来源 {source}，只能是 {' / '.join(POOL_SOURCES)}")
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        raise EngramError("打标输入缺少 items，或 items 为空")
    parsed: list[dict[str, Any]] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise EngramError(f"items 第 {index} 项不是 JSON 对象")
        experience = str(item.get("experience_id", "")).strip()
        if not experience:
            raise EngramError(f"items 第 {index} 项缺少 experience_id")
        tag = str(item.get("tag", "")).strip()
        if tag not in POOL_TAGS:
            raise EngramError(
                f"items 第 {index} 项的 tag={tag!r} 不合法，只能是 {' / '.join(POOL_TAGS)}"
            )
        parsed.append(
            {
                "experience_id": experience,
                "tag": tag,
                "reason": str(item.get("reason", "")).strip(),
            }
        )
    return source, parsed


def add_batch(store: Store, payload: Any) -> dict[str, Any]:
    """Apply a validated tagging batch. Idempotent per experience."""
    ensure_schema(store.conn)
    source, items = parse_tag_payload(payload)

    # Check every reference first: the pool must never hold a dangling id.
    missing = [
        item["experience_id"]
        for item in items
        if store.get_node(item["experience_id"]) is None
    ]
    if missing:
        raise EngramError(
            f"打标引用了不存在的节点，整批已拒绝（不会写半批）：{', '.join(missing[:5])}"
        )
    wrong_type = [
        item["experience_id"]
        for item in items
        if (store.get_node(item["experience_id"]) or {}).get("type") != "experience"
    ]
    if wrong_type:
        raise EngramError(
            f"睡眠池只接纳 experience 节点：{', '.join(wrong_type[:5])}"
        )

    added = 0
    updated = 0
    with store.tx():
        for item in items:
            experience = item["experience_id"]
            node = store.get_node(experience) or {}
            age = _age_days(str(node.get("updated_at", "")))
            row = store.conn.execute(
                "SELECT id, tag, source FROM sleep_pool WHERE experience_id = ?", (experience,)
            ).fetchone()
            stamp = now_iso()
            if row is None:
                store.conn.execute(
                    "INSERT INTO sleep_pool"
                    " (id, experience_id, state, tag, reason, source, age_days,"
                    "  created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        new_id("pool"),
                        experience,
                        "pending",
                        item["tag"],
                        item["reason"],
                        source,
                        age,
                        stamp,
                        stamp,
                    ),
                )
                added += 1
            else:
                # Re-tagging updates the decision but never rewinds a row that
                # a running night already consumed back to `pending`.
                same = (row["tag"], row["source"]) == (item["tag"], source)
                if same:
                    continue
                store.conn.execute(
                    "UPDATE sleep_pool SET tag = ?, reason = ?, source = ?, updated_at = ?"
                    " WHERE id = ?",
                    (item["tag"], item["reason"], source, stamp, row["id"]),
                )
                updated += 1
    return {
        "source": source,
        "added": added,
        "updated": updated,
        "unchanged": len(items) - added - updated,
    }


def list_entries(
    store: Store, *, state: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    ensure_schema(store.conn)
    if state is not None and state not in POOL_STATES:
        raise EngramError(f"未知池状态 {state}，只能是 {' / '.join(POOL_STATES)}")
    if state:
        rows = store.conn.execute(
            "SELECT * FROM sleep_pool WHERE state = ? ORDER BY updated_at DESC, id LIMIT ?",
            (state, limit),
        ).fetchall()
    else:
        rows = store.conn.execute(
            "SELECT * FROM sleep_pool ORDER BY updated_at DESC, id LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in rows]


def pending_experience_ids(store: Store, *, limit: int = 100) -> list[str]:
    """Experiences the next summarize stage should read, oldest first.

    Only `worth_sleep` rows are consumed: a tag of `trivial` / `duplicate` /
    `sensitive` is a decision NOT to spend model time on it.
    """
    ensure_schema(store.conn)
    rows = store.conn.execute(
        "SELECT experience_id FROM sleep_pool"
        " WHERE state = 'pending' AND tag = 'worth_sleep'"
        " ORDER BY created_at, id LIMIT ?",
        (limit,),
    ).fetchall()
    return [str(row["experience_id"]) for row in rows]


def set_state(store: Store, entry_id: str, state: str, *, reason: str = "") -> dict[str, Any]:
    if state not in POOL_STATES:
        raise EngramError(f"未知池状态 {state}，只能是 {' / '.join(POOL_STATES)}")
    ensure_schema(store.conn)
    row = store.conn.execute("SELECT * FROM sleep_pool WHERE id = ?", (entry_id,)).fetchone()
    if row is None:
        raise EngramError(f"睡眠池条目不存在: {entry_id}")
    with store.tx():
        if reason:
            store.conn.execute(
                "UPDATE sleep_pool SET state = ?, reason = ?, updated_at = ? WHERE id = ?",
                (state, reason, now_iso(), entry_id),
            )
        else:
            store.conn.execute(
                "UPDATE sleep_pool SET state = ?, updated_at = ? WHERE id = ?",
                (state, now_iso(), entry_id),
            )
    return dict(store.conn.execute("SELECT * FROM sleep_pool WHERE id = ?", (entry_id,)).fetchone())


def drop(store: Store, entry_id: str, *, reason: str = "") -> dict[str, Any]:
    """Remove an entry from the pool without touching the experience itself."""
    return set_state(store, entry_id, "skipped", reason=reason or "人工剔除")


def dump_entries(store: Store, *, state: str | None = None) -> str:
    rows = list_entries(store, state=state)
    return json.dumps(rows, ensure_ascii=False, indent=2, sort_keys=True)
