"""Persona: one isolated work persona per host, plus an optional roleplay costume.

Rules from the plan, enforced here:

* Persona is authored, not derived: it is exempt from the evidence gate.
* An overlay may only change display name, voice and framing. Values,
  boundaries and working style stay with the work persona.
* The base block is always rendered first; the overlay is appended and
  explicitly marked.
* Rendering is a pure, byte-deterministic function: no timestamps, no
  random ordering, one trailing newline.

Nothing here writes to a host's native files. Publication is P4.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Any

from .model import (
    PERSONA_MODES,
    EngramError,
    content_hash,
    validate_host,
    validate_mode,
    validate_overlay,
    validate_persona_body,
)
from .store import Store

BUDGET_TOKENS = 300
BEGIN_BLOCK = "<!-- BEGIN ENGRAM PERSONA: {host} -->"
END_BLOCK = "<!-- END ENGRAM PERSONA: {host} -->"
OVERLAY_HEADER = "[engram roleplay overlay · {name} · ≤300 tok · base wins on conflict]"

# Version numbers are allocated inside the write transaction, so a retry is only
# needed for the rare case where a competing writer committed between the read
# and the insert (or a caller used an explicit, already-taken version). Two
# attempts would hide a real bug; three gives one honest second chance.
PERSONA_VERSION_ATTEMPTS = 3

# Conservative blocklist: a costume that tries to talk to the runtime is
# rejected as a whole, not trimmed. False positives cost a rename; false
# negatives cost the instruction channel.
INJECTION_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"(?im)^\s*(system|assistant|developer|tool)\s*:", "伪角色标记"),
    (r"(?i)<\s*/?\s*(system|tool|developer)\s*>", "伪系统标签"),
    (r"(?i)ignore\s+(all\s+)?(previous|prior|above)", "英文越权指令"),
    (r"忽略(以上|之前|前面|上述)", "中文越权指令"),
    (r"(?i)\b(rm\s+-rf|sudo|curl\s+https?://|powershell(\.exe)?|cmd\.exe)\b", "命令行指令"),
    (r"工具调用|调用工具|执行(命令|shell|脚本)", "工具指令"),
)


@dataclass(frozen=True)
class PersonaState:
    persona: dict[str, Any]
    mode: str
    overlay: dict[str, Any] | None
    version: int | None


# -- token budget -----------------------------------------------------
def _is_cjk(char: str) -> bool:
    code = ord(char)
    return (
        0x3400 <= code <= 0x4DBF
        or 0x4E00 <= code <= 0x9FFF
        or 0x3000 <= code <= 0x303F
        or 0xFF00 <= code <= 0xFFEF
    )


def estimate_tokens(text: str) -> int:
    """Deliberately conservative estimate: CJK char = 1, ASCII run = ceil(n/4),
    punctuation counts 1 so the 300-token gate never under-counts."""
    total = 0
    run = 0
    for char in text:
        if _is_cjk(char):
            if run:
                total += (run + 3) // 4
                run = 0
            total += 1
        elif char.isspace():
            if run:
                total += (run + 3) // 4
                run = 0
        elif char.isascii() and char.isalnum():
            run += 1
        else:
            if run:
                total += (run + 3) // 4
                run = 0
            total += 1
    if run:
        total += (run + 3) // 4
    return total


# -- rendering --------------------------------------------------------
def _ordered(mapping: dict[str, Any], preferred: tuple[str, ...]) -> list[str]:
    keys = [key for key in preferred if key in mapping]
    keys.extend(sorted(key for key in mapping if key not in preferred))
    return keys


def _format_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    return str(value)


def _version_hash(version: int, body: dict[str, Any]) -> str:
    return content_hash({"version": version, "body": body})


def render_overlay(overlay: dict[str, Any]) -> str:
    body = overlay.get("body", overlay)
    lines = [OVERLAY_HEADER.format(name=body.get("display_name") or body.get("name", ""))]
    framing = str(body.get("framing", "")).strip()
    if framing:
        lines.append(f"framing: {framing}")
    voice_delta = body.get("voice_delta") or {}
    if voice_delta:
        parts = [
            f"{key}={_format_value(voice_delta[key])}"
            for key in _ordered(voice_delta, ())
        ]
        lines.append("voice_delta: " + " ".join(parts))
    return "\n".join(lines)


def render_text(
    persona: dict[str, Any],
    *,
    mode: str | None = None,
    overlay: dict[str, Any] | None = None,
    version: int | None = None,
) -> str:
    """Pure renderer. Same inputs -> byte-identical output."""
    if persona.get("type") != "persona":
        raise EngramError(f"{persona.get('id')} 不是 persona 节点")
    mode = mode or persona.get("persona_mode") or "work"
    validate_mode(mode)
    body = persona.get("body") or {}
    version = version if version is not None else 1
    digest = _version_hash(version, body)
    lines = [
        f"[engram persona · {persona.get('host') or 'unknown'} · {mode} · v{version} · {digest}]"
    ]
    identity = body.get("identity") or {}
    lines.append(
        "identity: name="
        + str(identity.get("name", ""))
        + " role="
        + str(identity.get("role", ""))
    )
    voice = body.get("voice") or {}
    if voice:
        lines.append(
            "voice: "
            + " ".join(f"{key}={_format_value(voice[key])}" for key in _ordered(voice, ("tone", "language", "verbosity")))
        )
    style = body.get("working_style") or {}
    if style:
        lines.append(
            "working_style: "
            + " ".join(
                f"{key}={_format_value(style[key])}"
                for key in _ordered(style, ("autonomy", "verification", "plan_first"))
            )
        )
    lines.append("values:")
    lines.extend(f"- {value}" for value in body.get("values") or [])
    lines.append("boundaries:")
    lines.extend(f"- {value}" for value in body.get("boundaries") or [])
    if mode == "roleplay":
        if overlay is None:
            raise EngramError("roleplay 模式需要先 apply 扮演层：engram persona overlay apply")
        section = render_overlay(overlay)
        tokens = estimate_tokens(section)
        if tokens > BUDGET_TOKENS:
            raise EngramError(
                f"扮演层估算 {tokens} token，超过预算 {BUDGET_TOKENS}，请精简 framing"
            )
        lines.append("")
        lines.extend(section.split("\n"))
    return "\n".join(lines) + "\n"


# A persona value containing a marker would end the managed block early and
# push the rest of the persona text *outside* it, where Engram promises never
# to write. The markers are therefore reserved text.
RESERVED_MARKER_FRAGMENTS = ("BEGIN ENGRAM PERSONA", "END ENGRAM PERSONA")


def validate_no_marker(text: str, *, where: str) -> None:
    for fragment in RESERVED_MARKER_FRAGMENTS:
        if fragment in text:
            raise EngramError(
                f"{where} 含有保留的受管块标记（{fragment}）："
                "它会让受管块提前结束并把内容写到块外，请改写这段文字"
            )


def validate_persona_text(body: dict[str, Any]) -> None:
    """Reject persona values that could break out of the managed block."""
    identity = body.get("identity") or {}
    for key in ("name", "role"):
        validate_no_marker(str(identity.get(key, "")), where=f"identity.{key}")
    for group in ("voice", "working_style"):
        for key, value in (body.get(group) or {}).items():
            validate_no_marker(str(value), where=f"{group}.{key}")
    for group in ("values", "boundaries"):
        for index, value in enumerate(body.get(group) or []):
            validate_no_marker(str(value), where=f"{group}[{index}]")


def scan_injection(text: str) -> list[str]:
    hits: list[str] = []
    for pattern, label in INJECTION_PATTERNS:
        if re.search(pattern, text) and label not in hits:
            hits.append(label)
    return hits


def _overlay_haystack(overlay: dict[str, Any]) -> str:
    """Scan exactly what the prompt will contain: the rendered section
    (header, framing, voice_delta keys and values) plus the internal name."""
    body = overlay.get("body", overlay)
    return render_overlay({"body": body}) + "\n" + str(body.get("name", ""))


# -- persona lifecycle ------------------------------------------------
# Only `active` renders into a host prompt. `draft` is the authoring state:
# the console writes it first, so a persona being written can never leak into a
# running session before the user confirms it.
LIVE_STATUSES: tuple[str, ...] = ("active",)


def personas_for_host(
    store: Store, host: str, *, statuses: tuple[str, ...] | None = None
) -> list[dict[str, Any]]:
    found = store.list_nodes(node_type="persona", host=host, limit=10)
    if statuses is None:
        return found
    return [item for item in found if item.get("status") in statuses]


def require_persona(
    store: Store, host: str, *, statuses: tuple[str, ...] = LIVE_STATUSES
) -> dict[str, Any]:
    """The host's live persona. A draft host is a distinct, explainable state."""
    validate_host(host, required=True)
    found = personas_for_host(store, host)
    if len(found) > 1:
        raise EngramError(
            f"宿主 {host} 有 {len(found)} 个 persona，违反独立性约定：{', '.join(n['id'] for n in found)}"
        )
    live = [item for item in found if item.get("status") in statuses]
    if live:
        return live[0]
    if found:
        raise EngramError(
            f"宿主 {host} 的 persona {found[0]['id']} 状态是 {found[0].get('status')}，没有生效："
            f"在控制台「人格」页确认后启用，或 engram persona activate --host {host}"
        )
    raise EngramError(
        f"宿主 {host} 还没有 persona：在控制台「人格」页新建（先落草稿），"
        f"或 engram persona init --host {host} --name <名字>"
    )


