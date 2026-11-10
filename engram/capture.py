"""Capture DSH sessions (and plain JSONL) into immutable episodes + experience.

The DSH session log is a multi-frame zstd file; Node's zstd decoder stops at
the first frame (verified locally), so a small optional helper under
`tools/zstd_frames.mjs` splits frames and decompresses each one. The Python
core never imports Node-specific code: `--file plain.jsonl` works without it.

Capture writes exactly one experience card per session and keeps it updated
when the session grows. It never derives lessons -- that is the P3 sleep job,
and inventing lessons here would create unvalidated memories.
"""

from __future__ import annotations

import json
import base64
import binascii
import os
import re
import shutil
import sqlite3
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .config import detect_project
from .model import EngramError
from .store import Store

MAX_TOOL_TEXT = 2000
MAX_ASSISTANT_TEXT = 4000
MAX_RECORDS = 500
# An image block in a DSH session carries its bytes inline as base64. Keep the
# bytes so the reflection worker can actually look at the picture, but cap them
# so one screenshot cannot balloon an episode: past the cap the block is
# replaced by a placeholder that says so (never silently dropped).
MAX_IMAGE_BYTES = 4 * 1024 * 1024
IMAGE_BLOCK = "image"
TOOL_HELPER = Path(__file__).resolve().parents[1] / "tools" / "zstd_frames.mjs"

USER_RECORD = "user/message"
ASSISTANT_RECORD = "assistant/message"
TOOL_CALL = "tool/call"
TOOL_RESULT = "tool/result"
TURN_END = "turn/end"

_TEST_RUN_MARKERS = (
    "pytest",
    "unittest",
    "Ran ",
    "npm test",
    "pnpm test",
    "cargo test",
    "go test",
    "dotnet test",
)
_TEST_OK_MARKERS = ("OK", "passed", "PASSED", "全部通过")
_TEST_FAIL_MARKERS = ("FAILED", "failed", "Traceback", "失败")

# Conservative correction wording. These are hints, not verdicts: sleep.py is
# the only owner that turns them into a lesson, and this module only records the
# count. A miss costs a hypothesis; a false positive would invent one.
CORRECTION_MARKERS = (
    "不对",
    "错了",
    "应该是",
    "我说的是",
    "重来",
    "纠正",
    "修正",
    "别这样",
    "不是这个意思",
)
CORRECTION_MARKERS_EN = ("wrong", "actually", "instead", "no,")

_SESSION_FILE_RE = re.compile(r"^session(?:\.v(\d+))?\.jsonl\.zstd$")
_BARE_VERSION_RE = re.compile(r"\.v(\d+)\.jsonl\.zstd$")
# `/writing-plans 规划…` -> `规划…`. The slash token must be a command, not a
# path: a following `/` means `/etc/hosts` is user text, not a command name.
_SLASH_COMMAND_RE = re.compile(r"^\s*/[A-Za-z][A-Za-z0-9_:.-]*(?:\s+|$)")


@dataclass(frozen=True)
class CapturedSession:
    session_id: str
    host: str
    project: str
    cwd: str
    created_at: str
    records: list[dict[str, Any]] = field(default_factory=list)
    first_user_text: str = ""
    outcome: str = "unknown"
    signals: dict[str, Any] = field(default_factory=dict)
    actions: list[str] = field(default_factory=list)
    subagent: bool = False
    header_version: int = 0


