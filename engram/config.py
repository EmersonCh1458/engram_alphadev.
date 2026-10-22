"""Path resolution, host detection and the small on-disk config file.

Everything here is lazy: importing the module touches neither the filesystem
nor the environment. `resolve_paths()` only computes paths; directories are
created by whoever actually writes (db / episode store / config save).
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .model import EngramError, HOSTS, validate_host

HOME_ENV = "ENGRAM_HOME"
SESSION_ENV = "DSH_SESSION_ID"

# Host fingerprints, checked in order. Only environment variables are used:
# the mere existence of ~/.claude on a Windows box does not mean that
# claude-code is the host running this process.
HOST_SIGNALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("dsh", ("DSH_HOME", "DSH_SESSION_ID", "DSH_PROFILE")),
    ("claude-code", ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")),
    ("codex", ("CODEX_SANDBOX", "CODEX_HOME")),
    ("cursor", ("CURSOR_TRACE_ID", "CURSOR_AGENT")),
    ("gemini-cli", ("GEMINI_CLI", "GEMINI_CLI_ENTRYPOINT")),
    ("mimo", ("MIMO_SESSION_ID", "MIMO_HOME")),
    ("hermes", ("HERMES_HOME", "HERMES_SESSION_ID")),
)


@dataclass(frozen=True)
class EngramPaths:
    home: Path

    @property
    def db(self) -> Path:
        return self.home / "engram.db"

    @property
    def episodes(self) -> Path:
        return self.home / "episodes"

    @property
    def config_file(self) -> Path:
        return self.home / "config.json"


def default_home() -> Path:
    override = os.environ.get(HOME_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".engram"


def resolve_paths(home: str | Path | None = None) -> EngramPaths:
    if home is not None:
        return EngramPaths(Path(home).expanduser().absolute())
    return EngramPaths(default_home().expanduser().absolute())


def detect_host() -> str | None:
    """Return the host name or None. Never guesses from installed tool dirs."""
    for host, names in HOST_SIGNALS:
        for name in names:
            if os.environ.get(name, "").strip():
                return host
    return None


def detect_project(cwd: str | Path | None = None) -> str:
    start = Path(cwd).absolute() if cwd is not None else Path.cwd().absolute()
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate.name
    return start.name


def replace_with_retry(src: Path, dst: Path, attempts: int = 5) -> None:
    """os.replace with a short retry: Windows raises EPERM when a reader
    (antivirus, editor, another process) still holds the destination open."""
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write bytes through a unique temp file, then replace atomically.

    A unique temp name keeps two concurrent writers from truncating each
    other's staging file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
        replace_with_retry(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def atomic_write_text(path: Path, text: str) -> None:
    """Write UTF-8 text in a way that never leaves a half file on Windows."""
    atomic_write_bytes(path, text.encode("utf-8"))


def load_config(paths: EngramPaths) -> dict[str, Any]:
    if not paths.config_file.exists():
        return {}
    try:
        data = json.loads(paths.config_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EngramError(f"读取配置失败 {paths.config_file}: {exc}") from exc
    if not isinstance(data, dict):
        raise EngramError(f"配置格式错误 {paths.config_file}: 顶层必须是对象")
    return data


def save_config(paths: EngramPaths, data: dict[str, Any]) -> None:
    atomic_write_text(paths.config_file, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def host_for_command(paths: EngramPaths, explicit: str | None) -> str:
    """Explicit --host wins; otherwise config; otherwise env detection."""
    if explicit:
        validate_host(explicit)
        return explicit
    configured = load_config(paths).get("host")
    if configured:
        validate_host(str(configured))
        return str(configured)
    detected = detect_host()
    if detected:
        validate_host(detected)
        return detected
    raise EngramError(
        "未探测到宿主，请用 --host 指定：" + "|".join(HOSTS)
    )