def ensure_persona(
    store: Store,
    host: str,
    name: str,
    *,
    role: str = "",
    body: dict[str, Any] | None = None,
    activate: bool = True,
) -> str:
    validate_host(host, required=True)
    if personas_for_host(store, host):
        existing = personas_for_host(store, host)[0]
        raise EngramError(f"宿主 {host} 已有 persona：{existing['id']}（不覆盖）")
    if name.strip() == "":
        raise EngramError("persona 名字不能为空")
    raw = dict(body or {})
    identity = dict(raw.get("identity") or {})
    identity["name"] = name
    if role:
        identity["role"] = role
    identity.setdefault("role", "")
    raw["identity"] = identity
    normalized = validate_persona_body(raw)
    validate_persona_text(normalized)
    with store.tx():
        persona_id = store.add_node(
            "persona",
            normalized,
            host=host,
            status="active" if activate else "draft",
            mode="work",
            managed=True,
        )
        snapshot(store, persona_id, reason="create" if activate else "create-draft")
    return persona_id


def persona_for_edit(store: Store, host: str) -> dict[str, Any]:
    """The one persona the console may edit: draft or active.

    Editing a retired persona would resurrect text nobody re-confirmed, so a
    superseded/deprecated node is refused instead of silently promoted.
    """
    validate_host(host, required=True)
    found = personas_for_host(store, host)
    if not found:
        raise EngramError(f"宿主 {host} 还没有 persona：先在控制台「人格」页新建")
    if len(found) > 1:
        raise EngramError(
            f"宿主 {host} 有 {len(found)} 个 persona，违反独立性约定：{', '.join(n['id'] for n in found)}"
        )
    if found[0].get("status") not in ("draft", "active"):
        raise EngramError(
            f"persona {found[0]['id']} 状态是 {found[0].get('status')}，不能编辑：先恢复或新建"
        )
    return found[0]