def _iso_from_ms(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return ""
    return (
        datetime.fromtimestamp(value / 1000.0, tz=timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def _content_text(content: Any) -> str:
    if not isinstance(content, list):
        return ""
    parts = [
        str(block.get("text", ""))
        for block in content
        if isinstance(block, dict) and block.get("type") == "text"
    ]
    return "\n".join(part for part in parts if part)


def _content_images(content: Any) -> list[dict[str, Any]]:
    """Pull image blocks out of a message, keeping the bytes.

    A picture the user sent is part of the session, not decoration. Dropping it
    would let the summarizer describe a task it never actually saw, so the
    bytes travel into the episode and the worker sends them back to the model.
    """
    if not isinstance(content, list):
        return []
    images: list[dict[str, Any]] = []
    for block in content:
        if not isinstance(block, dict) or block.get("type") != IMAGE_BLOCK:
            continue
        data = block.get("data")
        media_type = str(block.get("mimeType") or block.get("media_type") or "image/png")
        if not isinstance(data, str) or not data:
            continue
        if "," in data[:64] and data.lstrip().startswith("data:"):
            # tolerate a full data: URL
            media_type = data[5:].split(";", 1)[0] or media_type
            data = data.split(",", 1)[1]
        if not _valid_base64(data):
            images.append({"media_type": media_type, "data": "", "placeholder": "[图像数据不是合法 base64]"})
            continue
        if len(data) * 3 // 4 > MAX_IMAGE_BYTES:
            images.append(
                {
                    "media_type": media_type,
                    "data": "",
                    "placeholder": f"[图像超过 {MAX_IMAGE_BYTES // (1024 * 1024)} MB，未保存，需要重新提供]",
                }
            )
            continue
        images.append({"media_type": media_type, "data": data})
    return images


def _valid_base64(text: str) -> bool:
    try:
        base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        return False
    return True


def _cap(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def _outcome_from(reason: Any) -> str:
    if not isinstance(reason, dict):
        return "unknown"
    kind = str(reason.get("kind", "")).lower()
    inner = reason.get("reason")
    inner_kind = str(inner.get("kind", "")).lower() if isinstance(inner, dict) else ""
    if kind in ("completed", "complete", "done"):
        return "success"
    if kind in ("failed", "error", "killed"):
        return "fail"
    if kind == "aborted":
        return "partial" if inner_kind in ("", "user") else "fail"
    return "unknown"


def _looks_like_correction(text: str) -> bool:
    """Suspect only: a conservative phrase the user typed at the agent."""
    if not text:
        return False
    lower = text.lower()
    return any(marker in text for marker in CORRECTION_MARKERS) or any(
        marker in lower for marker in CORRECTION_MARKERS_EN
    )


def _signals_from_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    signals: dict[str, Any] = {
        "events": len(records),
        "turns": 0,
        "user_turns_after_first": 0,
        "tool_calls": 0,
        "tool_errors": 0,
        "test_ok": 0,
        "test_fail": 0,
        # `corrections` counts *suspected* corrections (a later user message
        # carrying conservative wording). Real turn counts live next to it so a
        # reader never mistakes the heuristic for the whole conversation.
        "corrections": 0,
        "truncated": 0,
        "duration_ms": 0,
    }
    user_seen = 0
    for record in records:
        kind = record.get("kind")
        if kind == "turn_end":
            signals["turns"] += 1
        elif kind == "tool_call":
            signals["tool_calls"] += 1
        elif kind == "tool_result":
            if record.get("error"):
                signals["tool_errors"] += 1
            text = str(record.get("text", ""))
            if any(marker in text for marker in _TEST_RUN_MARKERS):
                if any(marker in text for marker in _TEST_OK_MARKERS):
                    signals["test_ok"] += 1
                if any(marker in text for marker in _TEST_FAIL_MARKERS):
                    signals["test_fail"] += 1
        elif kind == "user":
            user_seen += 1
            if user_seen > 1:
                signals["user_turns_after_first"] += 1
                if _looks_like_correction(str(record.get("text", ""))):
                    signals["corrections"] += 1
        if record.get("truncated"):
            signals["truncated"] += 1
    return signals


def _strip_command(text: str) -> str:
    """Drop a leading slash command so intent is the user's words, not the verb.

    `/writing-plans 把方案写完` is a request to plan; the intent should read
    `把方案写完`. A leading path (`/etc/hosts`) is not a command and stays put.
    """
    cleaned = _SLASH_COMMAND_RE.sub("", str(text or ""), count=1)
    return cleaned.strip()


def is_subagent_header(header: dict[str, Any]) -> bool:
    """DSH marks spawned sessions with `origin: subagent` or a delegation depth.

    `parentSession` alone is *fork lineage*, not a subagent: a forked session can
    be the user's main conversation. Only the two explicit markers count.
    """
    if not isinstance(header, dict):
        return False
    if header.get("origin") == "subagent":
        return True
    try:
        return int(header.get("delegationDepth") or 0) > 0
    except (TypeError, ValueError):
        return False


def _header_version(header: dict[str, Any]) -> int:
    """Header schema version; 0 when the fixture does not carry one."""
    try:
        return int(header.get("version") or 0)
    except (TypeError, ValueError):
        return 0


def _actions_from(records: Iterable[dict[str, Any]], *, keep: int = 50) -> list[str]:
    actions = [str(record.get("name", "")) for record in records if record.get("kind") == "tool_call"]
    if len(actions) <= keep:
        return actions
    return actions[:keep] + ["…"]


def _user_message_accepted(data: dict[str, Any]) -> tuple[bool, str]:
    """Is this `user/message` a real user turn?

    DSH stamps a `source.kind` on every user-role message. Only `user` is a
    person typing: `runtime-context` (including memory injected by a plugin),
    `user-approval`, `skill-catalog`, `time-context`, `plan-mode` and
    `agent-message` are all host/plugin generated. Capturing those as user
    text would let the system learn from its own injections.

    A missing `source` stays accepted: plain JSONL fixtures and other hosts do
    not always carry one, and this must not silently drop their turns.
    """
    source = data.get("source")
    if not isinstance(source, dict):
        return True, ""
    kind = source.get("kind")
    if isinstance(kind, str) and kind and kind != "user":
        return False, kind
    if source.get("form") == "relay":
        return False, "relay"
    return True, ""


def parse_events(events: list[dict[str, Any]], *, max_records: int = MAX_RECORDS) -> CapturedSession:
    header: dict[str, Any] = {}
    records: list[dict[str, Any]] = []
    first_user_text = ""
    outcome = "unknown"
    turn_outcomes: list[str] = []
    skipped_user_kinds: dict[str, int] = {}
    for event in events:
        if not isinstance(event, dict):
            continue
        event_type = event.get("type")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        # `truncated` is only bound by the branches that call _cap(); turn/end
        # carries no text. Reset it per event so a session whose first capturable
        # record is a turn/end does not raise UnboundLocalError.
        truncated = False
        if event_type == "session" and not header:
            header = event
            continue
        if event_type == USER_RECORD:
            accepted, reason = _user_message_accepted(data)
            if not accepted:
                skipped_user_kinds[reason] = skipped_user_kinds.get(reason, 0) + 1
                continue
            text, truncated = _cap(_content_text(data.get("content")), MAX_ASSISTANT_TEXT)
            images = _content_images(data.get("content"))
            if not text and not images:
                continue
            if not first_user_text:
                # A slash command is the verb, not the intent: `/writing-plans …`
                # means "write the plan …". If the command was the whole message,
                # keep looking at later turns instead of storing a bare verb.
                cleaned = _strip_command(text)
                if cleaned:
                    first_user_text = cleaned
            record = {
                "kind": "user",
                "turn": data.get("turn"),
                "step": data.get("step"),
                "text": text,
            }
            if images:
                record["images"] = images
        elif event_type == ASSISTANT_RECORD:
            message = data.get("message") if isinstance(data.get("message"), dict) else {}
            text, truncated = _cap(_content_text(message.get("content")), MAX_ASSISTANT_TEXT)
            if not text:
                continue
            record = {
                "kind": "assistant",
                "turn": data.get("turn"),
                "step": data.get("step"),
                "text": text,
            }
        elif event_type == TOOL_CALL:
            arguments = data.get("arguments")
            if not isinstance(arguments, str):
                arguments = json.dumps(arguments, ensure_ascii=False, sort_keys=True)
            arguments, truncated = _cap(arguments, MAX_TOOL_TEXT)
            record = {
                "kind": "tool_call",
                "turn": data.get("turn"),
                "step": data.get("step"),
                "name": str(data.get("name", "")),
                "arguments": arguments,
            }
        elif event_type == TOOL_RESULT:
            message = data.get("message") if isinstance(data.get("message"), dict) else {}
            content = data.get("content") or message.get("content")
            error = bool(
                data.get("isError")
                or message.get("isError")
                or (isinstance(data.get("error"), (str, dict)) and data.get("error"))
            )
            text, truncated = _cap(_content_text(content), MAX_TOOL_TEXT)
            record = {
                "kind": "tool_result",
                "turn": data.get("turn"),
                "step": data.get("step"),
                "call_id": str(data.get("toolCallId") or data.get("callId") or ""),
                "error": error,
                "text": text,
            }
        elif event_type == TURN_END:
            reason = data.get("reason")
            outcome = _outcome_from(reason)
            turn_outcomes.append(outcome)
            record = {"kind": "turn_end", "turn": data.get("turn"), "reason": reason}
        else:
            continue
        if truncated:
            record["truncated"] = True
        records.append(record)

    if not records:
        raise EngramError("会话里没有可捕获的消息（只有会话头）")

    signals = _signals_from_records(records)
    signals["turn_outcomes"] = turn_outcomes
    if skipped_user_kinds:
        signals["skipped_user_kinds"] = dict(sorted(skipped_user_kinds.items()))
    times = [event.get("time") for event in events if isinstance(event.get("time"), (int, float))]
    if times:
        signals["duration_ms"] = int(max(times) - min(times))
    if len(records) > max_records:
        head_count = max_records // 2
        tail_count = max_records - head_count
        dropped = len(records) - head_count - tail_count
        records = (
            records[:head_count]
            + [{"kind": "truncated", "dropped": dropped}]
            + records[-tail_count:]
        )
        signals["truncated"] += 1

    session_id = str(header.get("id") or "")
    cwd = str(header.get("cwd") or "")
    if not session_id:
        raise EngramError("会话头缺少 id，无法确定 session_id")
    return CapturedSession(
        session_id=session_id,
        host="dsh",
        project=detect_project(cwd) if cwd else "",
        cwd=cwd,
        created_at=_iso_from_ms(header.get("createdAt")),
        records=records,
        first_user_text=first_user_text,
        outcome=outcome,
        signals=signals,
        actions=_actions_from(records),
        subagent=is_subagent_header(header),
        header_version=_header_version(header),
    )


def safe_quote(text: str, *, min_len: int = 6, max_len: int = 120) -> str:
    """Longest run without JSON-special characters.

    Evidence quotes are checked against the raw episode file, where `"`, `\\`
    and control characters are escaped; only an escape-free run is a literal
    substring. Shorter runs are dropped instead of weakening the gate.
    """
    best: list[str] = []
    current: list[str] = []
    for char in str(text):
        if char in '"\\\n\r\t' or ord(char) < 0x20:
            if len(current) > len(best):
                best = current
            current = []
        else:
            current.append(char)
    if len(current) > len(best):
        best = current
    quote = "".join(best).strip()
    if len(quote) < min_len:
        return ""
    return quote[:max_len].strip()


# -- session discovery / loading -------------------------------------
def dsh_home_path(explicit: str | Path | None = None) -> Path:
    if explicit is not None:
        return Path(explicit).expanduser()
    env = os.environ.get("DSH_HOME", "").strip()
    return Path(env).expanduser() if env else Path.home() / ".dsh"


def _session_file_version(path: Path) -> int:
    """`session.v4…` -> 4, `session.v3…` -> 3, `session.jsonl…` -> 1."""
    match = _SESSION_FILE_RE.match(path.name)
    if match:
        return int(match.group(1)) if match.group(1) else 1
    bare = _BARE_VERSION_RE.search(path.name)
    return int(bare.group(1)) if bare else 1


def list_dsh_sessions(dsh_home: str | Path | None = None) -> list[dict[str, Any]]:
    """One entry per session directory, at its newest schema version.

    DSH upgrades the log format in place, so a long-lived session directory can
    hold `session.v3…` next to `session.v4…`. Listing both would present one
    conversation twice; the highest version is the readable one.
    """
    root = dsh_home_path(dsh_home) / "sessions"
    if not root.exists():
        return []
    best: dict[str, tuple[int, Path]] = {}
    for path in root.glob("*/*/session*.jsonl.zstd"):
        version = _session_file_version(path)
        key = str(path.parent)
        current = best.get(key)
        if current is None or version > current[0]:
            best[key] = (version, path)
    sessions: list[dict[str, Any]] = []
    for version, path in best.values():
        try:
            stat = path.stat()
        except OSError:
            continue
        sessions.append(
            {
                "session_id": path.parent.name,
                "path": str(path),
                "mtime": int(stat.st_mtime),
                "bytes": int(stat.st_size),
                "version": int(version),
            }
        )
    sessions.sort(key=lambda item: (-item["mtime"], item["session_id"]))
    return sessions


def resolve_session(
    sessions: list[dict[str, Any]],
    *,
    session: str | None = None,
    latest: bool = False,
) -> dict[str, Any]:
    if not sessions:
        raise EngramError("没有找到 DSH 会话日志：检查 DSH_HOME，或用 --file 指定 JSONL")
    if latest:
        return sessions[0]
    if not session:
        raise EngramError("需要 --session <id> 或 --latest")
    exact = [item for item in sessions if item["session_id"] == session]
    if exact:
        return exact[0]
    partial = [item for item in sessions if item["session_id"].startswith(session)]
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        candidates = ", ".join(item["session_id"] for item in partial[:5])
        raise EngramError(f"会话前缀不唯一（{session}）：{candidates} …")
    raise EngramError(f"找不到会话：{session}（共 {len(sessions)} 个）")


def decompress_zstd(path: str | Path) -> str:
    node = shutil.which("node")
    if node is None:
        raise EngramError(
            "读取 DSH 会话需要 Node（多帧 zstd 解压）：请安装 Node，"
            "或用 --file 提供一个已解压的 JSONL 会话文件"
        )
    if not TOOL_HELPER.exists():
        raise EngramError(f"缺少解压助手：{TOOL_HELPER}")
    try:
        proc = subprocess.run(
            [node, str(TOOL_HELPER), str(path)],
            capture_output=True,
            timeout=300,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EngramError(f"解压会话失败：{exc}") from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()[:300]
        raise EngramError(f"解压会话失败（{path}）：{detail or '未知错误'}")
    return proc.stdout.decode("utf-8", errors="replace")


def read_session_text(path: str | Path) -> str:
    candidate = Path(path)
    if not candidate.exists():
        raise EngramError(f"会话文件不存在：{path}")
    if candidate.suffix == ".zstd":
        return decompress_zstd(candidate)
    try:
        return candidate.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise EngramError(f"会话文件不是 UTF-8 文本：{path}") from exc
    except OSError as exc:
        raise EngramError(f"读取会话失败 {path}: {exc}") from exc


def read_session_header(path: str | Path) -> dict[str, Any]:
    """The session header, without paying for the whole log.

    A DSH `.zstd` log is a multi-frame file whose first frame holds the complete
    session header (verified locally), so `zstd_frames.mjs --first` reads a few
    kilobytes per session. Plain JSONL is read line by line. Every failure --
    missing Node, a corrupt frame, an unreadable file -- returns `{}`: callers
    treat "no header" as "unknown, not a subagent", never as a crash.
    """
    try:
        candidate = Path(path)
        if candidate.suffix == ".zstd":
            text = _first_frame_text(candidate)
        else:
            with candidate.open("r", encoding="utf-8-sig") as handle:
                text = handle.readline()
        for line in str(text).replace("\r\n", "\n").split("\n"):
            if not line.strip():
                continue
            value = json.loads(line)
            if isinstance(value, dict) and value.get("type") == "session":
                return value
        return {}
    except Exception:  # noqa: BLE001 - header probing is strictly best effort
        return {}


def _first_frame_text(path: Path) -> str:
    node = shutil.which("node")
    if node is None:
        raise EngramError("读取 DSH 会话头需要 Node（zstd 解压）：请安装 Node")
    if not TOOL_HELPER.exists():
        raise EngramError(f"缺少解压助手：{TOOL_HELPER}")
    proc = subprocess.run(
        [node, str(TOOL_HELPER), str(path), "--first"],
        capture_output=True,
        timeout=30,
    )
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()[:300]
        raise EngramError(f"读取会话头失败（{path}）：{detail or '未知错误'}")
    return proc.stdout.decode("utf-8", errors="replace")


def normalize_episode_text(text: str) -> str:
    """Keep JSONL as-is when every line is a JSON object; wrap plain text as
    one note record. Used by `remember` so both forms are accepted."""
    lines = [line for line in text.replace("\r\n", "\n").split("\n") if line.strip()]
    parsed: list[dict[str, Any]] = []
    for line in lines:
        try:
            value = json.loads(line)
        except ValueError:
            parsed = []
            break
        if not isinstance(value, dict):
            parsed = []
            break
        parsed.append(value)
    if parsed:
        return "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in parsed)
    return json.dumps({"kind": "note", "text": text}, ensure_ascii=False) + "\n"


def parse_jsonl(text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for line_number, line in enumerate(text.split("\n"), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except ValueError as exc:
            raise EngramError(f"会话第 {line_number} 行不是合法 JSON：{exc}") from exc
        if isinstance(value, dict):
            events.append(value)
    return events


def load_session(
    *,
    file: str | Path | None = None,
    dsh_home: str | Path | None = None,
    session: str | None = None,
    latest: bool = False,
    include_subagents: bool = False,
) -> tuple[CapturedSession, Path | None]:
    """Load one session. `--latest` prefers the newest *main* session.

    A subagent transcript is a real capture target when the user names it
    (`--session`/`--file`): the result carries `subagent=True` and the CLI says
    so. But "latest" means "the conversation I just had", and a spawned worker
    finishing later would otherwise steal it, so those are skipped unless
    `include_subagents` is set.
    """
    if file is not None:
        path = Path(file)
        text = read_session_text(path)
        return parse_events(parse_jsonl(text)), path
    sessions = list_dsh_sessions(dsh_home)
    if latest:
        if not sessions:
            raise EngramError("没有找到 DSH 会话日志：检查 DSH_HOME，或用 --file 指定 JSONL")
        skipped = 0
        for entry in sessions:
            path = Path(entry["path"])
            header = read_session_header(path)
            if is_subagent_header(header) and not include_subagents:
                skipped += 1
                continue
            return parse_events(parse_jsonl(read_session_text(path))), path
        raise EngramError(
            f"最近的 {skipped} 个会话都是子代理会话，没有主会话可捕获："
            "加 --include-subagents 抓取子代理，或用 --session 指定会话"
        )
    entry = resolve_session(sessions, session=session, latest=False)
    path = Path(entry["path"])
    return parse_events(parse_jsonl(read_session_text(path))), path


# -- writing ----------------------------------------------------------
def capture_session(
    store: Store,
    captured: CapturedSession,
    *,
    host: str | None = None,
    mode: str = "work",
) -> dict[str, Any]:
    if not captured.first_user_text.strip():
        raise EngramError(
            "会话没有文本 user 消息，无法生成 experience.intent；"
            "先跳过该会话，或让 capture 支持纯工具会话后再试"
        )
    episode_id = store.episodes.put_records(captured.records)
    existing = store.find_experience_by_session(captured.session_id)
    evidence_episodes = (
        {str(row["episode_id"]) for row in store.list_evidence(existing["id"])}
        if existing
        else set()
    )
    already_captured = bool(
        existing
        and (
            (existing.get("body") or {}).get("latest_episode") == episode_id
            or episode_id in evidence_episodes
        )
    )
    if already_captured:
        return {
            "status": "unchanged",
            "session_id": captured.session_id,
            "episode": episode_id,
            "experience": existing["id"],
            "outcome": captured.outcome,
            "events": len(captured.records),
            "signals": captured.signals,
            "subagent": captured.subagent,
            "header_version": captured.header_version,
        }

    previous_episodes = list(
        (existing.get("body") or {}).get("evidence_episodes") or []
    ) if existing else []
    evidence_list = list(dict.fromkeys([*previous_episodes, episode_id]))
    body = {
        "intent": captured.first_user_text[:200],
        "outcome": captured.outcome,
        "session_id": captured.session_id,
        "latest_episode": episode_id,
        "cwd": captured.cwd,
        "signals": captured.signals,
        "actions": captured.actions,
        "evidence_episodes": evidence_list,
        "subagent": captured.subagent,
        "header_version": captured.header_version,
    }
    quote = safe_quote(captured.first_user_text)
    warning = "" if quote else "没有可安全引用的原文片段，experience 保持 draft 且无证据"
    with store.tx():
        status = "created"
        try:
            if existing:
                store.replace_body(existing["id"], body)
                experience_id = existing["id"]
                status = "updated"
            else:
                experience_id = store.add_node(
                    "experience",
                    body,
                    host=host or captured.host,
                    project=captured.project or None,
                    status="draft",
                    mode=mode,
                )
        except sqlite3.IntegrityError:
            # Another process captured the same session concurrently: the
            # unique session index won, so update that card instead.
            existing = store.find_experience_by_session(captured.session_id)
            if existing is None:
                raise
            store.replace_body(existing["id"], body)
            experience_id = existing["id"]
            status = "updated"
        if quote:
            try:
                store.add_evidence(experience_id, episode_id, quote)
            except EngramError as exc:
                warning = f"证据写入失败：{exc}"
    return {
        "status": status,
        "session_id": captured.session_id,
        "episode": episode_id,
        "experience": experience_id,
        "outcome": captured.outcome,
        "events": len(captured.records),
        "signals": captured.signals,
        "quote": quote,
        "warning": warning,
        "subagent": captured.subagent,
        "header_version": captured.header_version,
    }
