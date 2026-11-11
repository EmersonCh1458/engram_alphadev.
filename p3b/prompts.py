"""Prompt contracts and JSON schemas for the three reflection stages.

Schemas are passed to llama.cpp as `response_format.json_schema`, so the
server constrains decoding instead of hoping the model emits valid JSON.
"""

from __future__ import annotations

from typing import Any

SUMMARIZE_SYSTEM = """你是记忆压缩器。只做事实归纳，不评价、不推测。
输入是一段 agent 会话事件（JSONL）。输出严格 JSON：
{
  "intent": "用户想要什么，≤80字",
  "actions": ["按顺序的关键动作，≤8条"],
  "outcome": "success|partial|fail|unknown",
  "signals": {"corrections": 0, "tool_errors": 0},
  "facts": [{"text": "这条会话里值得长期记住的事实或约定，≤60字",
             "kind": "convention|environment|preference|decision|api"}],
  "episode_quotes": ["逐字摘自输入的片段，不得改写"]
}
规则：
- facts 只收**单条会话就能成立**的事实：项目约定、环境特性、用户偏好、技术决定、接口细节。
- facts 不要写跨会话才成立的规律（那属于后续归纳），也不要写这次操作的经过。
- 没有值得记的就返回空数组。
- episode_quotes 必须能在输入中精确找到；找不到就返回空数组。
- 不要发明输入里没有的事实。"""

SUMMARIZE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "intent": {"type": "string"},
        "actions": {"type": "array", "items": {"type": "string"}},
        "outcome": {"type": "string", "enum": ["success", "partial", "fail", "unknown"]},
        "signals": {
            "type": "object",
            "properties": {
                "corrections": {"type": "integer"},
                "tool_errors": {"type": "integer"},
            },
            "required": ["corrections", "tool_errors"],
        },
        "facts": {
            "type": "array",
            "maxItems": 5,
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "kind": {
                        "type": "string",
                        "enum": ["convention", "environment", "preference", "decision", "api"],
                    },
                },
                "required": ["text", "kind"],
            },
        },
        "episode_quotes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["intent", "actions", "outcome", "signals", "facts", "episode_quotes"],
}

REFLECT_SYSTEM = """你在做跨会话反思。给定若干会话摘要（S1, S2, ...）与已有记忆节点列表。
两件事，分开输出：

1. emergences（涌现）：**跨会话**的新模式，之前没被记住过的。
2. generalizations（归纳收敛）：已有节点之间的收敛——多条 lesson/claim 其实说的是同一件事，
   或某条 claim 的取值在多个会话里一致，可以合并/加强。

严格 JSON：
{
  "emergences": [{
    "pattern": "一句话模式，≤60字",
    "reasoning": "为什么这些摘要支持它，必须点名摘要编号",
    "related_nodes": ["lesson_xxx"],
    "supported_by": ["S1", "S3"],
    "confidence": 0.0,
    "counter_hint": "可能不成立的情形"
  }],
  "generalizations": [{
    "statement": "归纳后的一句话，≤60字",
    "merges": ["lesson_xxx", "lesson_yyy"],
    "supported_by": ["S1", "S2"],
    "confidence": 0.0
  }]
}
规则：
- related_nodes 与 merges 只能从给定列表中选择；不能挂靠时给空数组，并在 reasoning 里说明。
- 不得发明不存在的 Node ID。
- 每条 emergence 至少被 2 条摘要支持；generalizations 也要点名来源。
- 没有可靠模式时返回 {"emergences": [], "generalizations": []}。"""

REFLECT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "emergences": {
            "type": "array",
            "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string"},
                    "reasoning": {"type": "string"},
                    "related_nodes": {"type": "array", "items": {"type": "string"}},
                    "supported_by": {"type": "array", "items": {"type": "string"}},
                    "confidence": {"type": "number"},
                    "counter_hint": {"type": "string"},
                },
                "required": [
                    "pattern",
                    "reasoning",
                    "related_nodes",
                    "supported_by",
                    "confidence",
                    "counter_hint",
                ],
            },
        },
        "generalizations": {
            "type": "array",
            "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {
                    "statement": {"type": "string"},
                    "merges": {"type": "array", "items": {"type": "string"}},
                    "supported_by": {"type": "array", "items": {"type": "string"}},
                    "confidence": {"type": "number"},
                },
                "required": ["statement", "merges", "supported_by", "confidence"],
            },
        },
    },
    "required": ["emergences", "generalizations"],
}

GROUND_SYSTEM = """你要为一条洞见找到原文证据。输入是洞见与候选 episode 全文。
只允许输出 episode 中**逐字存在**的片段：不得改写、不得拼接、不得跨越不同 episode。
严格 JSON：
{ "quotes": [ { "episode_id": "ep_xxx", "quote": "逐字片段，≤120字" } ] }
找不到就输出 {"quotes": []}。"""

GROUND_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "quotes": {
            "type": "array",
            "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {
                    "episode_id": {"type": "string"},
                    "quote": {"type": "string"},
                },
                "required": ["episode_id", "quote"],
            },
        }
    },
    "required": ["quotes"],
}


BREVITY_NOTE = (
    "\n\n（重试要求：上一次输出超长被截断。请只保留要点——intent 与 outcome 各一句，"
    "actions 最多 3 条，facts 最多 2 条，quotes 最多 2 条；宁缺勿滥。）"
)


def summarize_messages(
    events_jsonl: str,
    *,
    image_count: int = 0,
    max_chars: int = 8000,
    brevity: bool = False,
) -> list[dict[str, str]]:
    note = (
        f"\n\n（本条会话附有 {image_count} 张图片，已随本消息给出。）"
        "请先如实描述图片里能看到什么，再归纳会话；"
        "看不到的细节写「图中未显示」，不要推测。"
        if image_count
        else ""
    )
    if brevity:
        note += BREVITY_NOTE
    return [
        {"role": "system", "content": SUMMARIZE_SYSTEM},
        {"role": "user", "content": events_jsonl[:max_chars] + note},
    ]


def reflect_messages(summaries: list[dict[str, Any]], node_list: list[str]) -> list[dict[str, str]]:
    lines = []
    for index, summary in enumerate(summaries, start=1):
        lines.append(
            f"S{index}: intent={summary.get('intent', '')} | "
            f"outcome={summary.get('outcome', '')} | "
            f"actions={'; '.join(summary.get('actions', []))[:300]}"
        )
    nodes = "\n".join(f"- {node}" for node in node_list) or "（无可用节点）"
    user = (
        "会话摘要：\n"
        + "\n".join(lines)
        + "\n\n已有记忆节点（related_nodes 只能从这里选）：\n"
        + nodes
    )
    return [
        {"role": "system", "content": REFLECT_SYSTEM},
        {"role": "user", "content": user},
    ]


def ground_messages(pattern: str, reasoning: str, episodes: dict[str, str]) -> list[dict[str, str]]:
    body = [f"洞见：{pattern}", f"理由：{reasoning}", "", "候选 episode："]
    for episode_id, text in episodes.items():
        body.append(f"=== {episode_id} ===")
        body.append(text[:3000])
    return [
        {"role": "system", "content": GROUND_SYSTEM},
        {"role": "user", "content": "\n".join(body)},
    ]
