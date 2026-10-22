"""Typed node model, ids, hashing and validation.

Node types are deliberately few. Anything that cannot be classified stays a
`claim` or `experience` rather than growing a new type.

Validation stays table-driven: one required-field map plus a handful of enum
checks. There is deliberately no state machine here -- lesson promotion and
demotion belong to the sleep jobs (P3), not to the schema layer.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

NODE_TYPES = (
    "persona",
    "persona_overlay",
    "experience",
    "lesson",
    "skill",
    "insight",
    "sleep_perception",
    "claim",
    "entity",
)

# Union of every status the model knows about. Per-type subsets live in
# STATUS_BY_TYPE so a lesson cannot silently become `active` or a claim
# cannot become `validated`.
STATUSES = (
    "draft",
    "proposed",
    "experimental",
    "candidate",
    "active",
    "validated",
    "current",
    "superseded",
    "disputed",
    "deprecated",
    "expired",
    "rejected",
)

# Lifecycle after staging. `draft` is the universal staging status: a node
# can always be created as draft, but it can only enter the type-specific
# lifecycle (and the evidence gate) through `set_status`.
LIFECYCLE_BY_TYPE: dict[str, tuple[str, ...]] = {
    "persona": ("active", "superseded", "deprecated"),
    "persona_overlay": ("active", "deprecated"),
    "experience": ("active",),
    "lesson": ("proposed", "experimental", "validated", "deprecated"),
    "skill": ("validated", "deprecated"),
    "insight": ("candidate", "active", "deprecated"),
    "sleep_perception": ("active", "rejected"),
    "claim": ("current", "superseded", "disputed"),
    "entity": ("active", "deprecated"),
}

STATUS_BY_TYPE: dict[str, tuple[str, ...]] = {
    node_type: ("draft", "expired") + lifecycle
    for node_type, lifecycle in LIFECYCLE_BY_TYPE.items()
}

SCOPES = ("global", "project", "host", "session")

HOSTS = (
    "claude-code",
    "codex",
    "cursor",
    "gemini-cli",
    "mimo",
    "hermes",
    "dsh",
)

PERSONA_MODES = ("work", "roleplay")

# Fields a roleplay overlay is allowed to touch. Everything else is either
# owned by the work persona or forbidden outright.
OVERLAY_ALLOWED = ("name", "display_name", "voice_delta", "framing")
OVERLAY_FORBIDDEN = ("values", "boundaries", "working_style", "identity", "role")

EDGE_RELATIONS = (
    "experienced_by",
    "in_project",
    "produces_lesson",
    "derived_from",
    "validated_by",
    "applied_in",
    "generalizes",
    "specializes",
    "contradicts",
    "supersedes",
    "applies_to",
    "perceived",
    "about",
    "proposes",
    "evidences",
)

# A node may only leave the staging status when it can quote at least one
# episode. `draft` is the only status reachable without evidence.
EVIDENCE_EXEMPT_TYPES = ("persona", "persona_overlay")

# Statuses that mean "no longer used": excluded from recall and from the next
# published block. Kept in one place so store/recall/CLI cannot drift.
DEAD_STATUSES = ("deprecated", "superseded", "expired", "rejected")

PERSONA_DEFAULTS: dict[str, Any] = {
    "identity": {"name": "", "role": ""},
    "voice": {"tone": "direct", "language": "zh", "verbosity": "concise"},
    "working_style": {
        "autonomy": "confirm",
        "verification": "verify",
        "plan_first": False,
    },
    "values": [],
    "boundaries": [],
}


class EngramError(Exception):
    """User-facing error. The CLI turns it into exit code 1."""


def now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()[:16]


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise EngramError(message)


def validate_node_type(node_type: str) -> None:
    _require(node_type in NODE_TYPES, f"未知节点类型: {node_type}")


def validate_status(status: str, node_type: str | None = None) -> None:
    _require(status in STATUSES, f"未知状态: {status}")
    if node_type is None:
        return
    validate_node_type(node_type)
    allowed = STATUS_BY_TYPE[node_type]
    _require(
        status in allowed,
        f"{node_type} 不允许状态 {status}，可选：{'|'.join(allowed)}",
    )


def validate_scope(scope: str) -> None:
    _require(scope in SCOPES, f"未知 scope: {scope}")


def validate_mode(mode: str) -> None:
    _require(mode in PERSONA_MODES, f"未知 persona 模式: {mode}（work|roleplay）")


def validate_host(host: str | None, *, required: bool = False) -> None:
    if host is None or host == "":
        _require(not required, "该操作需要宿主：用 --host 指定 " + "|".join(HOSTS))
        return
    _require(host in HOSTS, f"未知宿主: {host}（可选：{'|'.join(HOSTS)}）")


def validate_relation(rel: str) -> None:
    _require(rel in EDGE_RELATIONS, f"未知边关系: {rel}")


def requires_evidence(status: str, node_type: str | None = None) -> bool:
    """Only assertive statuses need a quote. `draft` is staging; `expired`
    and `rejected` are terminal audit states that assert nothing, so decay
    can retire an evidence-less draft without fabricating evidence."""
    if node_type is not None and node_type in EVIDENCE_EXEMPT_TYPES:
        return False
    return status not in ("draft", "expired", "rejected")


def validate_persona_body(body: dict[str, Any]) -> dict[str, Any]:
    """Return a normalized persona body or raise EngramError."""
    _require(isinstance(body, dict), "persona body 必须是对象")
    out: dict[str, Any] = {}
    for key, default in PERSONA_DEFAULTS.items():
        value = body.get(key, default)
        if isinstance(default, dict):
            _require(isinstance(value, dict), f"persona.{key} 必须是对象")
            merged = dict(default)
            merged.update(value)
            out[key] = merged
        elif isinstance(default, list):
            _require(isinstance(value, list), f"persona.{key} 必须是数组")
            out[key] = [str(v) for v in value]
        else:
            out[key] = value
    _require(
        isinstance(out["identity"].get("name"), str)
        and out["identity"]["name"].strip() != "",
        "persona.identity.name 不能为空",
    )
    return out


def validate_overlay(body: dict[str, Any]) -> dict[str, Any]:
    """A roleplay overlay is a costume, not a fork."""
    _require(isinstance(body, dict), "overlay body 必须是对象")
    for key in body:
        if key in OVERLAY_FORBIDDEN:
            raise EngramError(
                f"扮演层不允许修改 {key}：价值观/边界/工作方式只能由工作人格决定"
            )
        if key not in OVERLAY_ALLOWED:
            raise EngramError(f"扮演层不支持字段 {key}")
    name = str(body.get("name", "")).strip()
    _require(name != "", "扮演层必须有 name")
    _require(len(name) <= 80, "扮演层 name 超过 80 字符")
    raw_display = body.get("display_name")
    display_name = "" if raw_display is None else str(raw_display).strip()
    if not display_name:
        display_name = name
    _require(len(display_name) <= 80, "扮演层 display_name 超过 80 字符")
    voice_delta = body.get("voice_delta", {})
    _require(isinstance(voice_delta, dict), "voice_delta 必须是对象")
    out = {
        "name": name,
        "display_name": display_name,
        "voice_delta": {str(k): str(v) for k, v in voice_delta.items()},
        "framing": str(body.get("framing", "")),
    }
    _require(len(out["framing"]) <= 2000, "framing 超过 2000 字符")
    return out


# Required keys per node type. Values may be a plain key name or a
# (key, predicate, description) triple for a lightweight enum check.
_FieldRule = tuple[str, Callable[[Any], bool], str]

NODE_FIELD_RULES: dict[str, tuple[_FieldRule, ...]] = {
    "experience": (
        ("intent", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
        (
            "outcome",
            lambda v: v in ("success", "partial", "fail", "unknown"),
            "success|partial|fail|unknown",
        ),
    ),
    "lesson": (
        ("when", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
        ("do", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
        ("because", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
    ),
    "skill": (
        ("recipe", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
    ),
    "insight": (
        ("pattern", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
    ),
    "sleep_perception": (
        ("kind", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
        ("about", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
        ("observation", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
    ),
    "claim": (
        ("subject", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
        ("predicate", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
        ("object", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
    ),
    "entity": (
        ("name", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
        ("type", lambda v: isinstance(v, str) and v.strip() != "", "非空字符串"),
    ),
}

NODE_ENUM_FIELDS: dict[str, dict[str, tuple[str, ...]]] = {
    "lesson": {
        "applies_to": ("universal", "project", "host"),
        "mode_scope": ("work", "roleplay", "any"),
    },
}

NODE_OPTIONAL_NUMBERS: dict[str, tuple[str, ...]] = {
    "insight": ("confidence",),
    "sleep_perception": ("confidence",),
}


def validate_body(node_type: str, body: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a node body for its type."""
    validate_node_type(node_type)
    _require(isinstance(body, dict), f"{node_type}.body 必须是对象")
    if node_type == "persona":
        return validate_persona_body(body)
    if node_type == "persona_overlay":
        return validate_overlay(body)
    for key, predicate, description in NODE_FIELD_RULES.get(node_type, ()):
        _require(key in body, f"{node_type} 缺少必填字段 {key}")
        _require(predicate(body[key]), f"{node_type}.{key} 必须是{description}")
    for key, allowed in NODE_ENUM_FIELDS.get(node_type, {}).items():
        if key in body:
            _require(
                body[key] in allowed,
                f"{node_type}.{key} 只能是 {'|'.join(allowed)}",
            )
    for key in NODE_OPTIONAL_NUMBERS.get(node_type, ()):
        if key in body:
            value = body[key]
            _require(
                isinstance(value, (int, float)) and not isinstance(value, bool),
                f"{node_type}.{key} 必须是数字",
            )
            _require(0.0 <= float(value) <= 1.0, f"{node_type}.{key} 必须在 0..1")
    return body


def node_title(node_type: str, body: dict[str, Any]) -> str:
    if node_type in ("persona", "persona_overlay"):
        identity = body.get("identity") if node_type == "persona" else body
        name = ""
        if isinstance(identity, dict):
            name = identity.get("name", "")
        elif node_type == "persona_overlay":
            name = body.get("name", "")
        return f"Persona · {name}" if name else "Persona"
    for key in ("title", "when", "name", "subject", "pattern", "intent", "observation"):
        value = body.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:120]
    return node_type


def node_text(node_type: str, body: dict[str, Any]) -> str:
    """Searchable projection. Keeps the original body as truth."""
    parts: list[str] = [node_type]
    for key in ("title", "when", "do", "because", "subject", "predicate", "object",
                "pattern", "text", "name", "role", "framing", "observation",
                "intent", "outcome", "recipe", "kind", "applies_to", "mode_scope"):
        value = body.get(key)
        if isinstance(value, str) and value:
            parts.append(value)
    for key in ("values", "boundaries", "tags", "evidence", "counterexamples",
                "source_lessons", "actions", "aliases"):
        value = body.get(key)
        if isinstance(value, list):
            parts.extend(str(v) for v in value)
    return "\n".join(parts)