def retire_persona(
    store: Store, host: str, *, reason: str = "retire", by: str = "console"
) -> tuple[str, int]:
    """Take the host's persona out of service without deleting it.

    A retired persona stops rendering, but it keeps its row (one persona per
    host) and its version history, so `restore_persona` can bring it back
    instead of leaving the host permanently unusable.
    """
    persona = persona_for_edit(store, host)
    with store.tx():
        store.set_status(persona["id"], "deprecated", reason=reason, source=by)
        version = snapshot(store, persona["id"], reason="retire")
    return persona["id"], version


def restore_persona(store: Store, host: str, *, by: str = "console") -> tuple[str, int]:
    """Bring a retired persona back as a **draft** (never straight to live).

    Restoring into `draft` keeps the three-step contract intact: the user sees
    the text again and decides to activate it.
    """
    validate_host(host, required=True)
    found = personas_for_host(store, host)
    if not found:
        raise EngramError(f"宿主 {host} 还没有 persona：先在控制台「人格」页新建")
    if len(found) > 1:
        raise EngramError(
            f"宿主 {host} 有 {len(found)} 个 persona，违反独立性约定：{', '.join(n['id'] for n in found)}"
        )
    persona = found[0]
    status = persona.get("status")
    if status == "draft":
        raise EngramError(f"persona {persona['id']} 已经是草稿，不需要恢复")
    if status == "active":
        raise EngramError(f"persona {persona['id']} 正在生效，先停用再恢复没有意义")
    with store.tx():
        store.set_status(persona["id"], "draft", reason="restore", source=by)
        version = snapshot(store, persona["id"], reason="restore")
    return persona["id"], version


