"""The sleep flow: a data-only description of the stages and their order.

The flow is a DAG of nodes. Nothing here executes anything -- this module only
loads, validates and orders it, so a flowchart edited by hand (or by the canvas)
can be checked before a single model is loaded.

Why a file instead of hard-coded order: the stages genuinely differ between
manual and automatic runs (auto screens the week with a local model first, and
gets a longer summarize budget), and a user should be able to see and change
that without reading Python.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .model import EngramError

FLOW_VERSION = 1

# Kinds a node may declare.
#
# Two families share one flow: the rule-only stages that run in Python
# (`decay` / `dedupe` / `contradiction` / `perception`) and the model stages
# that drive the local worker (`tag` / `summarize` / `reflect` / `structure`),
# with `cooldown` being the health gate between them. A flow that could only
# name half of them would not describe the sleep process it exists to describe.
RULE_KINDS = ("decay", "dedupe", "contradiction", "perception")
MODEL_NODE_KINDS = ("tag", "summarize", "reflect", "structure")
OTHER_KINDS = ("cooldown",)
NODE_KINDS = RULE_KINDS + MODEL_NODE_KINDS + OTHER_KINDS

REQUIRED_MODELS = ("summarizer", "reflector")

DEFAULT_FLOW: dict[str, Any] = {
    "version": FLOW_VERSION,
    "modes": {
        "manual": {"summarize_limit_minutes": 120},
        "auto": {
            "enabled": False,
            "since_days": 7,
            "summarize_limit_minutes": 180,
        },
    },
    "nodes": [
        {"id": "tag", "kind": "tag", "model": "auto"},
        {"id": "summarize", "kind": "summarize", "model": "summarizer", "after": ["tag"]},
        {
            "id": "cooldown",
            "kind": "cooldown",
            "after": ["summarize"],
            "idle_minutes": 60,
            "temp_below_c": 55,
        },
        {"id": "reflect", "kind": "reflect", "model": "reflector", "after": ["cooldown"]},
        {"id": "structure", "kind": "structure", "model": "summarizer", "after": ["reflect"]},
    ],
}


def default_path() -> Path:
    return Path(__file__).resolve().parents[1] / "p3b" / "flow.json"


def load(path: Path | None = None) -> dict[str, Any]:
    """Read a flow file, falling back to the built-in default when absent."""
    target = path or default_path()
    if not target.exists():
        return json.loads(json.dumps(DEFAULT_FLOW))
    try:
        payload = json.loads(target.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise EngramError(f"流程文件不是合法 JSON: {target}（{exc}）") from exc
    if not isinstance(payload, dict):
        raise EngramError(f"流程文件顶层必须是 JSON 对象: {target}")
    return payload


def validate(flow: dict[str, Any], *, models: list[str] | None = None) -> list[str]:
    """Return a list of problems. An empty list means the flow is runnable."""
    problems: list[str] = []
    version = flow.get("version")
    if version != FLOW_VERSION:
        problems.append(f"version 必须是 {FLOW_VERSION}，当前 {version!r}")
    nodes = flow.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        return problems + ["nodes 必须是非空数组"]

    known_models = set(models) if models is not None else None
    ids: list[str] = []
    for index, node in enumerate(nodes, start=1):
        if not isinstance(node, dict):
            problems.append(f"nodes 第 {index} 项不是 JSON 对象")
            continue
        node_id = str(node.get("id", "")).strip()
        if not node_id:
            problems.append(f"nodes 第 {index} 项缺少 id")
            continue
        if node_id in ids:
            problems.append(f"节点 id 重复: {node_id}")
        ids.append(node_id)
        kind = node.get("kind")
        if kind not in NODE_KINDS:
            problems.append(f"节点 {node_id} 的 kind={kind!r} 不合法，只能是 {' / '.join(NODE_KINDS)}")
        if kind in MODEL_NODE_KINDS and not str(node.get("model", "")).strip():
            problems.append(f"节点 {node_id}（{kind}）必须声明 model")
        model = str(node.get("model", "")).strip()
        if model and known_models is not None and model not in known_models and model != "auto":
            problems.append(f"节点 {node_id} 使用了未配置的模型 {model}")
        after = node.get("after", [])
        if after and not isinstance(after, list):
            problems.append(f"节点 {node_id} 的 after 必须是数组")

    # Dangling edges are only detectable once every id is known.
    for node in nodes:
        if not isinstance(node, dict):
            continue
        node_id = str(node.get("id", ""))
        for parent in node.get("after", []) or []:
            if parent not in ids:
                problems.append(f"节点 {node_id} 依赖了不存在的节点 {parent}")
            elif parent == node_id:
                problems.append(f"节点 {node_id} 依赖了自己")

    if problems:
        return problems

    cycle = _find_cycle(nodes, ids)
    if cycle:
        problems.append("流程存在环：" + " → ".join(cycle))
    return problems


def _find_cycle(nodes: list[dict[str, Any]], ids: list[str]) -> list[str] | None:
    parents = {
        str(node["id"]): [str(p) for p in (node.get("after") or [])]
        for node in nodes
        if isinstance(node, dict) and "id" in node
    }
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node_id: str) -> list[str] | None:
        if state.get(node_id) == 1:
            start = stack.index(node_id)
            return stack[start:] + [node_id]
        if state.get(node_id) == 2:
            return None
        state[node_id] = 1
        stack.append(node_id)
        for parent in parents.get(node_id, []):
            found = visit(parent)
            if found:
                return found
        stack.pop()
        state[node_id] = 2
        return None

    for node_id in ids:
        found = visit(node_id)
        if found:
            return found
    return None


def order(flow: dict[str, Any]) -> list[dict[str, Any]]:
    """Nodes in dependency order; ties keep the order they appear in the file."""
    nodes = [node for node in flow.get("nodes", []) if isinstance(node, dict) and "id" in node]
    by_id = {str(node["id"]): node for node in nodes}
    placed: list[dict[str, Any]] = []
    done: set[str] = set()
    while len(placed) < len(nodes):
        progressed = False
        for node in nodes:
            node_id = str(node["id"])
            if node_id in done:
                continue
            parents = [str(p) for p in (node.get("after") or [])]
            if all(parent in done for parent in parents):
                placed.append(node)
                done.add(node_id)
                progressed = True
        if not progressed:
            raise EngramError("流程无法排序：存在环或悬空依赖")
    return placed


def mode_settings(flow: dict[str, Any], mode: str) -> dict[str, Any]:
    modes = flow.get("modes") or {}
    block = modes.get(mode)
    if not isinstance(block, dict):
        raise EngramError(f"流程缺少模式配置: {mode}")
    return block


def auto_enabled(flow: dict[str, Any]) -> bool:
    """Automatic runs are OFF unless the file says otherwise."""
    try:
        return bool(mode_settings(flow, "auto").get("enabled", False))
    except EngramError:
        return False


def describe(flow: dict[str, Any]) -> str:
    """Human-readable topology, used by `engram flow show`."""
    lines = [f"flow version {flow.get('version')}"]
    for mode in ("manual", "auto"):
        try:
            block = mode_settings(flow, mode)
        except EngramError:
            continue
        bits = [f"{key}={value}" for key, value in sorted(block.items())]
        lines.append(f"  mode {mode}: " + (", ".join(bits) if bits else "-"))
    lines.append("  nodes (dependency order):")
    for node in order(flow):
        parents = ", ".join(str(p) for p in (node.get("after") or [])) or "-"
        model = node.get("model") or "-"
        lines.append(
            f"    {node['id']:<12} kind={node['kind']:<10} model={model:<12} after=[{parents}]"
        )
    return "\n".join(lines)
