"""Persona import / field-level merge.

Merging is never automatic: `diff_fields` lists every field that would change,
and `merge` only writes the fields the caller explicitly accepted. Unknown
top-level keys are rejected so a merge cannot smuggle in fields the persona
validator does not understand.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .model import EngramError, validate_persona_body
from .store import Store

PERSONA_FIELDS = ("identity", "voice", "working_style", "values", "boundaries")


def load_persona_source(spec: str) -> dict[str, Any]:
    """Read a persona body from a JSON file, `-`, or a markdown managed block."""
    if spec == "-":
        raise EngramError("import 不接受 stdin，请给文件路径")
    path = Path(spec).expanduser()
    if not path.exists():
        raise EngramError(f"文件不存在: {spec}")
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise EngramError(f"文件不是 UTF-8 文本: {spec}") from exc
    except OSError as exc:
        raise EngramError(f"读取失败 {spec}: {exc}") from exc

    stripped = raw.lstrip()
    if stripped.startswith("{"):
        try:
            value = json.loads(raw)
        except ValueError as exc:
            raise EngramError(f"{spec} 不是合法 JSON: {exc}") from exc
        if not isinstance(value, dict):
            raise EngramError(f"{spec} 顶层必须是对象")
        return value

    from .persona import extract_block

    for host in ("claude-code", "codex", "cursor", "gemini-cli", "dsh", "hermes", "mimo"):
        block = extract_block(raw, host)
        if block is not None:
            return _parse_rendered(block, host)
    raise EngramError(
        f"{spec} 里没有受管块，也不是 JSON：无法确定要导入谁的 persona"
    )


def _parse_rendered(block: str, host: str) -> dict[str, Any]:
    """Parse the rendered persona text back into a body (lossy, listed fields only)."""
    body: dict[str, Any] = {
        "identity": {"name": "", "role": ""},
        "voice": {},
        "working_style": {},
        "values": [],
        "boundaries": [],
    }
    current_list: str | None = None
    for line in block.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("[engram "):
            continue
        if stripped.startswith("[engram roleplay overlay"):
            break
        if stripped.startswith("- ") and current_list:
            body[current_list].append(stripped[2:].strip())
            continue
        if stripped in ("values:", "boundaries:"):
            current_list = stripped[:-1]
            continue
        current_list = None
        if stripped.startswith("identity:"):
            for part in stripped[len("identity:"):].split():
                if "=" in part:
                    key, value = part.split("=", 1)
                    body["identity"][key] = value
        elif stripped.startswith("voice:"):
            for part in stripped[len("voice:"):].split():
                if "=" in part:
                    key, value = part.split("=", 1)
                    body["voice"][key] = value
        elif stripped.startswith("working_style:"):
            for part in stripped[len("working_style:"):].split():
                if "=" in part:
                    key, value = part.split("=", 1)
                    body["working_style"][key] = value if value != "true" and value != "false" else value == "true"
    return body


def diff_fields(current: dict[str, Any], incoming: dict[str, Any]) -> list[dict[str, Any]]:
    unknown = [key for key in incoming if key not in PERSONA_FIELDS]
    if unknown:
        raise EngramError(f"不认识的 persona 字段: {', '.join(unknown)}")
    changes: list[dict[str, Any]] = []
    for field in PERSONA_FIELDS:
        if field not in incoming:
            continue
        before = current.get(field)
        after = incoming.get(field)
        if before != after:
            changes.append({"field": field, "before": before, "after": after})
    return changes


def merge(
    store: Store,
    persona_id: str,
    incoming: dict[str, Any],
    *,
    accept: list[str],
    reason: str = "import --merge",
) -> dict[str, Any]:
    """Apply only the accepted fields to the persona and snapshot a new version."""
    persona = store.require_node(persona_id)
    if persona["type"] != "persona":
        raise EngramError(f"{persona_id} 不是 persona 节点")
    current = dict(persona["body"])
    changes = diff_fields(current, incoming)
    unknown_accept = [field for field in accept if field not in PERSONA_FIELDS]
    if unknown_accept:
        raise EngramError(f"--accept 里有未知字段: {', '.join(unknown_accept)}")
    not_changed = [field for field in accept if field not in {c["field"] for c in changes}]
    if not_changed and not changes:
        return {
            "status": "unchanged",
            "persona": persona_id,
            "changes": [],
            "applied": [],
        }
    merged = dict(current)
    applied: list[str] = []
    for change in changes:
        if change["field"] in accept:
            merged[change["field"]] = change["after"]
            applied.append(change["field"])
    if not applied:
        return {
            "status": "dry_run",
            "persona": persona_id,
            "changes": changes,
            "applied": [],
        }
    normalized = validate_persona_body(merged)
    from .persona import save_persona

    version = save_persona(store, persona_id, normalized, reason=reason)
    return {
        "status": "merged",
        "persona": persona_id,
        "version": version,
        "changes": changes,
        "applied": applied,
        "fieldless": [c["field"] for c in changes if c["field"] not in applied],
    }