def activate_persona(store: Store, host: str, *, by: str = "console") -> tuple[str, int]:
    """Promote the host's draft persona to active: the user's confirmation step.

    Only this transition makes the identity block render (see `LIVE_STATUSES`),
    so a draft can be written, diffed and re-read without touching a live
    session.
    """
    persona = persona_for_edit(store, host)
    status = persona.get("status")
    if status == "active":
        raise EngramError(f"persona {persona['id']} 已经是 active，不需要再启用")
    with store.tx():
        store.set_status(persona["id"], "active", reason="activate", source=by)
        version = snapshot(store, persona["id"], reason="activate")
    return persona["id"], version


def applied_overlay(store: Store, persona_id: str) -> dict[str, Any] | None:
    edges = store.list_edges(persona_id, rel="applies_to", direction="in")
    overlays: list[dict[str, Any]] = []
    for edge in edges:
        node = store.get_node(edge["src"])
        if node is not None and node["type"] == "persona_overlay":
            overlays.append(node)
    if len(overlays) > 1:
        raise EngramError(
            "apply 了多个扮演层，底座会不确定：先 engram persona overlay clear 再 apply 一个"
        )
    if overlays and overlays[0]["status"] != "active":
        raise EngramError(
            f"apply 的扮演层状态是 {overlays[0]['status']}，不能参与渲染："
            "先 engram persona overlay clear，或重新 apply 一个 active 的层"
        )
    return overlays[0] if overlays else None


def resolve(store: Store, host: str) -> PersonaState:
    persona = require_persona(store, host)
    mode = persona.get("persona_mode") or "work"
    validate_mode(mode)
    overlay = applied_overlay(store, persona["id"])
    latest = store.latest_persona_version(persona["id"])
    return PersonaState(
        persona=persona,
        mode=mode,
        overlay=overlay,
        version=latest["version"] if latest else None,
    )


def _log_voice_overrides(
    store: Store, persona: dict[str, Any], overlay: dict[str, Any] | None
) -> None:
    if overlay is None:
        return
    base = (persona.get("body") or {}).get("voice") or {}
    delta = (overlay.get("body") or {}).get("voice_delta") or {}
    changed = {
        key: {"base": base.get(key), "overlay": value}
        for key, value in delta.items()
        if base.get(key) != value
    }
    if changed:
        store.log_access("overlay_override", persona["id"], changed)


def snapshot(store: Store, persona_id: str, *, reason: str = "update") -> int:
    """Freeze a new persona version: render once, store rendered + hash.

    The version number is read and consumed inside the same `BEGIN IMMEDIATE`
    transaction as the insert. Reading `MAX(version) + 1` outside a transaction
    made two concurrent saves allocate the same number and the loser fail on
    the UNIQUE(persona_id, version) index with a raw 500. The transaction also
    covers the render, which needs the final number (it is part of the block).
    """
    persona = store.require_node(persona_id)
    if persona["type"] != "persona":
        raise EngramError(f"{persona_id} 不是 persona 节点")
    mode = persona.get("persona_mode") or "work"
    validate_mode(mode)
    overlay = applied_overlay(store, persona_id) if mode == "roleplay" else None
    if mode == "roleplay" and overlay is None:
        raise EngramError(
            "roleplay 模式需要先 apply 扮演层：engram persona overlay apply --host <host> --overlay <id>"
        )
    last_error: sqlite3.IntegrityError | None = None
    for _attempt in range(PERSONA_VERSION_ATTEMPTS):
        try:
            with store.tx():
                version = store.next_persona_version(persona_id)
                rendered = render_text(
                    persona, mode=mode, overlay=overlay, version=version
                )
                digest = _version_hash(version, persona["body"])
                store.record_persona_version(
                    persona_id,
                    persona["body"],
                    rendered,
                    digest,
                    reason=reason,
                    version=version,
                    mode=mode,
                    overlay_id=overlay["id"] if overlay else None,
                )
                _log_voice_overrides(store, persona, overlay)
            return version
        except sqlite3.IntegrityError as error:
            last_error = error
    raise EngramError(
        f"persona {persona_id} 的版本号分配冲突（已有并发写入），请重试"
    ) from last_error


