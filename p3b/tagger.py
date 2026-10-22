"""Automatic tagging: a local model screens the week and fills the sleep pool.

Two things make this different from the manual path:

* **It is off unless asked for.** An automatic job that starts running models
  in the background because a file happened to exist is exactly the kind of
  surprise this project avoids; `modes.auto.enabled` must be true.
* **It is bounded by a window.** Only the last `since_days` of sessions and
  the project's git activity are considered, because "the whole history" is
  both slow and a poor use of a screening model.

The output is the same tagging payload the manual path produces, so nothing
downstream can tell which mode filled the pool - and nothing downstream trusts
the tagger more because it ran automatically.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

TAG_SYSTEM = """你在为「记忆巩固」挑选值得处理的会话。你不会总结，只做取舍。
给定若干会话的元信息与摘要片段，以及项目近期的代码改动，输出严格 JSON：
{
  "items": [
    {"experience_id": "experience_xxx",
     "tag": "worth_sleep|trivial|duplicate|sensitive",
     "reason": "为什么这样判断，≤40字"}
  ]
}
判断标准：
- worth_sleep：包含可复用的约定、环境特性、用户偏好、技术决定、接口细节，或暴露了值得记住的失败原因。
- trivial：一次性的问答、无信息量的执行、纯闲聊。
- duplicate：与已有记忆重复，不值得再沉淀一次。
- sensitive：包含密钥、凭证、个人隐私等不宜长期保存的内容。
规则：
- 每个候选会话都要给出一个判断，不要漏。
- experience_id 必须来自给定列表，不得编造。
- 代码改动只作为「最近在做什么」的参考，不能据此给某个会话打标。"""

TAG_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "experience_id": {"type": "string"},
                    "tag": {
                        "type": "string",
                        "enum": ["worth_sleep", "trivial", "duplicate", "sensitive"],
                    },
                    "reason": {"type": "string"},
                },
                "required": ["experience_id", "tag", "reason"],
            },
        }
    },
    "required": ["items"],
}


def build_messages(
    candidates: list[dict[str, Any]],
    *,
    git_lines: list[str] | None = None,
    node_titles: list[str] | None = None,
    since_days: int = 7,
) -> list[dict[str, str]]:
    """Build the screening prompt. Everything the model may cite is here."""
    lines = [f"时间范围：最近 {since_days} 天", "", "候选会话："]
    for index, item in enumerate(candidates, start=1):
        lines.append(
            f"{index}. {item['experience_id']}"
            f" | 更新于 {item.get('updated_at', '?')[:10]}"
            f" | 意图：{str(item.get('intent', ''))[:80]}"
            f" | 结果：{item.get('outcome', '?')}"
            f" | 工具调用 {item.get('actions', 0)} 次"
        )
    if git_lines:
        lines += ["", "项目近期改动（仅供参考，不要据此给会话打标）："]
        lines += [f"- {line}" for line in git_lines[:30]]
    if node_titles:
        lines += ["", "已有记忆（用于判断 duplicate）："]
        lines += [f"- {title}" for title in node_titles[:40]]
    return [
        {"role": "system", "content": TAG_SYSTEM},
        {"role": "user", "content": "\n".join(lines)},
    ]


def parse_reply(text: str, *, allowed_ids: set[str]) -> list[dict[str, Any]]:
    """Keep only judgments about candidates that were actually offered.

    A screening model that invents an id, or tags something it never saw, must
    not be able to inject a row into the pool. Unknown ids are dropped; the
    caller reports how many survived.
    """
    from worker import extract_json  # local import: p3b is a side package

    payload = extract_json(text) or {}
    items = payload.get("items")
    if not isinstance(items, list):
        return []
    kept: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        experience = str(item.get("experience_id", "")).strip()
        tag = str(item.get("tag", "")).strip()
        if experience not in allowed_ids or experience in seen:
            continue
        if tag not in ("worth_sleep", "trivial", "duplicate", "sensitive"):
            continue
        seen.add(experience)
        kept.append({
            "experience_id": experience,
            "tag": tag,
            "reason": str(item.get("reason", "")).strip()[:80],
        })
    return kept


def tagging_payload(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"version": 1, "source": "auto", "items": items}


def window_candidates(
    experiences: list[dict[str, Any]], *, since_days: int, now_iso: str
) -> list[dict[str, Any]]:
    """Filter experiences to the tagging window (and to ones not yet in a pool).

    Kept separate from the model call so the window logic is testable without
    a GPU: an off-by-one here would silently skip a whole week.
    """
    from datetime import datetime, timedelta, timezone

    try:
        now = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
    except ValueError:
        now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=max(0, int(since_days)))
    kept = []
    for item in experiences:
        if item.get("pooled"):
            continue
        stamp = str(item.get("updated_at", ""))
        try:
            when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if when >= cutoff:
            kept.append(item)
    return kept


def describe(candidates: list[dict[str, Any]], outcomes: list[dict[str, Any]]) -> str:
    counts: dict[str, int] = {}
    for item in outcomes:
        counts[item["tag"]] = counts.get(item["tag"], 0) + 1
    parts = [f"候选 {len(candidates)} 条", f"打标 {len(outcomes)} 条"]
    for tag in ("worth_sleep", "trivial", "duplicate", "sensitive"):
        if counts.get(tag):
            parts.append(f"{tag}={counts[tag]}")
    return " · ".join(parts)


def dump(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)


def default_config_path() -> Path:
    return Path(__file__).resolve().parent / "config.json"
