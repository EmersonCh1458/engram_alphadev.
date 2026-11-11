"""Guided host installation: managed blocks, recorded hashes, exact reversal.

Every write is backed by a hash record in `<home>/install.json`, so `uninstall`
can prove it is removing only what `install` added. When a file was edited
after installation, uninstall refuses instead of eating the edit.

This module never guesses: the host registry decides whether a target is
writable, and project-scope hosts require `--project`.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import hosts, publish, settings
from .config import atomic_write_bytes
from .model import EngramError

STATE_VERSION = 1
STATE_NAME = "install.json"
BOM_CHAR = "\ufeff"

STEP_STATUSES = ("planned", "applied", "skipped", "already", "removed", "failed")


@dataclass
class Step:
    id: str
    status: str
    target: str = ""
    detail: str = ""
    before_sha: str | None = None
    after_sha: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "status": self.status,
            "target": self.target,
            "detail": self.detail,
        }
        if self.before_sha:
            out["before_sha"] = self.before_sha
        if self.after_sha:
            out["after_sha"] = self.after_sha
        if self.extra:
            out["extra"] = self.extra
        return out


# -- state -------------------------------------------------------------------


def state_path(home: Path) -> Path:
    return Path(home) / STATE_NAME


def load_state(home: Path) -> dict[str, Any]:
    path = state_path(home)
    if not path.exists():
        return {"version": STATE_VERSION, "hosts": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise EngramError(f"安装记录损坏：{path}（{exc}）\n修好或删除它再继续。") from exc
    if not isinstance(data, dict) or not isinstance(data.get("hosts"), dict):
        raise EngramError(f"安装记录格式不对：{path}")
    return data


def save_state(home: Path, state: dict[str, Any]) -> None:
    root = Path(home)
    root.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(
        state_path(root),
        (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )


def host_state(home: Path, host: str) -> dict[str, Any] | None:
    return load_state(home)["hosts"].get(host)


# -- helpers -----------------------------------------------------------------


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _read_text(path: Path) -> tuple[str, bool]:
    raw = path.read_bytes()
    return raw.decode("utf-8-sig"), raw.startswith(b"\xef\xbb\xbf")


def _write_text(path: Path, text: str, *, had_bom: bool) -> None:
    data = text.encode("utf-8")
    if had_bom:
        data = b"\xef\xbb\xbf" + data
    atomic_write_bytes(path, data)


def _backup(path: Path) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 1_000_000:06d}"
    target = path.with_name(f"{path.name}.bak-engram-{stamp}")
    target.write_bytes(path.read_bytes())
    return target


def _entry(home: Path, host: str) -> dict[str, Any]:
    state = load_state(home)
    return state["hosts"].get(host) or {"files": []}


def _record(home: Path, host: str, entry: dict[str, Any]) -> None:
    state = load_state(home)
    state["hosts"][host] = entry
    save_state(home, state)


def _existing_file_entry(home: Path, adapter: hosts.HostAdapter, target: Path) -> dict[str, Any] | None:
    """The first-install record for this file, if any.

    Reinstalling must not overwrite the original `before_sha`/backup: uninstall
    has to restore the file as it was *before Engram ever touched it*.
    """
    for item in _entry(home, adapter.id).get("files", []):
        if item.get("path") == str(target):
            return item
    return None


# -- markdown ----------------------------------------------------------------


def install_markdown(
    home: Path,
    adapter: hosts.HostAdapter,
    *,
    project: str | Path | None = None,
    dry_run: bool = False,
    hook_enabled: bool = False,
    state: dict[str, Any] | None = None,
) -> Step:
    """Add or refresh the PROTOCOL block in the host's native instruction file."""
    if adapter.md is None:
        raise EngramError(f"{adapter.id} 没有可写的指令文件")
    if not adapter.md.writable:
        raise EngramError(f"{adapter.id} 的指令文件在本版本只读")
    target = hosts.expand(adapter.md.path, project=project)
    previous = _existing_file_entry(home, adapter, target)
    created = not target.exists()
    if created:
        text, had_bom = "", False
    else:
        text, had_bom = _read_text(target)

    body = hosts.protocol_body(adapter, hook_enabled=hook_enabled)
    newline = publish.detect_newline(text)
    block = publish.managed_block(body, adapter.id, newline, tag=hosts.PROTOCOL_TAG)
    prefix = ""
    if created and adapter.md.fmt == "mdc":
        # Cursor only applies a rule when the frontmatter is the very first
        # thing in the file, so it must stay outside the managed block.
        prefix = hosts.MDC_FRONTMATTER + ("\r\n" if newline == "\r\n" else "\n")
    if created:
        after = prefix + block
    else:
        after = publish.splice(text, block, adapter.id, tag=hosts.PROTOCOL_TAG)
    before_sha = previous.get("before_sha") if previous and not created else None
    before_sha = before_sha or _sha(text)
    after_sha = _sha(after)

    if after == text and not created:
        return Step(
            "md",
            "already",
            str(target),
            "协议块已存在且内容一致",
            before_sha,
            after_sha,
        )

    step = Step(
        "md",
        "planned" if dry_run else "applied",
        str(target),
        "新建文件 + 协议块" if created else f"追加/替换协议块（+{len(after) - len(text)} 字符）",
        before_sha,
        after_sha,
    )
    if dry_run:
        return step

    if created and target.exists():
        # Someone created the file between our check and the write; do not
        # clobber it, ask for a rerun instead.
        raise EngramError(f"{target} 刚刚被创建了，重跑一次 install 以合并，不会覆盖它")
    if target.parent and not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
    if not created and not (previous and previous.get("backup") and Path(previous["backup"]).exists()):
        step.extra["backup"] = str(_backup(target))
    _write_text(target, after, had_bom=had_bom)

    entry = state if state is not None else _entry(home, adapter.id)
    files = [item for item in entry.get("files", []) if item.get("path") != str(target)]
    record_backup = step.extra.get("backup")
    if previous and previous.get("backup") and Path(previous["backup"]).exists():
        record_backup = previous["backup"]
    files.append(
        {
            "path": str(target),
            "kind": "markdown",
            "tag": hosts.PROTOCOL_TAG,
            "created": previous.get("created", created) if previous else created,
            "before_sha": before_sha,
            "after_sha": after_sha,
            "backup": record_backup,
            "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
    )
    entry.update({"host": adapter.id, "installed_at": entry.get("installed_at") or time.strftime("%Y-%m-%dT%H:%M:%S"), "files": files})
    _record(home, adapter.id, entry)
    return step


def uninstall_markdown(
    home: Path, adapter: hosts.HostAdapter, entry: dict[str, Any], *, dry_run: bool = False, force: bool = False
) -> Step:
    target = Path(entry["path"])
    if not target.exists():
        return Step("md", "skipped", str(target), "文件已不存在")
    text, had_bom = _read_text(target)
    if _sha(text) != entry.get("after_sha"):
        if not force:
            raise EngramError(
                f"{target} 在安装后被改过，拒绝卸载（会吞掉你的编辑）。\n"
                "确认要移除 Engram 的块，加 --force。"
            )
        backup = entry.get("backup")
        if backup and Path(backup).exists():
            step = Step("md", "planned" if dry_run else "removed", str(target), "文件被改过：还原安装前备份")
            if not dry_run:
                target.write_bytes(Path(backup).read_bytes())
            return step
    if entry.get("created"):
        if _sha(text) != entry.get("after_sha") and not force:
            raise EngramError(
                f"{target} 是安装时创建的文件，但现在被改过；直接删除会吞掉这些改动。\n"
                "确认要删除就加 --force。"
            )
        step = Step("md", "planned" if dry_run else "removed", str(target), "删除安装时创建的文件")
        if not dry_run:
            target.unlink()
        return step

    candidate = publish.block_external_text(text, adapter.id, tag=hosts.PROTOCOL_TAG)
    if _sha(candidate) != entry.get("before_sha"):
        # splice() adds exactly one separator newline when the original did not
        # end with one; popping it is what makes the restore byte-identical.
        for cut in ("\r\n", "\n"):
            if candidate.endswith(cut) and _sha(candidate[: -len(cut)]) == entry.get("before_sha"):
                candidate = candidate[: -len(cut)]
                break
    if _sha(candidate) != entry.get("before_sha"):
        raise EngramError(
            f"无法把 {target} 逐字节恢复到安装前（可能被外部工具重排）。\n"
            "原文件备份见安装记录；也可以手工删掉 ENGRAM PROTOCOL 块。"
        )
    step = Step("md", "planned" if dry_run else "removed", str(target), "移除协议块")
    if not dry_run:
        _write_text(target, candidate, had_bom=had_bom)
    return step


# -- profile (DSH): MCP row + hook row in one managed block ------------------

PROFILE_BEGIN = "# >>> engram managed (do not edit) >>>"
PROFILE_END = "# <<< engram managed <<<"


def _yaml_str(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def dsh_profile_rows(
    *,
    python: str,
    repo: str | Path,
    home: str | Path,
    include_mcp: bool = True,
    hook: bool = False,
    capture: bool = True,
    recall_budget: int = 800,
    recall_limit: int = 6,
    recall_refresh_every: int = 1,
) -> str:
    """The two rows, rendered as YAML. One owner for both the installer and docs.

    Recall values are parameters, not constants: settings.json is the editable
    source and the installer snapshots it into the profile (the hook does not
    read settings at runtime).

    `refreshEvery` is omitted when it is 1 (the historical per-turn behaviour),
    so an untouched profile block stays byte-identical to earlier releases.
    """
    code = hosts.bootstrap_code(repo, home)
    try:
        refresh_every = int(recall_refresh_every)
    except (TypeError, ValueError):
        refresh_every = 1
    recall_extra = f", refreshEvery: {refresh_every}" if refresh_every > 1 else ""
    lines: list[str] = ["- insert:"]
    if include_mcp:
        lines += [
            "    - id: mcp-engram",
            "      name: '@deepseek-ai/dsh-mcp-client'",
            "      config:",
            "        serverName: engram",
            "        transport: stdio",
            f"        command: {_yaml_str(python)}",
            f"        args: ['-c', {_yaml_str(code)}]",
            "        failOnStartupError: false",
        ]
    if hook:
        lines += [
            "    - id: engram-hook",
            "      name: './engram-hook/index.js'",
            "      config:",
            f"        python: {_yaml_str(python)}",
            f"        repo: {_yaml_str(str(repo))}",
            f"        home: {_yaml_str(str(home))}",
            "        host: dsh",
            f"        recall: {{budget: {int(recall_budget)}, limit: {int(recall_limit)}, timeoutMs: 1500{recall_extra}}}",
            "        capture: {enabled: %s, timeoutMs: 20000}" % ("true" if capture else "false"),
        ]
    return "\n".join(lines)


def _recall_settings(home: str | Path) -> tuple[int, int, int]:
    """Settings values to snapshot into the hook profile.

    A broken settings.json must not block installation: the defaults are what a
    fresh install would use anyway, and the console can fix the file later.
    """
    try:
        cfg = settings.load(home)
    except EngramError:
        cfg = settings.defaults()
    recall = cfg.get("recall") if isinstance(cfg, dict) else {}
    if not isinstance(recall, dict):
        recall = {}

    def _int(key: str, fallback: int) -> int:
        try:
            return int(recall.get(key))
        except (TypeError, ValueError):
            return fallback

    return _int("budget", 800), _int("limit", 6), _int("refreshEvery", 1)


def _profile_block(rows: str, newline: str = "\n") -> str:
    block = f"{PROFILE_BEGIN}\n{rows}\n{PROFILE_END}\n"
    return block.replace("\n", newline) if newline != "\n" else block


def _splice_profile(text: str, block: str) -> str:
    start = text.find(PROFILE_BEGIN)
    if start < 0:
        if text.strip():
            return text.rstrip("\r\n") + "\n\n" + block
        return block
    stop = text.find(PROFILE_END, start)
    if stop < 0:
        raise EngramError("profile 里的 engram 受管块不完整（有 BEGIN 没 END），先手工修好再装")
    stop += len(PROFILE_END)
    if text.startswith("\r\n", stop):
        stop += 2
    elif text.startswith("\n", stop):
        stop += 1
    return text[:start] + block + text[stop:]


def _dsh_check_overlay(profile: str, block: str, ids: tuple[str, ...] = ("mcp-engram",)) -> None:
    """Compose the profile with our block as an overlay before touching it."""
    import shutil
    import subprocess
    import tempfile

    exe = shutil.which("dsh")
    if not exe:
        raise EngramError("找不到 dsh：无法预验证 profile。装好 dsh CLI 后再接入。")
    handle = tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False, encoding="utf-8")
    try:
        handle.write(block)
        handle.close()
        proc = subprocess.run(
            [exe, "--profile", profile, "--patch", handle.name, "--dump-config"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )
        if proc.returncode != 0:
            raise EngramError(
                "profile 预组合失败，未写入任何文件：\n" + (proc.stderr or proc.stdout)[-1500:]
            )
        missing = [item for item in ids if f"id: {item}" not in proc.stdout]
        if missing:
            raise EngramError(
                "预组合输出里没有 " + ", ".join(missing) + "：block 没被接受，未写入。"
            )
    finally:
        Path(handle.name).unlink(missing_ok=True)


def _dsh_check_live(profile: str, ids: tuple[str, ...]) -> None:
    import shutil
    import subprocess

    exe = shutil.which("dsh")
    if not exe:
        return
    proc = subprocess.run(
        [exe, "--profile", profile, "--dump-config"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    missing = [item for item in ids if f"id: {item}" not in proc.stdout]
    if missing:
        raise EngramError("写入后 dump-config 里找不到：" + ", ".join(missing))


def install_profile(
    home: Path,
    adapter: hosts.HostAdapter,
    *,
    python: str | None = None,
    repo: str | Path | None = None,
    include_mcp: bool = True,
    hook: bool = False,
    capture: bool = True,
    dry_run: bool = False,
    checker=None,
    live_checker=None,
) -> Step:
    if adapter.mcp is None or adapter.mcp.fmt != "yaml" or adapter.mcp.path is None:
        raise EngramError(f"{adapter.id} 不支持受管 profile 块")
    import sys

    python = python or sys.executable
    repo = repo or Path(__file__).resolve().parents[1]
    target = hosts.expand(adapter.mcp.path)
    profile = target.parent.name
    previous = _existing_file_entry(home, adapter, target)
    created = not target.exists()
    text, had_bom = ("", False) if created else _read_text(target)
    newline = publish.detect_newline(text)
    recall_budget, recall_limit, recall_refresh_every = _recall_settings(home)
    rows = dsh_profile_rows(
        python=python,
        repo=repo,
        home=home,
        include_mcp=include_mcp,
        hook=hook,
        capture=capture,
        recall_budget=recall_budget,
        recall_limit=recall_limit,
        recall_refresh_every=recall_refresh_every,
    )
    block = _profile_block(rows, newline)
    after = _splice_profile(text, block)

    ids = (["mcp-engram"] if include_mcp else []) + (["engram-hook"] if hook else [])
    (checker or _dsh_check_overlay)(profile, block, tuple(ids))

    if after == text and not created:
        return Step("profile", "already", str(target), "受管块已存在且内容一致")
    before_sha = previous.get("before_sha") if previous and not created else None
    before_sha = before_sha or _sha(text)
    step = Step(
        "profile",
        "planned" if dry_run else "applied",
        str(target),
        "写入受管块：" + " + ".join(ids),
        before_sha,
        _sha(after),
    )
    step.extra["ids"] = ids
    if dry_run:
        return step

    if created and target.exists():
        raise EngramError(f"{target} 刚刚被创建了，重跑一次 install 以合并，不会覆盖它")
    if target.parent and not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
    record_backup = None
    if previous and previous.get("backup") and Path(previous["backup"]).exists():
        record_backup = previous["backup"]
    elif not created:
        record_backup = str(_backup(target))
        step.extra["backup"] = record_backup
    _write_text(target, after, had_bom=had_bom)
    try:
        (live_checker or _dsh_check_live)(profile, tuple(ids))
        entry = _entry(home, adapter.id)
        files = [item for item in entry.get("files", []) if item.get("path") != str(target)]
        files.append(
            {
                "path": str(target),
                "kind": "profile",
                "created": previous.get("created", created) if previous else created,
                "before_sha": before_sha,
                "after_sha": step.after_sha,
                "backup": record_backup,
                "rows": ids,
                "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
        )
        entry.update({"host": adapter.id, "installed_at": entry.get("installed_at") or time.strftime("%Y-%m-%dT%H:%M:%S"), "files": files})
        _record(home, adapter.id, entry)
    except BaseException:
        # Never leave a profile that fails to compose or an unrecorded write:
        # restore the exact bytes we read, then re-raise.
        if created:
            target.unlink(missing_ok=True)
        else:
            _write_text(target, text, had_bom=had_bom)
        raise
    return step


# -- JSON MCP config (mimo / cursor) ----------------------------------------


def _dump_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


# -- surgical JSON editing ---------------------------------------------------
# Writing a host config through json.dumps() would reflow every inline object
# the user (or the host) wrote. These helpers insert one member and leave every
# other byte alone; the result is re-parsed and compared before it is written.


def _skip_ws(text: str, index: int) -> int:
    while index < len(text) and text[index] in " \t\r\n":
        index += 1
    return index


def _scan_string(text: str, index: int) -> int:
    """index points at the opening quote; return the index after the closing one."""
    index += 1
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == '"':
            return index + 1
        index += 1
    raise EngramError("JSON 字符串没有结束（配置被截断？）")


def _skip_value(text: str, index: int) -> int:
    char = text[index]
    if char == '"':
        return _scan_string(text, index)
    if char == "{":
        return _find_object_end(text, index) + 1
    if char == "[":
        depth = 0
        while index < len(text):
            if text[index] == '"':
                index = _scan_string(text, index)
                continue
            if text[index] in "[{":
                depth += 1
            elif text[index] in "]}":
                depth -= 1
                if depth == 0:
                    return index + 1
            index += 1
        raise EngramError("JSON 数组没有结束（配置被截断？）")
    while index < len(text) and text[index] not in ",}] \t\r\n":
        index += 1
    return index


def _find_object_end(text: str, index: int) -> int:
    """index points at '{'; return the index of the matching '}'."""
    depth = 0
    while index < len(text):
        char = text[index]
        if char == '"':
            index = _scan_string(text, index)
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    raise EngramError("JSON 对象没有结束（配置被截断？）")


def _root_span(text: str) -> tuple[int, int]:
    index = _skip_ws(text, 0)
    if index >= len(text) or text[index] != "{":
        raise EngramError("JSON 顶层不是对象")
    return index, _find_object_end(text, index)


def _object_members(text: str, open_brace: int, close_brace: int) -> dict[str, tuple[int, int]]:
    """Map member name -> (value_start, value_end) for one object."""
    members: dict[str, tuple[int, int]] = {}
    index = _skip_ws(text, open_brace + 1)
    while index < close_brace:
        if text[index] != '"':
            raise EngramError("JSON 成员解析失败")
        key_end = _scan_string(text, index)
        name = json.loads(text[index:key_end])
        index = _skip_ws(text, key_end)
        if index >= len(text) or text[index] != ":":
            raise EngramError("JSON 成员缺少冒号")
        value_start = _skip_ws(text, index + 1)
        value_end = _skip_value(text, value_start)
        members[name] = (value_start, value_end)
        index = _skip_ws(text, value_end)
        if index < close_brace and text[index] == ",":
            index = _skip_ws(text, index + 1)
            continue
        break
    return members


def _container_span(text: str, key: str) -> tuple[int, int] | None:
    """(open, close) of the top-level object member `key`, or None if absent."""
    open_root, close_root = _root_span(text)
    members = _object_members(text, open_root, close_root)
    if key not in members:
        return None
    start, end = members[key]
    if text[start] != "{":
        raise EngramError(f"{key} 不是对象，拒绝改写")
    return start, end - 1  # value_end is exclusive


def _append_object_member(
    text: str, open_brace: int, close_brace: int, name: str, value: Any
) -> str:
    inner = text[open_brace + 1 : close_brace]
    member = json.dumps(name, ensure_ascii=False) + ": " + json.dumps(value, ensure_ascii=False)
    if not inner.strip():
        return text[: open_brace + 1] + member + text[close_brace:]
    import re

    match = re.search(r"\n([ \t]+)\"", inner)
    indent = match.group(1) if match else "  "
    whitespace = re.search(r"\s*$", text[:close_brace])
    cut = whitespace.start() if whitespace else close_brace
    return text[:cut] + ",\n" + indent + member + text[cut:]


def _json_upsert_member(text: str, container: str, name: str, value: Any) -> str:
    """Insert or replace one member inside a top-level object member.

    Replacing matters: appending a second `"engram": ...` produces duplicate
    keys, and json.loads() silently keeps the last one (so the before/after
    comparison would not notice).
    """
    span = _container_span(text, container)
    if span is None:
        open_root, close_root = _root_span(text)
        return _append_object_member(text, open_root, close_root, container, {name: value})
    open_brace, close_brace = span
    members = _object_members(text, open_brace, close_brace)
    if name in members:
        start, end = members[name]
        return text[:start] + json.dumps(value, ensure_ascii=False) + text[end:]
    return _append_object_member(text, open_brace, close_brace, name, value)


def install_mcp_json(
    home: Path,
    adapter: hosts.HostAdapter,
    *,
    project: str | Path | None = None,
    python: str | None = None,
    repo: str | Path | None = None,
    dry_run: bool = False,
) -> Step:
    if adapter.mcp is None or adapter.mcp.fmt not in ("json", "jsonc") or adapter.mcp.path is None:
        raise EngramError(f"{adapter.id} 不支持 JSON MCP 配置")
    python = python or sys.executable
    repo = repo or Path(__file__).resolve().parents[1]
    target = hosts.expand(adapter.mcp.path, project=project)
    previous = _existing_file_entry(home, adapter, target)
    created = not target.exists()
    text, had_bom = ("", False) if created else _read_text(target)
    try:
        data = json.loads(text) if text.strip() else {}
    except ValueError as exc:
        hint = ""
        if adapter.mcp.fmt == "jsonc":
            hint = "\n文件里可能有注释/尾逗号：用宿主自己的 `mimo mcp add` 添加，或手工加入条目。"
        raise EngramError(f"{target} 不是合法 JSON：{exc}{hint}") from exc
    if not isinstance(data, dict):
        raise EngramError(f"{target} 顶层必须是对象")
    container = data.get(adapter.mcp.key)
    if container is None:
        container = {}
    if not isinstance(container, dict):
        raise EngramError(f"{target} 的 {adapter.mcp.key} 不是对象，拒绝改写")
    entry_value = hosts.mcp_entry(adapter, python, repo, home)
    already = container.get(hosts.MCP_SERVER_NAME) == entry_value

    expected = json.loads(text) if text.strip() else {}
    expected.setdefault(adapter.mcp.key, {})[hosts.MCP_SERVER_NAME] = entry_value
    if created or not text.strip():
        after = _dump_json(expected)
    else:
        after = _json_upsert_member(text, adapter.mcp.key, hosts.MCP_SERVER_NAME, entry_value)
        after = after.rstrip("\n") + "\n" if text.endswith("\n") else after.rstrip("\n")
    try:
        parsed = json.loads(after)
    except ValueError as exc:
        raise EngramError(f"生成的 JSON 不合法，已放弃写入：{exc}") from exc
    if parsed != expected:
        raise EngramError(f"写入 {target} 前后结构不一致，已放弃写入")
    if already:
        return Step("mcp", "already", str(target), "MCP 条目已存在且内容一致")
    before_sha = previous.get("before_sha") if previous and not created else None
    before_sha = before_sha or _sha(text)
    step = Step(
        "mcp",
        "planned" if dry_run else "applied",
        str(target),
        ("新建 " if created else "写入 ") + f"{adapter.mcp.key}.{hosts.MCP_SERVER_NAME}",
        before_sha,
        _sha(after),
    )
    if dry_run:
        return step
    if created and target.exists():
        raise EngramError(f"{target} 刚刚被创建了，重跑一次 install 以合并，不会覆盖它")
    if target.parent and not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
    record_backup = None
    if previous and previous.get("backup") and Path(previous["backup"]).exists():
        record_backup = previous["backup"]
    elif not created:
        record_backup = str(_backup(target))
        step.extra["backup"] = record_backup
    _write_text(target, after, had_bom=had_bom)
    try:
        entry = _entry(home, adapter.id)
        files = [item for item in entry.get("files", []) if item.get("path") != str(target)]
        files.append(
            {
                "path": str(target),
                "kind": "mcp-json",
                "key": adapter.mcp.key,
                "created": previous.get("created", created) if previous else created,
                "before_sha": before_sha,
                "after_sha": step.after_sha,
                "backup": record_backup,
                "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
        )
        entry.update({"host": adapter.id, "installed_at": entry.get("installed_at") or time.strftime("%Y-%m-%dT%H:%M:%S"), "files": files})
        _record(home, adapter.id, entry)
    except BaseException:
        if created:
            target.unlink(missing_ok=True)
        else:
            _write_text(target, text, had_bom=had_bom)
        raise
    return step


# -- uninstall: profile + JSON ----------------------------------------------


def _restore_candidate(candidate: str, before_sha: str | None) -> str | None:
    """Try the separator variants splice() can introduce; None if nothing matches."""
    if before_sha is None:
        return None
    for variant in (
        candidate,
        candidate[:-1] if candidate.endswith("\n") else candidate,
        candidate.rstrip("\r\n"),
        candidate.rstrip("\r\n") + "\n",
        candidate.rstrip("\r\n") + "\r\n",
    ):
        if _sha(variant) == before_sha:
            return variant
    return None


def uninstall_profile(
    home: Path, adapter: hosts.HostAdapter, entry: dict[str, Any], *, dry_run: bool = False, force: bool = False
) -> Step:
    target = Path(entry["path"])
    if not target.exists():
        return Step("profile", "skipped", str(target), "文件已不存在")
    text, had_bom = _read_text(target)
    if entry.get("created"):
        if _sha(text) != entry.get("after_sha") and not force:
            raise EngramError(
                f"{target} 是安装时创建的文件，但现在被改过；直接删除会吞掉这些改动。\n"
                "确认要删除就加 --force。"
            )
        step = Step("profile", "planned" if dry_run else "removed", str(target), "删除安装时创建的配置")
        if not dry_run:
            target.unlink()
        return step
    edited = _sha(text) != entry.get("after_sha")
    if edited and not force:
        raise EngramError(
            f"{target} 在安装后被改过，拒绝卸载（会吞掉你的编辑）。\n"
            "确认要移除 Engram 的受管块，加 --force（会还原安装前备份）。"
        )
    if edited:
        backup = entry.get("backup")
        if not backup or not Path(backup).exists():
            raise EngramError("文件被改过且没有可用备份：请手工删除 engram 受管块。")
        step = Step("profile", "planned" if dry_run else "removed", str(target), "文件被改过：还原安装前备份")
        if not dry_run:
            target.write_bytes(Path(backup).read_bytes())
        return step

    start = text.find(PROFILE_BEGIN)
    stop = text.find(PROFILE_END, start) if start >= 0 else -1
    if start < 0 or stop < 0:
        raise EngramError(f"{target} 里找不到完整的 engram 受管块，拒绝猜测删除")
    stop += len(PROFILE_END)
    if text.startswith("\r\n", stop):
        stop += 2
    elif text.startswith("\n", stop):
        stop += 1
    candidate = text[:start] + text[stop:]
    restored = _restore_candidate(candidate, entry.get("before_sha"))
    if restored is None:
        if force and entry.get("backup") and Path(entry["backup"]).exists():
            restored = Path(entry["backup"]).read_text(encoding="utf-8-sig")
        else:
            raise EngramError(f"无法把 {target} 逐字节恢复到安装前；用 --force 还原备份或手工删除受管块")
    step = Step("profile", "planned" if dry_run else "removed", str(target), "移除受管块")
    if not dry_run:
        _write_text(target, restored, had_bom=had_bom)
    return step


def uninstall_mcp_json(
    home: Path, adapter: hosts.HostAdapter, entry: dict[str, Any], *, dry_run: bool = False, force: bool = False
) -> Step:
    target = Path(entry["path"])
    if not target.exists():
        return Step("mcp", "skipped", str(target), "文件已不存在")
    if entry.get("created"):
        text, _ = _read_text(target)
        if _sha(text) != entry.get("after_sha") and not force:
            raise EngramError(
                f"{target} 是安装时创建的文件，但现在被改过；直接删除会吞掉这些改动。\n"
                "确认要删除就加 --force。"
            )
        step = Step("mcp", "planned" if dry_run else "removed", str(target), "删除安装时创建的 MCP 配置")
        if not dry_run:
            target.unlink()
        return step
    backup = entry.get("backup")
    if not backup or not Path(backup).exists():
        raise EngramError(
            f"{target} 没有安装前备份，无法逐字节恢复；请手工移除 {adapter.mcp.key if adapter.mcp else 'engram'} 条目。"
        )
    original = Path(backup).read_text(encoding="utf-8-sig")
    if _sha(original) != entry.get("before_sha") and not force:
        raise EngramError(f"备份 {backup} 与安装记录不一致，拒绝恢复；确认后加 --force。")
    step = Step("mcp", "planned" if dry_run else "removed", str(target), "还原安装前配置")
    if not dry_run:
        target.write_bytes(Path(backup).read_bytes())
    return step


# -- hook link (DSH) ---------------------------------------------------------


def _lexists(path: Path) -> bool:
    import os

    return os.path.lexists(path)


def install_hook_link(
    home: Path,
    adapter: hosts.HostAdapter,
    *,
    repo: str | Path,
    dry_run: bool = False,
) -> Step:
    """Expose adapters/dsh as <profile>/engram-hook without copying it.

    A junction keeps one source of truth: editing the adapter updates the
    running host on the next reload.
    """
    if adapter.mcp is None or adapter.mcp.path is None:
        raise EngramError(f"{adapter.id} 没有 profile 路径")
    patch = hosts.expand(adapter.mcp.path)
    link = patch.parent / "engram-hook"
    target = Path(repo).resolve() / "adapters" / "dsh"
    if not (target / "index.js").exists():
        raise EngramError(f"找不到 hook 适配器：{target / 'index.js'}")
    if _lexists(link):
        try:
            resolved = link.resolve()
        except OSError:
            resolved = link
        if resolved == target:
            return Step("hook-link", "already", str(link), f"已指向 {target}")
        raise EngramError(f"{link} 已存在且不是 Engram 的 hook（指向 {resolved}），拒绝覆盖")
    step = Step("hook-link", "planned" if dry_run else "applied", str(link), f"→ {target}")
    if dry_run:
        return step
    if not link.parent.exists():
        link.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        import subprocess

        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            raise EngramError(f"创建 junction 失败：{(proc.stderr or proc.stdout).strip()}")
    else:
        link.symlink_to(target, target_is_directory=True)
    entry = _entry(home, adapter.id)
    files = [item for item in entry.get("files", []) if item.get("path") != str(link)]
    files.append(
        {
            "path": str(link),
            "kind": "hook-link",
            "target": str(target),
            "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
    )
    entry.update({"host": adapter.id, "installed_at": entry.get("installed_at") or time.strftime("%Y-%m-%dT%H:%M:%S"), "files": files})
    _record(home, adapter.id, entry)
    return step


def uninstall_hook_link(
    home: Path, adapter: hosts.HostAdapter, entry: dict[str, Any], *, dry_run: bool = False, force: bool = False
) -> Step:
    link = Path(entry["path"])
    if not _lexists(link):
        return Step("hook-link", "skipped", str(link), "链接已不存在")
    try:
        resolved = link.resolve()
    except OSError:
        resolved = link
    if resolved != Path(entry["target"]).resolve() and not force:
        raise EngramError(f"{link} 现在指向 {resolved}，不是 Engram 的 hook；确认后加 --force。")
    step = Step("hook-link", "planned" if dry_run else "removed", str(link), "移除 junction（不删目标）")
    if not dry_run:
        import os
        import stat

        if link.is_symlink():
            link.unlink()  # POSIX symlink
        elif sys.platform == "win32" and (
            os.lstat(link).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            os.rmdir(link)  # a junction itself, not its target
        else:
            raise EngramError(f"{link} 不是链接/ junction，拒绝删除（怕删掉真实目录）")
    return step


# -- doctor ------------------------------------------------------------------


@dataclass
class Check:
    id: str
    status: str  # ok | warn | fail | skip
    detail: str

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "status": self.status, "detail": self.detail}


def probe_mcp(python: str, repo: str | Path, home: str | Path, *, timeout: int = 25) -> dict[str, Any]:
    """Speak just enough MCP to prove the configured command really starts."""
    import subprocess

    argv = hosts.mcp_argv(python, repo, home)
    payload = "\n".join(
        [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {},
                        "clientInfo": {"name": "engram-doctor", "version": "1"},
                    },
                }
            ),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
        ]
    ) + "\n"
    proc = subprocess.run(
        argv,
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if message.get("id") != 2:
            continue
        tools = (message.get("result") or {}).get("tools") or []
        return {"ok": True, "tools": [tool.get("name") for tool in tools]}
    return {"ok": False, "tools": [], "error": (proc.stderr or proc.stdout or "")[-400:]}


def _config_mentions(text: str, *paths: Path) -> bool:
    """True when a config still points at this repo/home.

    JSON escapes backslashes once for the string, and the bootstrap command
    already contains them doubled, so check up to two escape layers.
    """
    for path in paths:
        plain = str(path)
        for form in (plain, plain.replace("\\", "\\\\"), plain.replace("\\", "\\\\\\\\")):
            if form in text:
                return True
    return False


def _inject_check(home: str | Path) -> Check:
    """Did the hook actually inject memory recently?

    The hook is best-effort and silent by design, so the only evidence is the
    audit rows it writes. This opens the database with a read-only URI and never
    through `Store`: a doctor run must not create a missing DB or touch WAL.
    """
    db = (Path(home).expanduser() / "engram.db").resolve()
    if not db.exists():
        return Check("inject", "skip", "还没有召回记录（engram.db 不存在）")
    try:
        connection = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
    except sqlite3.Error as exc:
        return Check("inject", "warn", f"读不到召回记录：{exc}")
    try:
        rows = connection.execute(
            "select ts, detail from access_log where kind='recall' "
            "order by id desc limit 500"
        ).fetchall()
    except sqlite3.Error as exc:
        return Check("inject", "warn", f"读不到召回记录：{exc}")
    finally:
        connection.close()
    if not rows:
        return Check("inject", "warn", "还没有召回记录")
    sources: dict[str, int] = {}
    latest_ts = ""
    for ts, detail in rows:
        # ISO timestamps sort lexically; insertion order can differ when rows
        # are backfilled, so "most recent" means the max timestamp we saw.
        latest_ts = max(latest_ts, str(ts or ""))
        try:
            payload = json.loads(detail or "{}")
        except (TypeError, ValueError):
            payload = {}
        source = str(payload.get("source") or "unknown") if isinstance(payload, dict) else "unknown"
        sources[source] = sources.get(source, 0) + 1
    hooks = sources.get("hook", 0)
    if hooks:
        return Check("inject", "ok", f"hook 注入 {hooks} 次（最近 {latest_ts}）")
    seen = ", ".join(f"{name}: {count}" for name, count in sorted(sources.items()))
    return Check(
        "inject",
        "warn",
        f"最近 {len(rows)} 次召回都不是 hook 注入（{seen}）："
        "可能是宿主仍在运行旧版 hook（改 hook 的 JS 后需重启 DSH）、"
        "召回超时/失败，或 hook 未被调用；也检查 doctor 的 hook/mcp 项",
    )


def _dangling_evidence_check(home: Path) -> Check:
    """Report evidence rows whose episode file is gone (read-only).

    These rows are not broken history: they were written while the episode
    existed, they are the only surviving copy, and `provenance` counts them at
    lost weight (1.5) instead of rejecting the proposals that cite them.
    """
    db = Path(home) / "engram.db"
    if not db.exists():
        return Check("evidence", "skip", "还没有数据库")
    from . import episode as episode_module
    from .config import resolve_paths

    store = episode_module.EpisodeStore(resolve_paths(Path(home)))
    try:
        conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            rows = conn.execute(
                "SELECT DISTINCT episode_id FROM node_evidence ORDER BY episode_id"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return Check("evidence", "fail", f"读不了证据表：{exc}")
    missing = [str(row[0]) for row in rows if not store.exists(str(row[0]))]
    if not missing:
        return Check("evidence", "ok", f"{len(rows)} 个 episode 引用都能回源")
    head = "、".join(missing[:3])
    more = f" 等 {len(missing)} 个" if len(missing) > 3 else ""
    return Check(
        "evidence",
        "warn",
        f"{len(missing)} 条证据的 episode 已丢失：{head}{more}"
        "（按丢失来源计入：权重 1.5，不参与逐字回源，也不会被复核拒绝）",
    )


def doctor(
    home: Path,
    host: str,
    *,
    deep: bool = False,
    python: str | None = None,
    repo: str | Path | None = None,
    probe=probe_mcp,
    adapter: hosts.HostAdapter | None = None,
) -> list[Check]:
    adapter = adapter or hosts.get(host)
    python = python or sys.executable
    repo = Path(repo or Path(__file__).resolve().parents[1])
    checks: list[Check] = []

    info = hosts.detect(adapter)
    if info["detected"]:
        checks.append(Check("host", "ok", f"检测到 {adapter.label}（CLI {'在' if info['cli'] else '不在'}）"))
    elif info["cli"]:
        checks.append(Check("host", "warn", "只有 CLI，没有配置文件；安装后会创建"))
    else:
        checks.append(Check("host", "fail", "本机没有这个宿主的痕迹"))

    try:
        state = load_state(home)
        entry = state["hosts"].get(host) or {}
        checks.append(Check("state", "ok" if entry else "skip", f"{len(entry.get('files', []))} 个受管文件"))
    except EngramError as exc:
        entry = {}
        checks.append(Check("state", "fail", str(exc)))

    files = entry.get("files", [])
    md_items = [item for item in files if item.get("kind") == "markdown"]
    if not md_items:
        checks.append(Check("md", "skip", "未安装协议块"))
    for item in md_items:
        path = Path(item["path"])
        if not path.exists():
            checks.append(Check("md", "fail", f"文件不见了：{path}"))
            continue
        text, _ = _read_text(path)
        begin = publish._markers(adapter.id, hosts.PROTOCOL_TAG)[0]
        if begin not in text:
            checks.append(Check("md", "fail", f"协议块被删掉了：{path}"))
        elif _sha(text) != item.get("after_sha"):
            checks.append(Check("md", "warn", f"文件在安装后被改过：{path}"))
        else:
            checks.append(Check("md", "ok", f"协议块完好：{path}"))

    profile_items = [item for item in files if item.get("kind") == "profile"]
    json_items = [item for item in files if item.get("kind") == "mcp-json"]
    if not profile_items and not json_items:
        checks.append(Check("mcp", "skip", "未安装 MCP 配置"))
    for item in profile_items + json_items:
        path = Path(item["path"])
        if not path.exists():
            checks.append(Check("mcp", "fail", f"配置不见了：{path}"))
            continue
        text, _ = _read_text(path)
        wanted = item.get("rows") or [hosts.MCP_SERVER_NAME]
        missing = [name for name in wanted if name not in text]
        if missing:
            checks.append(Check("mcp", "fail", f"{path.name} 里缺：{', '.join(missing)}"))
        elif not _config_mentions(text, repo, home):
            checks.append(Check("mcp", "warn", "配置里没有当前仓库/数据目录路径（仓库挪过？）"))
        else:
            checks.append(Check("mcp", "ok", f"MCP 条目存在：{path.name}"))
        if item.get("rows") and "engram-hook" in item["rows"]:
            link = Path(item["path"]).parent / "engram-hook"
            try:
                resolved = link.resolve()
            except OSError:
                resolved = link
            if link.exists() and (resolved / "index.js").exists():
                checks.append(Check("hook", "ok", f"hook 挂载：{link} → {resolved}"))
            else:
                checks.append(Check("hook", "fail", f"hook 目录不存在或不是链接：{link}"))

    # Only a host with an installed hook can inject; without one, "no recall
    # rows from hook" is expected, not a warning.
    if any(item.get("kind") == "hook-link" for item in files):
        checks.append(_inject_check(home))

    checks.append(_dangling_evidence_check(home))

    if deep:
        result = probe(python, repo, home)
        if result.get("ok"):
            checks.append(Check("deep", "ok", f"MCP 握手成功，工具：{', '.join(result['tools']) or '无'}"))
        else:
            checks.append(Check("deep", "fail", f"MCP 握手失败：{result.get('error', '')}"))
    return checks


# -- orchestration -----------------------------------------------------------


def _drop_file_record(home: Path, host: str, path: str) -> None:
    state = load_state(home)
    record = state["hosts"].get(host)
    if not record:
        return
    record["files"] = [item for item in record.get("files", []) if item.get("path") != path]
    if record["files"]:
        state["hosts"][host] = record
    else:
        state["hosts"].pop(host, None)
    save_state(home, state)


def _install_dsh_side(
    home: Path,
    adapter: hosts.HostAdapter,
    *,
    python: str | None,
    repo: str | Path | None,
    include_mcp: bool,
    hook: bool,
    capture: bool,
    dry_run: bool,
    checker,
    live_checker,
) -> list[Step]:
    """Junction first (the row points at it), then the profile block.

    If the profile step fails, the junction created by this call is removed so
    a failed install leaves nothing dangling.
    """
    resolved_repo = Path(repo or Path(__file__).resolve().parents[1]).resolve()
    steps: list[Step] = []
    link_step: Step | None = None
    if hook and adapter.hook:
        link_step = install_hook_link(home, adapter, repo=resolved_repo, dry_run=dry_run)
        steps.append(link_step)
    try:
        steps.append(
            install_profile(
                home,
                adapter,
                python=python,
                repo=resolved_repo,
                include_mcp=include_mcp,
                hook=hook,
                capture=capture,
                dry_run=dry_run,
                checker=checker,
                live_checker=live_checker,
            )
        )
    except BaseException:
        if link_step is not None and link_step.status == "applied":
            try:
                uninstall_hook_link(
                    home,
                    adapter,
                    {"path": link_step.target, "target": str(resolved_repo / "adapters" / "dsh")},
                )
            except Exception:
                pass
            _drop_file_record(home, adapter.id, link_step.target)
        raise
    return steps


def install(
    home: Path,
    host: str,
    *,
    project: str | Path | None = None,
    md: bool = True,
    mcp: bool = True,
    hook: bool = False,
    capture: bool = True,
    dry_run: bool = False,
    accept_experimental: bool = False,
    force: bool = False,
    python: str | None = None,
    repo: str | Path | None = None,
    checker=None,
    live_checker=None,
) -> list[Step]:
    adapter = hosts.get(host)
    if adapter.maturity == "unsupported":
        raise EngramError(f"{adapter.id} 暂不支持接入：{adapter.note}")
    if adapter.maturity == "experimental" and not accept_experimental:
        raise EngramError(
            f"{adapter.id} 是实验性宿主：本机未检测到运行时，写入未经证实。\n"
            "确认要继续就加 --accept-experimental。"
        )
    if not force and not hosts.detect(adapter)["detected"]:
        raise EngramError(
            f"本机没有检测到 {adapter.label}（配置目录和 CLI 都没有）。\n"
            "预配置一个还没装的宿主请加 --force。"
        )
    if project is None and (
        (adapter.md and adapter.md.scope == "project") or (adapter.mcp and adapter.mcp.scope == "project")
    ):
        raise EngramError(f"{adapter.id} 的规则/MCP 配置是项目级：请用 --project 指定仓库目录")

    steps: list[Step] = []
    if md and adapter.md is not None:
        steps.append(
            install_markdown(home, adapter, project=project, dry_run=dry_run, hook_enabled=hook)
        )
    if mcp and adapter.mcp is not None:
        if adapter.mcp.fmt == "yaml":
            steps.extend(
                _install_dsh_side(
                    home,
                    adapter,
                    python=python,
                    repo=repo,
                    include_mcp=True,
                    hook=hook,
                    capture=capture,
                    dry_run=dry_run,
                    checker=checker,
                    live_checker=live_checker,
                )
            )
        elif adapter.mcp.writable:
            steps.append(
                install_mcp_json(
                    home, adapter, project=project, python=python, repo=repo, dry_run=dry_run
                )
            )
        else:
            guidance = hosts.mcp_guidance(
                adapter,
                python or sys.executable,
                repo or Path(__file__).resolve().parents[1],
                home,
            )
            steps.append(Step("mcp", "skipped", str(adapter.mcp.path or ""), guidance))
    elif hook and adapter.hook:
        # Hook-only install still needs the profile row (and its junction).
        steps.extend(
            _install_dsh_side(
                home,
                adapter,
                python=python,
                repo=repo,
                include_mcp=False,
                hook=True,
                capture=capture,
                dry_run=dry_run,
                checker=checker,
                live_checker=live_checker,
            )
        )
    if hook and not adapter.hook:
        steps.append(Step("hook", "skipped", "", f"{adapter.id} 没有动态 hook 通道（只有静态规则）"))
    return steps


def uninstall(
    home: Path, host: str, *, dry_run: bool = False, force: bool = False
) -> list[Step]:
    adapter = hosts.get(host)
    entry = _entry(home, host)
    files = entry.get("files", [])
    if not files:
        return [Step("md", "skipped", "", "没有安装记录，什么都没做")]
    steps: list[Step] = []
    handled: set[str] = set()
    for item in files:
        kind = item.get("kind")
        if kind == "markdown":
            steps.append(uninstall_markdown(home, adapter, item, dry_run=dry_run, force=force))
        elif kind == "profile":
            steps.append(uninstall_profile(home, adapter, item, dry_run=dry_run, force=force))
        elif kind == "mcp-json":
            steps.append(uninstall_mcp_json(home, adapter, item, dry_run=dry_run, force=force))
        elif kind == "hook-link":
            steps.append(uninstall_hook_link(home, adapter, item, dry_run=dry_run, force=force))
        else:
            continue
        handled.add(str(item.get("path")))
    if not dry_run:
        state = load_state(home)
        record = state["hosts"].get(host, {})
        record["files"] = [
            item for item in record.get("files", []) if str(item.get("path")) not in handled
        ]
        if record.get("files"):
            state["hosts"][host] = record
        else:
            state["hosts"].pop(host, None)
        save_state(home, state)
    return steps