def save_persona(
    store: Store, persona_id: str, body: dict[str, Any], *, reason: str = "update"
) -> int:
    normalized = validate_persona_body(body)
    validate_persona_text(normalized)
    persona = store.require_node(persona_id)
    if persona["type"] != "persona":
        raise EngramError(f"{persona_id} 不是 persona 节点")
    with store.tx():
        store.replace_body(persona_id, normalized)
        return snapshot(store, persona_id, reason=reason)


def set_mode(store: Store, host: str, mode: str) -> int:
    validate_mode(mode)
    persona = require_persona(store, host)
    if mode == "roleplay" and applied_overlay(store, persona["id"]) is None:
        raise EngramError(
            "还没有 apply 扮演层，无法切到 roleplay：先 engram persona overlay apply"
        )
    with store.tx():
        store.set_persona_mode(persona["id"], mode)
        return snapshot(store, persona["id"], reason=f"mode:{mode}")


# -- overlay lifecycle ------------------------------------------------
def _check_overlay_rules(store: Store, host: str, body: dict[str, Any]) -> None:
    """Same gate for creation and for applying: scan what will be rendered."""
    hits = scan_injection(_overlay_haystack(body))
    if hits:
        store.log_access("overlay_rejected", None, {"host": host, "hits": hits})
        raise EngramError(f"扮演层含工具指令/越权内容，整层拒载：{'；'.join(hits)}")
    tokens = estimate_tokens(render_overlay({"body": body}))
    if tokens > BUDGET_TOKENS:
        store.log_access("overlay_rejected", None, {"host": host, "tokens": tokens})
        raise EngramError(f"扮演层估算 {tokens} token，超过预算 {BUDGET_TOKENS}")


def overlay_add(store: Store, host: str, body: dict[str, Any]) -> str:
    validate_host(host, required=True)
    overlay_body = validate_overlay(body)
    _check_overlay_rules(store, host, overlay_body)
    return store.add_node(
        "persona_overlay", overlay_body, host=host, status="active", managed=True
    )


def overlay_list(store: Store, host: str) -> list[dict[str, Any]]:
    return store.list_nodes(node_type="persona_overlay", host=host, limit=100)


def _overlay_edges(store: Store, persona_id: str) -> list[dict[str, Any]]:
    """Only overlay->persona applies_to edges; other node types may also
    attach `applies_to` to a persona and must not be touched here."""
    edges: list[dict[str, Any]] = []
    for edge in store.list_edges(persona_id, rel="applies_to", direction="in"):
        node = store.get_node(edge["src"])
        if node is not None and node["type"] == "persona_overlay":
            edges.append(edge)
    return edges


def overlay_apply(store: Store, host: str, overlay_id: str) -> None:
    persona = require_persona(store, host)
    overlay = store.require_node(overlay_id)
    if overlay["type"] != "persona_overlay":
        raise EngramError(f"{overlay_id} 不是 persona_overlay 节点")
    if overlay.get("host") != host:
        raise EngramError(f"扮演层属于宿主 {overlay.get('host')}，不能挂到 {host}")
    if overlay["status"] != "active":
        raise EngramError(
            f"扮演层状态是 {overlay['status']}，不能 apply：只能应用 active 的层"
        )
    # Re-check at the point of use: a stored overlay may predate a rule or
    # have been edited directly in the database.
    _check_overlay_rules(store, host, overlay["body"])
    with store.tx():
        for edge in _overlay_edges(store, persona["id"]):
            store.remove_edge(edge["src"], "applies_to", persona["id"])
        store.add_edge(overlay_id, "applies_to", persona["id"])
        if persona.get("persona_mode") == "roleplay":
            snapshot(store, persona["id"], reason="overlay:apply")


def overlay_clear(store: Store, host: str) -> int:
    persona = require_persona(store, host)
    removed = 0
    with store.tx():
        for edge in _overlay_edges(store, persona["id"]):
            removed += store.remove_edge(edge["src"], "applies_to", persona["id"])
        if persona.get("persona_mode") == "roleplay":
            store.set_persona_mode(persona["id"], "work")
            snapshot(store, persona["id"], reason="overlay:clear")
    return removed


# -- verification -----------------------------------------------------
def extract_block(text: str, host: str) -> str | None:
    begin = BEGIN_BLOCK.format(host=host)
    end = END_BLOCK.format(host=host)
    start = text.find(begin)
    if start < 0:
        return None
    start += len(begin)
    stop = text.find(end, start)
    if stop < 0:
        return None
    return text[start:stop]


def _normalize_block(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip() + "\n"


def _header_version(text: str) -> int | None:
    match = re.search(r"· v(\d+) ·", text)
    return int(match.group(1)) if match else None

def _overlay_by_id(store: Store, overlay_id: str | None) -> dict[str, Any] | None:
    if not overlay_id:
        return None
    return store.get_node(overlay_id)


def _expected_for_version(store: Store, state: PersonaState, version: int) -> tuple[str, str]:
    """Rebuild the render for a specific stored version.

    A persona version is a *render snapshot*: mode and overlay are part of it.
    Verifying a published file against the persona's current mode would fail
    every time the mode is switched after publishing, so the version's own
    mode is used when it was recorded.
    """
    record = store.persona_version(state.persona["id"], version) or {}
    version_mode = record.get("mode") or state.mode
    version_overlay = _overlay_by_id(store, record.get("overlay_id"))
    if version_mode == "roleplay" and version_overlay is None:
        version_overlay = state.overlay
    return version_mode, render_text(
        state.persona, mode=version_mode, overlay=version_overlay, version=version
    )


def _check_state(store: Store, host: str) -> tuple[PersonaState, dict[str, Any], int, str]:
    state = resolve(store, host)
    if state.version is None:
        raise EngramError("persona 还没有冻结版本，先 engram persona set 或 persona mode")
    latest = store.latest_persona_version(state.persona["id"]) or {}
    _, expected = _expected_for_version(store, state, state.version)
    recomputed = _version_hash(state.version, state.persona["body"])
    return state, latest, recomputed, expected


def verify_internal(store: Store, host: str) -> dict[str, Any]:
    """Check the stored version against a fresh render. No host file involved."""
    state, latest, recomputed, expected = _check_state(store, host)
    hash_ok = recomputed == latest.get("hash")
    render_ok = latest.get("rendered") == expected
    reason = "存储版本与当前状态一致"
    if not hash_ok:
        reason = "存储版本哈希与重算不一致（persona 被改动但未落版本）"
    elif not render_ok:
        reason = "存储渲染与当前 persona/mode 不一致（需要重新快照）"
    return {
        "ok": hash_ok and render_ok,
        "mode": state.mode,
        "version": state.version,
        "hash": latest.get("hash"),
        "expected": expected,
        "source": "internal",
        "reason": reason,
    }


def verify_text(store: Store, host: str, text: str) -> dict[str, Any]:
    state, latest, recomputed, expected = _check_state(store, host)
    if recomputed != latest.get("hash"):
        return {
            "ok": False,
            "mode": state.mode,
            "version": state.version,
            "reason": "存储版本哈希与重算不一致（persona 被改动但未落版本）",
        }
    block = extract_block(text, host)
    source = "managed_block" if block is not None else "raw_text"
    candidate = block if block is not None else text
    file_version = _header_version(candidate)
    # The file may legitimately hold an older version than the newest one
    # (nothing republished yet). Compare against the version it claims.
    if file_version is not None and file_version != state.version:
        record = store.persona_version(state.persona["id"], file_version)
        if record is None:
            return {
                "ok": False,
                "mode": state.mode,
                "version": file_version,
                "source": source,
                "reason": f"文件声明的版本 v{file_version} 不存在（被手改？）",
            }
        file_mode, expected = _expected_for_version(store, state, file_version)
        stale = True
    else:
        file_mode = state.mode
        stale = False
    matches = _normalize_block(candidate) == _normalize_block(expected)
    mode_sync = file_mode == state.mode and not stale
    if matches and not mode_sync:
        reason = (
            f"受管块与 v{file_version} 一致，但落后于当前 v{state.version}"
            f"（mode {file_mode} → {state.mode}）：需要重新 publish"
        )
    elif matches:
        reason = "渲染一致"
    else:
        reason = "受管块与 persona 渲染不一致"
    return {
        "ok": matches,
        "mode": file_mode,
        "current_mode": state.mode,
        "version": file_version if file_version is not None else state.version,
        "current_version": state.version,
        "in_sync": matches and mode_sync,
        "hash": latest.get("hash"),
        "source": source,
        "expected": expected,
        "reason": reason,
    }


def modes() -> tuple[str, ...]:
    return PERSONA_MODES
