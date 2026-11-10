"""Local HTTP console for Engram (stdlib only, loopback only).

`python -m engram serve` starts a small read/write console over the same
SQLite store the CLI uses. Three rules keep it honest:

1. **No second owner.** Every endpoint calls the existing module functions
   (`recall`, `sleep`, `pool`, `flow`, `persona`, `publish`, `forget`); the
   server only does routing, validation and JSON shaping.
2. **Injection preview is the real text.** `/api/recall` returns the payload
   from `recall.recall()`, so the UI can render exactly what would be injected
   instead of re-assembling it.
3. **Loopback + token.** The socket binds 127.0.0.1; every write needs the
   per-process token printed at startup and a same-origin Host/Origin pair.
   Reads are safe without the token because the browser's same-origin policy
   keeps other pages from reading the response.

Nothing here is a daemon: the process exits when Ctrl+C is pressed, and every
request opens a short-lived `Store` so a long sleep run cannot hold a lock.
"""

from __future__ import annotations

import html as html_module
import json
import mimetypes
import os
import queue
import re
import secrets
import sqlite3
import sys
import threading
import time
import traceback
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__
from . import flow as flowmod
from . import forget, hosts, model, models as models_mod, persona, pool, publish, recall, sleep
from . import settings as settings_mod
from .config import EngramPaths, atomic_write_text, resolve_paths
from .model import EngramError
from .store import Store

API_VERSION = "1"

WEB_DIR = Path(__file__).resolve().parent / "web"
CANVAS_DIR = Path(__file__).resolve().parent.parent / "p3b" / "canvas"
TOKEN_HEADER = "X-Engram-Token"
MAX_BODY_BYTES = 2 * 1024 * 1024
MAX_EPISODE_BYTES = 160 * 1024
MAX_EPISODE_LINES = 400

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


_QUERY_RE = re.compile(r"\?[^\s\"]*")


def _status_code(args: tuple[Any, ...]) -> int | None:
    """Extract the HTTP status from BaseHTTPRequestHandler log arguments."""

    candidates: list[Any] = []
    if len(args) >= 2:
        candidates.append(args[1])
    if args:
        candidates.append(args[0])
    candidates.extend(args)
    for value in candidates:
        if isinstance(value, bool):
            continue
        if isinstance(value, int) and 100 <= value <= 599:
            return value
        if isinstance(value, str) and value.isdigit() and len(value) == 3:
            return int(value)
    return None


def _redact_query(line: str) -> str:
    """Drop the query string from a request line before writing a log line."""

    return _QUERY_RE.sub("?<redacted>", line)


class HttpProblem(Exception):
    """A request the server refuses with a specific status."""

    def __init__(self, status: int, message: str, code: str = "") -> None:
        super().__init__(message)
        self.status = int(status)
        self.message = message
        self.code = code


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, str]
    body: Any
    store: Store
    params: dict[str, str]
    read_only: bool = False
    server: Any = None

    def publish(self, event: dict[str, Any]) -> None:
        if self.server is not None:
            self.server.publish(event)


def _text(value: Any, name: str, *, required: bool = False) -> str:
    if value is None:
        if required:
            raise HttpProblem(400, f"缺少参数 {name}", "missing_parameter")
        return ""
    if not isinstance(value, str):
        raise HttpProblem(400, f"参数 {name} 必须是字符串", "bad_parameter")
    value = value.strip()
    if required and not value:
        raise HttpProblem(400, f"参数 {name} 不能为空", "bad_parameter")
    return value


def _int(value: Any, name: str, default: int, *, low: int, high: int) -> int:
    if value is None or value == "":
        return default
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise HttpProblem(400, f"参数 {name} 必须是整数", "bad_parameter") from exc
    return max(low, min(number, high))


def _bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


_SETTINGS_CACHE: dict[tuple[str, int, int], dict[str, Any]] = {}
_SETTINGS_CACHE_LOCK = threading.Lock()


def _settings_cached(home: str | Path) -> dict[str, Any] | None:
    """Stored settings, re-read only when settings.json changes.

    Every request asks for the effective read-only flag; parsing the document
    each time would put file work on the write path. The cache key is
    (path, mtime, size), so an external edit is seen without a restart.
    """
    path = settings_mod.settings_path(home)
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    with _SETTINGS_CACHE_LOCK:
        cached = _SETTINGS_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        data = settings_mod.load(home)
    except EngramError:
        # A corrupt settings file keeps the default (writes allowed) so the
        # console stays usable for the save that repairs it.
        return None
    with _SETTINGS_CACHE_LOCK:
        if len(_SETTINGS_CACHE) > 8:
            _SETTINGS_CACHE.clear()
        _SETTINGS_CACHE[key] = data
    return data


def effective_read_only(server: "ConsoleServer") -> bool:
    """`--read-only` is a hard override; `advanced.read_only` applies live."""
    if server.read_only:
        return True
    data = _settings_cached(server.paths.home)
    return bool((data or {}).get("advanced", {}).get("read_only"))


def _slim_node(node: dict[str, Any]) -> dict[str, Any]:
    """List rows stay small: the body is only sent by the detail endpoint."""
    return {
        "id": node.get("id"),
        "type": node.get("type"),
        "status": node.get("status"),
        "title": node.get("title"),
        "host": node.get("host"),
        "project": node.get("project"),
        "scope": node.get("scope"),
        "created_at": node.get("created_at"),
        "updated_at": node.get("updated_at"),
    }


def _matches_filters(
    node: dict[str, Any],
    *,
    node_type: str,
    status: str,
    host: str = "",
    project: str = "",
) -> bool:
    if node_type and node.get("type") != node_type:
        return False
    if status and node.get("status") != status:
        return False
    if host and node.get("host") != host:
        return False
    if project and node.get("project") != project:
        return False
    return True


# -- endpoint implementations ------------------------------------------------
# Each returns plain JSON-able data. Business rules stay in their own modules.


def ep_health(req: Request) -> dict[str, Any]:
    store = req.store
    stats = store.stats()
    db_bytes = 0
    for suffix in ("", "-wal"):
        candidate = Path(str(store.paths.db) + suffix)
        if candidate.exists():
            db_bytes += candidate.stat().st_size
    return {
        "ok": True,
        "version": __version__,
        "api_version": API_VERSION,
        "stats": stats,
        "db_bytes": db_bytes,
        "read_only": req.read_only,
    }


def ep_overview(req: Request) -> dict[str, Any]:
    store = req.store
    stats = store.stats()
    facets = store.facets()
    runs = sleep.list_runs(store, limit=1)
    last_run = sleep.show_run(store, runs[0]["id"]) if runs else None
    proposals = sleep.list_proposals(store, limit=200)
    pending = [p for p in proposals if p.get("status") == "accepted"]
    pool_rows = pool.list_entries(store, limit=200)
    pending_pool = [row for row in pool_rows if row.get("state") == "pending"]
    personas = store.list_nodes(node_type="persona", limit=50)
    persona_rows = []
    for item in personas:
        try:
            state = persona.resolve(store, str(item.get("host") or ""))
            persona_rows.append(
                {
                    "id": item["id"],
                    "host": item.get("host"),
                    "mode": state.mode,
                    "version": state.version,
                    "has_overlay": bool(state.overlay),
                    "status": item.get("status"),
                }
            )
        except EngramError as exc:  # a broken persona must be visible, not fatal
            # A draft persona is now the *first* state of every persona, so this
            # branch is a normal row, not an incident: carry status/mode/version
            # so the overview table never shows a blank "—" and no explanation.
            persona_rows.append(
                {
                    "id": item["id"],
                    "host": item.get("host"),
                    "mode": item.get("persona_mode") or "work",
                    "version": None,
                    "has_overlay": False,
                    "status": item.get("status"),
                    "error": str(exc),
                }
            )
    db_bytes = 0
    for suffix in ("", "-wal"):
        candidate = Path(str(store.paths.db) + suffix)
        if candidate.exists():
            db_bytes += candidate.stat().st_size
    return {
        "stats": stats,
        "facets": facets,
        "last_run": last_run,
        "pending_proposals": pending,
        "pending_proposal_count": len(pending),
        "pending_pool": pending_pool,
        "pending_pool_count": len(pending_pool),
        "personas": persona_rows,
        "db_bytes": db_bytes,
        "home": str(store.paths.home),
        "read_only": req.read_only,
    }


def ep_facets(req: Request) -> dict[str, Any]:
    """Filter values only: the memory page should not pull the whole overview."""
    return {"facets": req.store.facets()}


def ep_hosts(req: Request) -> dict[str, Any]:
    """Read-only install matrix: the browser never runs the installer."""
    from . import install as installer

    project = _text(req.query.get("project"), "project") or None
    try:
        state = installer.load_state(req.store.paths.home)
    except EngramError as exc:
        # A broken install record must not break the page; report it instead.
        state = {"hosts": {}}
        state_error = str(exc)
    else:
        state_error = None
    rows = hosts.matrix(project=project)
    for row in rows:
        record = state["hosts"].get(row["host"]) or {}
        row["installed"] = bool(record)
        row["installed_at"] = record.get("installed_at")
        row["managed"] = [
            {"kind": item.get("kind"), "path": item.get("path"), "rows": item.get("rows")}
            for item in record.get("files", [])
        ]
        row["command"] = f"engram install --host {row['host']}"
    return {
        "home": str(req.store.paths.home),
        "hosts": rows,
        "state_error": state_error,
    }


def _db_bytes(store: Store) -> int:
    total = 0
    for suffix in ("", "-wal"):
        candidate = Path(str(store.paths.db) + suffix)
        if candidate.exists():
            total += candidate.stat().st_size
    return total


def ep_core(req: Request) -> dict[str, Any]:
    """What the native app needs to show a healthy Core: identity + size."""
    store = req.store
    stats = store.stats()
    return {
        "version": __version__,
        "api_version": API_VERSION,
        "home": str(store.paths.home),
        "db": str(store.paths.db),
        "schema_version": stats.get("schema_version"),
        "counts": stats.get("counts", {}),
        "by_type": stats.get("by_type", {}),
        "by_status": stats.get("by_status", {}),
        "db_bytes": _db_bytes(store),
        "read_only": req.read_only,
        "settings_path": str(settings_mod.settings_path(store.paths.home)),
        "port": getattr(req.server, "port", None),
    }


def ep_settings_get(req: Request) -> dict[str, Any]:
    home = req.store.paths.home
    return {
        "settings": settings_mod.load(home),
        "defaults": settings_mod.defaults(),
        "path": str(settings_mod.settings_path(home)),
    }


def ep_settings_put(req: Request) -> dict[str, Any]:
    body = req.body if isinstance(req.body, dict) else {}
    data = body.get("settings")
    if not isinstance(data, dict):
        raise HttpProblem(400, "请求体需要 {settings: {...}}", "bad_body")
    home = req.store.paths.home
    before = settings_mod.load(home)
    saved = settings_mod.save(home, data)
    changes = settings_mod.diff(before, saved)
    req.publish({"type": "settings", "changes": changes})
    return {"settings": saved, "changes": changes, "saved": True}


# -- local model paths -------------------------------------------------------


def _models_payload(home: Path, read_only: bool) -> dict[str, Any]:
    payload = models_mod.effective(home).to_dict()
    payload["read_only"] = read_only
    return payload


def _migration_snapshot(job: dict[str, Any]) -> dict[str, Any]:
    return {key: (list(value) if isinstance(value, list) else value) for key, value in job.items()}


def _stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


def ep_models_get(req: Request) -> dict[str, Any]:
    return _models_payload(req.store.paths.home, req.read_only)


def ep_models_put(req: Request) -> dict[str, Any]:
    body = req.body if isinstance(req.body, dict) else {}
    raw_paths = body.get("paths")
    if raw_paths is not None and not isinstance(raw_paths, dict):
        raise HttpProblem(400, "参数 paths 必须是对象", "bad_parameter")
    updates: dict[str, dict[str, Any]] = {}
    for role, entry in (raw_paths or {}).items():
        if not isinstance(entry, dict):
            raise HttpProblem(400, f"参数 paths.{role} 必须是对象", "bad_parameter")
        updates[str(role)] = {key: entry[key] for key in models_mod.MODEL_KEYS if key in entry}
    root = body["root"] if "root" in body else models_mod.UNSET
    server_exe = body["server_exe"] if "server_exe" in body else models_mod.UNSET
    try:
        state, changes = models_mod.apply(
            req.store.paths.home,
            root=root,
            server_exe=server_exe,
            role_paths=updates or None,
        )
    except EngramError as exc:
        raise HttpProblem(400, str(exc), "invalid_models") from exc
    if changes:
        req.publish({"type": "settings", "changes": changes})
    payload = state.to_dict()
    payload["read_only"] = req.read_only
    payload["changes"] = changes
    return payload


def _browse_roots() -> list[str]:
    if os.name != "nt":
        return ["/"]
    return [
        letter + ":\\"
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        if os.path.exists(letter + ":\\")
    ]


def ep_models_browse(req: Request) -> dict[str, Any]:
    raw = _text(req.query.get("path"), "path", required=True)
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise HttpProblem(400, "path 必须是绝对路径", "bad_parameter")
    if not path.exists():
        raise HttpProblem(404, f"目录不存在: {path}", "bad_path")
    if not path.is_dir():
        raise HttpProblem(400, f"不是目录: {path}", "bad_path")
    try:
        children = sorted(path.iterdir(), key=lambda child: (not child.is_dir(), child.name.lower()))
    except OSError as exc:
        raise HttpProblem(403, f"无法读取目录: {exc}", "bad_path") from exc
    entries: list[dict[str, Any]] = []
    for child in children:
        try:
            is_dir = child.is_dir()
            if not is_dir and child.suffix.lower() != ".gguf":
                continue
            size = 0 if is_dir else child.stat().st_size
        except OSError:
            continue
        entries.append(
            {"name": child.name, "path": str(child), "is_dir": is_dir, "size_bytes": size}
        )
    parent = path.parent
    return {
        "path": str(path),
        "parent": "" if parent == path else str(parent),
        "roots": _browse_roots(),
        "entries": entries,
    }


def ep_models_scan(req: Request) -> dict[str, Any]:
    """Recursively list `.gguf` files under a model directory."""
    root = _text(req.query.get("root"), "root", required=True)
    try:
        return models_mod.scan_root(root)
    except EngramError as exc:
        message = str(exc)
        if "无法读取" in message:
            raise HttpProblem(403, message, "bad_path") from exc
        if "不存在" in message:
            raise HttpProblem(404, message, "bad_path") from exc
        raise HttpProblem(400, message, "bad_parameter") from exc


def _run_migration(
    server: "ConsoleServer",
    job: dict[str, Any],
    plan: Any,
    home: Path,
    move: bool,
) -> None:
    """Copy the planned files off the request thread and report progress."""
    last_percent = -1

    def progress(done: int, total: int, name: str) -> None:
        nonlocal last_percent
        percent = 100 if total <= 0 else min(100, int(done * 100 / total))
        with server.migrate_lock:
            job.update(bytes_done=done, bytes_total=total, current=name)
        if last_percent < 0 or percent - last_percent >= 2 or percent >= 100:
            last_percent = percent
            server.publish({"type": "models-migrate", "job": _migration_snapshot(job)})

    report: dict[str, Any] | None = None
    try:
        report = models_mod.migrate(plan, home=home, move=move, progress=progress)
        status = "done" if report.get("status") == "done" else "failed"
        error = "" if status == "done" else str(report.get("error") or "")
    except Exception as exc:  # noqa: BLE001 - the job must always settle
        status = "failed"
        error = f"迁移失败：{exc}"
    with server.migrate_lock:
        job.update(
            status=status,
            error=error,
            report=report,
            current="",
            finished_at=_stamp(),
            bytes_done=job.get("bytes_total") if status == "done" else job.get("bytes_done", 0),
            files_done=job.get("files_total") if status == "done" else job.get("files_done", 0),
        )
    server.publish({"type": "models-migrate", "job": _migration_snapshot(job)})


def ep_models_migrate(req: Request) -> dict[str, Any]:
    body = req.body if isinstance(req.body, dict) else {}
    target = _text(body.get("to"), "to", required=True)
    move = _bool(body.get("move"), False)
    overwrite = _bool(body.get("overwrite"), False)
    dry_run = _bool(body.get("dry_run"), False)
    home = req.store.paths.home
    plan = models_mod.plan_migration(models_mod.effective(home), target, overwrite=overwrite)
    if dry_run:
        return {"ok": plan.ok, "dry_run": True, "plan": plan.to_dict()}
    if plan.errors:
        raise HttpProblem(400, "；".join(plan.errors), "migration_plan")
    server = req.server
    if server is None:
        raise HttpProblem(409, "控制台未就绪", "migration_unavailable")
    with server.migrate_lock:
        running = server.migrate_job
        if running and running.get("status") == "running":
            raise HttpProblem(409, "已有迁移任务正在进行", "migration_busy")
        job: dict[str, Any] = {
            "job_id": secrets.token_hex(6),
            "status": "running",
            "move": move,
            "dest_root": plan.dest_root,
            "current_root": plan.current_root,
            "files_total": len(plan.files),
            "files_done": 0,
            "bytes_total": plan.total_bytes,
            "bytes_done": 0,
            "current": "",
            "started_at": _stamp(),
            "finished_at": "",
            "error": "",
            "report": None,
        }
        server.migrate_job = job
        server.migrate_thread = threading.Thread(
            target=_run_migration,
            args=(server, job, plan, home, move),
            name="engram-migration",
            daemon=True,
        )
        server.migrate_thread.start()
    return {"ok": True, "job": _migration_snapshot(job), "plan": plan.to_dict()}


def ep_models_migrate_status(req: Request) -> dict[str, Any]:
    server = req.server
    job = server.migrate_job if server is not None else None
    job_id = req.params.get("job_id", "")
    if not job or job.get("job_id") != job_id:
        raise HttpProblem(404, f"迁移任务不存在: {job_id}", "not_found")
    return {
        "ok": job.get("status") == "done",
        "job": _migration_snapshot(job),
        "state": _models_payload(req.store.paths.home, req.read_only),
    }


def _install_kwargs(body: dict[str, Any]) -> dict[str, Any]:
    return {
        "project": body.get("project") or None,
        "md": bool(body.get("md", True)),
        "mcp": bool(body.get("mcp", True)),
        "hook": bool(body.get("hook", True)),
        "capture": bool(body.get("capture", True)),
        "dry_run": bool(body.get("dry_run", False)),
        "accept_experimental": bool(body.get("accept_experimental", False)),
        "force": bool(body.get("force", False)),
    }


def ep_install(req: Request) -> dict[str, Any]:
    from . import install as installer

    body = req.body if isinstance(req.body, dict) else {}
    host = _text(body.get("host"), "host", required=True)
    steps = installer.install(req.store.paths.home, host, **_install_kwargs(body))
    payload = {"host": host, "steps": [step.as_dict() for step in steps]}
    req.publish({"type": "install", **payload})
    return payload


def ep_uninstall(req: Request) -> dict[str, Any]:
    from . import install as installer

    body = req.body if isinstance(req.body, dict) else {}
    host = _text(body.get("host"), "host", required=True)
    steps = installer.uninstall(
        req.store.paths.home, host, dry_run=bool(body.get("dry_run", False)), force=bool(body.get("force", False))
    )
    payload = {"host": host, "steps": [step.as_dict() for step in steps]}
    req.publish({"type": "uninstall", **payload})
    return payload


def ep_doctor(req: Request) -> dict[str, Any]:
    from . import install as installer

    body = req.body if isinstance(req.body, dict) else {}
    host = _text(body.get("host"), "host", required=True)
    checks = installer.doctor(req.store.paths.home, host, deep=bool(body.get("deep", False)))
    payload = {"host": host, "checks": [check.as_dict() for check in checks]}
    req.publish({"type": "doctor", "host": host})
    return payload


def ep_nodes(req: Request) -> dict[str, Any]:
    store = req.store
    query = _text(req.query.get("q"), "q")
    node_type = _text(req.query.get("type"), "type")
    status = _text(req.query.get("status"), "status")
    host = _text(req.query.get("host"), "host")
    project = _text(req.query.get("project"), "project")
    active_only = _bool(req.query.get("active_only"))
    limit = _int(req.query.get("limit"), "limit", 50, low=1, high=200)
    offset = _int(req.query.get("offset"), "offset", 0, low=0, high=10_000_000)

    if query:
        # FTS path: cap the candidate set, then filter and slice in memory.
        rows = store.find(query, limit=200, active_only=active_only)
        filtered = [
            row
            for row in rows
            if _matches_filters(
                row, node_type=node_type, status=status, host=host, project=project
            )
        ]
        page = filtered[offset : offset + limit]
        return {
            "items": [_slim_node(row) for row in page],
            "offset": offset,
            "limit": limit,
            "has_more": offset + limit < len(filtered),
            "total": len(filtered),
            "mode": "search",
        }

    rows = store.list_nodes(
        node_type=node_type or None,
        status=status or None,
        host=host or None,
        project=project or None,
        limit=limit + 1,
        offset=offset,
    )
    has_more = len(rows) > limit
    return {
        "items": [_slim_node(row) for row in rows[:limit]],
        "offset": offset,
        "limit": limit,
        "has_more": has_more,
        "mode": "browse",
    }


def ep_node(req: Request) -> dict[str, Any]:
    node_id = req.params["node_id"]
    if req.store.get_node(node_id) is None:
        raise HttpProblem(404, f"节点不存在: {node_id}", "not_found")
    detail = req.store.explain(node_id)
    detail["allowed_statuses"] = list(model.STATUS_BY_TYPE.get(detail["node"]["type"], ()))
    return detail


def ep_episode(req: Request) -> dict[str, Any]:
    episode_id = req.params["episode_id"]
    quote = _text(req.query.get("quote"), "quote")
    # An absent episode is a missing resource (404), same as a missing node;
    # letting EpisodeStore.text raise would surface it as a 400 engram_error.
    if not req.store.episodes.exists(episode_id):
        raise HttpProblem(404, f"episode 不存在: {episode_id}", "not_found")
    text = req.store.episodes.text(episode_id)
    raw_lines = [line for line in text.split("\n") if line.strip()]
    records: list[dict[str, Any]] = []
    hit_index: int | None = None
    for index, line in enumerate(raw_lines):
        try:
            value = json.loads(line)
        except ValueError:
            value = {"kind": "raw", "text": line}
        records.append({"n": index + 1, "value": value})
        if quote and hit_index is None and quote in line:
            hit_index = index
    if hit_index is not None:
        start = max(0, hit_index - 3)
        end = min(len(records), hit_index + 4)
        window = records[start:end]
        first = start + 1
    else:
        window = records[:MAX_EPISODE_LINES]
        first = 1
    # Hard cap on what a single response may carry.
    size = 0
    capped: list[dict[str, Any]] = []
    for record in window:
        encoded = json.dumps(record["value"], ensure_ascii=False)
        if size + len(encoded) > MAX_EPISODE_BYTES:
            break
        size += len(encoded)
        capped.append(record)
    return {
        "episode_id": episode_id,
        "quote": quote,
        "hit": hit_index is not None,
        "lines": capped,
        "first_line": first,
        "total_lines": len(records),
        "truncated": len(capped) < len(records),
    }


def ep_node_status(req: Request) -> dict[str, Any]:
    node_id = req.params["node_id"]
    body = req.body if isinstance(req.body, dict) else {}
    status = _text(body.get("status"), "status", required=True)
    reason = _text(body.get("reason"), "reason")
    req.store.set_status(node_id, status, reason=reason or None, source="user")
    req.publish({"type": "node", "id": node_id, "status": status})
    return {"node": node_id, "status": status}


def ep_node_forget(req: Request) -> dict[str, Any]:
    node_id = req.params["node_id"]
    body = req.body if isinstance(req.body, dict) else {}
    purge = _bool(body.get("purge"))
    confirm = _bool(body.get("confirm"))
    reason = _text(body.get("reason"), "reason") or "console forget"
    if not confirm:
        # Both soft and hard forget are destructive in their own way: soft
        # forget flips the node to `expired` and hides it from recall. The
        # console must never do that on a first tap, so every unconfirmed call
        # comes back as an impact preview.
        return {
            "status": "needs_confirmation",
            "purge": purge,
            "impact": forget.impact(req.store, node_id),
        }
    result = forget.forget(req.store, node_id, purge=purge, confirm=confirm, reason=reason)
    req.publish({"type": "forget", "id": node_id, "purge": purge})
    return result


def ep_recall(req: Request) -> dict[str, Any]:
    query = _text(req.query.get("q"), "q", required=True)
    budget = _int(req.query.get("budget"), "budget", 800, low=100, high=4000)
    limit = _int(req.query.get("limit"), "limit", 6, low=1, high=8)
    host = _text(req.query.get("host"), "host") or None
    payload = recall.recall(req.store, query, limit=limit, budget=budget, host=host)
    # Card rows are what the console lists; the rendered `text` stays the only
    # source for what would actually be injected.
    for item in payload.get("cards", []):
        node = req.store.get_node(str(item.get("id")))
        if node is not None:
            item["title"] = node.get("title")
            item["host"] = node.get("host")
            item["updated_at"] = node.get("updated_at")
    return payload


def ep_explain(req: Request) -> dict[str, Any]:
    query = _text(req.query.get("q"), "q", required=True)
    limit = _int(req.query.get("limit"), "limit", 8, low=1, high=50)
    return recall.explain_query(req.store, query, limit=limit)


def ep_sleep_runs(req: Request) -> dict[str, Any]:
    limit = _int(req.query.get("limit"), "limit", 20, low=1, high=100)
    return {"items": sleep.list_runs(req.store, limit=limit)}


def ep_sleep_run(req: Request) -> dict[str, Any]:
    run_id = req.params["run_id"]
    known = {str(item.get("id")) for item in sleep.list_runs(req.store, limit=100)}
    if run_id not in known:
        raise HttpProblem(404, f"运行不存在: {run_id}", "not_found")
    return sleep.show_run(req.store, run_id)


def ep_dream(req: Request) -> dict[str, Any]:
    run_id = _text(req.query.get("run_id"), "run_id") or None
    report = sleep.dream_report(req.store, run_id=run_id)
    return {"report": report, "rendered": sleep.render_dream(report)}


def ep_proposals(req: Request) -> dict[str, Any]:
    status = _text(req.query.get("status"), "status") or None
    limit = _int(req.query.get("limit"), "limit", 100, low=1, high=200)
    items = sleep.list_proposals(req.store, status=status, limit=limit)
    for item in items:
        item.pop("reviewer_detail", None)
    return {"items": items}


def ep_proposal(req: Request) -> dict[str, Any]:
    proposal_id = req.params["proposal_id"]
    for item in sleep.list_proposals(req.store, limit=200):
        if item.get("id") == proposal_id:
            return item
    raise HttpProblem(404, f"提案不存在: {proposal_id}", "not_found")


def ep_proposal_decide(req: Request) -> dict[str, Any]:
    proposal_id = req.params["proposal_id"]
    body = req.body if isinstance(req.body, dict) else {}
    if "approve" not in body:
        raise HttpProblem(400, "缺少参数 approve", "missing_parameter")
    approve = _bool(body.get("approve"))
    return sleep.decide_proposal(req.store, proposal_id, approve=approve, by="console")


def ep_pool(req: Request) -> dict[str, Any]:
    state = _text(req.query.get("state"), "state") or None
    return {
        "items": pool.list_entries(req.store, state=state, limit=200),
        "pending_experience_ids": pool.pending_experience_ids(req.store, limit=50),
    }


def ep_pool_tags(req: Request) -> dict[str, Any]:
    body = req.body
    if not isinstance(body, dict):
        raise HttpProblem(400, "请求体必须是 JSON 对象", "bad_body")
    payload = dict(body)
    payload.setdefault("version", 1)
    payload.setdefault("source", "manual")
    return pool.add_batch(req.store, payload)


def ep_pool_drop(req: Request) -> dict[str, Any]:
    body = req.body if isinstance(req.body, dict) else {}
    reason = _text(body.get("reason"), "reason")
    return pool.drop(req.store, req.params["entry_id"], reason=reason)


def ep_flow(req: Request) -> dict[str, Any]:
    path = flowmod.default_path()
    # A corrupt file must surface as an error: pretending it is an empty flow
    # would let the next save overwrite a recoverable hand-written file.
    payload = flowmod.load(path)
    problems = flowmod.validate(payload, models=models_mod.role_names(req.store.paths.home))
    return {
        "path": str(path),
        "flow": payload,
        "problems": problems,
        "ok": not problems,
        "nodes": len(payload.get("nodes") or []),
    }


def _dump_flow(payload: dict[str, Any]) -> str:
    """Serialize a flow the way a person writes it: 2-space indent and short
    lists of scalars inline. It must round-trip values exactly - a formatter
    that splits on commas would silently rewrite strings like "a,b"."""
    def scalar(value: Any) -> bool:
        return not isinstance(value, (dict, list))

    def dump(value: Any, indent: int) -> str:
        pad = "  " * indent
        if isinstance(value, dict):
            if not value:
                return "{}"
            lines = [
                f"{pad}  {json.dumps(key, ensure_ascii=False)}: {dump(item, indent + 1)}"
                for key, item in value.items()
            ]
            return "{\n" + ",\n".join(lines) + "\n" + pad + "}"
        if isinstance(value, list):
            if not value:
                return "[]"
            if all(scalar(item) for item in value):
                inline = "[" + ", ".join(json.dumps(item, ensure_ascii=False) for item in value) + "]"
                if len(inline) <= 60:
                    return inline
            lines = [f"{pad}  {dump(item, indent + 1)}" for item in value]
            return "[\n" + ",\n".join(lines) + "\n" + pad + "]"
        return json.dumps(value, ensure_ascii=False)

    return dump(payload, 0) + "\n"


def ep_flow_save(req: Request) -> dict[str, Any]:
    body = req.body
    payload = body.get("flow") if isinstance(body, dict) else None
    if not isinstance(payload, dict):
        raise HttpProblem(400, "请求体需要 {flow: {...}}", "bad_body")
    problems = flowmod.validate(payload, models=models_mod.role_names(req.store.paths.home))
    if problems:
        return {"ok": False, "problems": problems, "written": False}
    target = flowmod.default_path()
    if target.exists():
        try:
            flowmod.load(target)
        except EngramError as exc:
            # Never clobber a file we cannot parse: the user may still want to
            # fix it by hand, and there is no backup for flow.json.
            raise HttpProblem(
                409,
                f"现有 {target.name} 无法解析，拒绝覆盖：{exc}\n"
                "先修好或移走它，再保存。",
                "flow_corrupt",
            ) from exc
    text = _dump_flow(payload)
    atomic_write_text(target, text)
    # Keep the static canvas copy in step; `p3b/sync_canvas.py --check` must stay green.
    mirror = CANVAS_DIR / "flow.json"
    if CANVAS_DIR.is_dir():
        atomic_write_text(mirror, text)
    return {"ok": True, "problems": [], "written": True, "path": str(target)}


def ep_persona(req: Request) -> dict[str, Any]:
    store = req.store
    persona_nodes = store.list_nodes(node_type="persona", limit=100)
    overlays = store.list_nodes(node_type="persona_overlay", limit=100)
    rows = []
    for node in persona_nodes:
        host = str(node.get("host") or "")
        row: dict[str, Any] = {
            "id": node["id"],
            "host": host,
            "status": node.get("status"),
            "mode": node.get("persona_mode") or "work",
            "body": node.get("body"),
            "versions": store.persona_versions(node["id"]),
        }
        try:
            state = persona.resolve(store, host)
            row["rendered"] = persona.render_text(
                state.persona, mode=state.mode, overlay=state.overlay, version=state.version
            )
            row["effective_mode"] = state.mode
            row["version"] = state.version
            row["overlay"] = state.overlay
        except EngramError as exc:
            row["error"] = str(exc)
        rows.append(row)
    return {
        "personas": rows,
        "overlays": [
            {
                "id": item["id"],
                "name": item.get("title"),
                "status": item.get("status"),
                "body": item.get("body"),
            }
            for item in overlays
        ],
        "modes": list(persona.modes()),
        # One source of truth for which hosts exist: the console offers exactly
        # these in the create form, so 7/7 hosts are reachable from the only
        # authoring entry point instead of a hardcoded 3.
        "hosts": list(model.HOSTS),
    }


def ep_persona_create(req: Request) -> dict[str, Any]:
    """Create the host's persona as a draft. Enabling is a separate user action."""
    body = req.body if isinstance(req.body, dict) else {}
    host = _text(body.get("host"), "host", required=True)
    name = _text(body.get("name"), "name", required=True)
    role = _text(body.get("role"), "role") or ""
    payload = body.get("body")
    if payload is not None and not isinstance(payload, dict):
        raise HttpProblem(400, "body 必须是 persona 字段对象", "bad_parameter")
    persona_id = persona.ensure_persona(
        req.store, host, name, role=role, body=payload or {}, activate=False
    )
    # Report the status that is actually stored, plus the next step: a created
    # persona is a draft by contract and only the explicit activate step makes
    # it live, so the response must not look like it already took effect.
    node = req.store.require_node(persona_id)
    return {
        "id": persona_id,
        "host": host,
        "status": node["status"],
        "note": "已保存为草稿，尚未生效；确认后在「人格」页启用才会进入宿主提示词",
    }


def ep_persona_edit(req: Request) -> dict[str, Any]:
    host = req.params["host"]
    body = req.body if isinstance(req.body, dict) else {}
    payload = body.get("body")
    if not isinstance(payload, dict):
        raise HttpProblem(400, "缺少 body 对象（persona 字段）", "missing_parameter")
    current = persona.persona_for_edit(req.store, host)
    version = persona.save_persona(
        req.store, current["id"], payload, reason=_text(body.get("reason"), "reason") or "console"
    )
    return {"id": current["id"], "host": host, "version": version}


def ep_persona_preview(req: Request) -> dict[str, Any]:
    """Render a posted persona body exactly as the host would receive it.

    This is "what happens if I save", not "what would a fresh v1 look like":
    the host already has a persona, so the preview renders with that persona's
    current mode and applied overlay, at the version the save would consume
    (latest + 1). A request `mode` is ignored for the same reason — saving does
    not change mode, so previewing a different one would show text that never
    reaches the host.

    Preview only: nothing is written, no version is consumed, and the same
    validators run as a real save — an injection that would be rejected on save
    is rejected here too, so the pane never shows text the core would refuse.
    """
    body = req.body if isinstance(req.body, dict) else {}
    payload = body.get("body")
    if not isinstance(payload, dict):
        raise HttpProblem(400, "缺少 body 对象（persona 字段）", "missing_parameter")
    host = _text(body.get("host"), "host") or None
    normalized = model.validate_persona_body(payload)
    persona.validate_persona_text(normalized)
    next_version = 1
    mode = "work"
    overlay = None
    if host:
        found = persona.personas_for_host(req.store, host)
        if len(found) > 1:
            raise HttpProblem(
                400,
                f"宿主 {host} 有 {len(found)} 个 persona，违反独立性约定："
                + ", ".join(node["id"] for node in found),
                "engram_error",
            )
        if found:
            current = found[0]
            # Whatever the request says, a save keeps the stored mode.
            mode = current.get("persona_mode") or "work"
            parsed_overlay = persona.applied_overlay(req.store, current["id"])
            if mode == "roleplay" and parsed_overlay is None:
                # Byte-identical to persona.snapshot(): preview and save fail
                # with the same sentence, so the pane cannot promise a save the
                # core would refuse.
                raise HttpProblem(
                    400,
                    "roleplay 模式需要先 apply 扮演层："
                    "engram persona overlay apply --host <host> --overlay <id>",
                    "engram_error",
                )
            overlay = parsed_overlay if mode == "roleplay" else None
            latest = req.store.latest_persona_version(current["id"])
            next_version = int(latest["version"]) + 1 if latest else 1
    node = {
        "type": "persona",
        "id": "persona_preview",
        "host": host,
        "persona_mode": mode,
        "body": normalized,
    }
    text = persona.render_text(node, mode=mode, overlay=overlay, version=next_version)
    return {
        "text": text,
        "tokens": persona.estimate_tokens(text),
        "preview": True,
        "version": next_version,
    }


def ep_persona_retire(req: Request) -> dict[str, Any]:
    host = req.params["host"]
    body = req.body if isinstance(req.body, dict) else {}
    reason = _text(body.get("reason"), "reason") or "console retire"
    persona_id, version = persona.retire_persona(req.store, host, reason=reason, by="console")
    return {"id": persona_id, "host": host, "status": "deprecated", "version": version}


def ep_persona_restore(req: Request) -> dict[str, Any]:
    host = req.params["host"]
    persona_id, version = persona.restore_persona(req.store, host, by="console")
    return {"id": persona_id, "host": host, "status": "draft", "version": version}


def ep_persona_activate(req: Request) -> dict[str, Any]:
    host = req.params["host"]
    persona_id, version = persona.activate_persona(req.store, host, by="console")
    return {"id": persona_id, "host": host, "status": "active", "version": version}


def ep_persona_mode(req: Request) -> dict[str, Any]:
    host = req.params["host"]
    body = req.body if isinstance(req.body, dict) else {}
    mode = _text(body.get("mode"), "mode", required=True)
    version = persona.set_mode(req.store, host, mode)
    return {"host": host, "mode": mode, "version": version}


def ep_persona_overlay(req: Request) -> dict[str, Any]:
    host = req.params["host"]
    body = req.body if isinstance(req.body, dict) else {}
    action = _text(body.get("action"), "action", required=True)
    if action == "apply":
        overlay_id = _text(body.get("overlay_id"), "overlay_id", required=True)
        persona.overlay_apply(req.store, host, overlay_id)
        return {"host": host, "applied": overlay_id}
    if action == "clear":
        cleared = persona.overlay_clear(req.store, host)
        return {"host": host, "cleared": cleared}
    raise HttpProblem(400, "action 只能是 apply / clear", "bad_parameter")


PREVIEW_LIMIT = 256 * 1024


def _clip_preview(text: str) -> tuple[str, bool]:
    """Bound what a publish preview puts on the wire."""
    if len(text) <= PREVIEW_LIMIT:
        return text, False
    return text[:PREVIEW_LIMIT] + "\n…（预览已截断）\n", True


def _guard_publish_target(host: str, target: str | None) -> None:
    """Refuse absurdly large targets before reading them into memory."""
    path = Path(target).expanduser() if target else publish.candidate_target(host)
    if path is not None and path.exists() and path.is_file():
        if path.stat().st_size > 4 * 1024 * 1024:
            raise HttpProblem(413, f"目标文件过大，拒绝载入：{path}", "too_large")


def ep_publish_plan(req: Request) -> dict[str, Any]:
    host = _text(req.query.get("host"), "host", required=True)
    target = _text(req.query.get("target"), "target") or None
    _guard_publish_target(host, target)
    plan = publish.plan(req.store, host, target=target)
    summary = plan.summary()
    try:
        before = plan.target.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        before = ""
    before, before_clipped = _clip_preview(before)
    after, after_clipped = _clip_preview(plan.after_bytes.decode("utf-8", errors="replace"))
    return {
        "plan": summary,
        "before": before,
        "after": after,
        "truncated": before_clipped or after_clipped,
    }


def ep_publish_apply(req: Request) -> dict[str, Any]:
    body = req.body if isinstance(req.body, dict) else {}
    host = _text(body.get("host"), "host", required=True)
    target = _text(body.get("target"), "target") or None
    plan = publish.plan(req.store, host, target=target)
    outcome = publish.apply(req.store, plan, expected_hash=plan.before_hash)
    return {"plan": plan.summary(), "outcome": outcome}


def ep_publish_verify(req: Request) -> dict[str, Any]:
    body = req.body if isinstance(req.body, dict) else {}
    host = _text(body.get("host"), "host", required=True)
    target = _text(body.get("target"), "target") or None
    path = target or str(publish.candidate_target(host) or "")
    if not path:
        raise HttpProblem(400, f"宿主 {host} 没有默认发布路径，请提供 target", "bad_parameter")
    return publish.verify_file(req.store, host, path)


# -- routing -----------------------------------------------------------------

# auth mode per route:
#   none  - only exposes the local store; the browser's SOP is the boundary
#   token - touches arbitrary files or verifies a target: needs the token
#   write - mutates state: token + refuses under --read-only
AuthMode = str
Route = tuple[str, re.Pattern[str], Callable[[Request], Any], AuthMode]

ROUTES: list[Route] = [
    ("GET", re.compile(r"^/api/health$"), ep_health, "none"),
    ("GET", re.compile(r"^/api/core$"), ep_core, "none"),
    ("GET", re.compile(r"^/api/settings$"), ep_settings_get, "none"),
    ("POST", re.compile(r"^/api/settings$"), ep_settings_put, "write"),
    ("GET", re.compile(r"^/api/models$"), ep_models_get, "none"),
    ("POST", re.compile(r"^/api/models$"), ep_models_put, "write"),
    # Browsing reads arbitrary directories: token-bound like publish/plan.
    ("GET", re.compile(r"^/api/models/browse$"), ep_models_browse, "token"),
    ("GET", re.compile(r"^/api/models/scan$"), ep_models_scan, "token"),
    ("POST", re.compile(r"^/api/models/migrate$"), ep_models_migrate, "write"),
    (
        "GET",
        re.compile(r"^/api/models/migrate/(?P<job_id>[A-Za-z0-9_\-]+)$"),
        ep_models_migrate_status,
        "none",
    ),
    ("POST", re.compile(r"^/api/install$"), ep_install, "write"),
    ("POST", re.compile(r"^/api/uninstall$"), ep_uninstall, "write"),
    ("POST", re.compile(r"^/api/doctor$"), ep_doctor, "token"),
    ("GET", re.compile(r"^/api/overview$"), ep_overview, "none"),
    ("GET", re.compile(r"^/api/facets$"), ep_facets, "none"),
    ("GET", re.compile(r"^/api/hosts$"), ep_hosts, "none"),
    ("GET", re.compile(r"^/api/nodes$"), ep_nodes, "none"),
    ("GET", re.compile(r"^/api/node/(?P<node_id>[A-Za-z0-9_\-]+)$"), ep_node, "none"),
    (
        "GET",
        re.compile(r"^/api/episode/(?P<episode_id>ep_[0-9a-f]+)$"),
        ep_episode,
        "none",
    ),
    ("POST", re.compile(r"^/api/node/(?P<node_id>[A-Za-z0-9_\-]+)/status$"), ep_node_status, "write"),
    ("POST", re.compile(r"^/api/node/(?P<node_id>[A-Za-z0-9_\-]+)/forget$"), ep_node_forget, "write"),
    ("GET", re.compile(r"^/api/recall$"), ep_recall, "none"),
    ("GET", re.compile(r"^/api/explain$"), ep_explain, "none"),
    ("GET", re.compile(r"^/api/sleep$"), ep_sleep_runs, "none"),
    ("GET", re.compile(r"^/api/sleep/(?P<run_id>[A-Za-z0-9_\-]+)$"), ep_sleep_run, "none"),
    ("GET", re.compile(r"^/api/dream$"), ep_dream, "none"),
    ("GET", re.compile(r"^/api/proposals$"), ep_proposals, "none"),
    ("GET", re.compile(r"^/api/proposal/(?P<proposal_id>[A-Za-z0-9_\-]+)$"), ep_proposal, "none"),
    (
        "POST",
        re.compile(r"^/api/proposal/(?P<proposal_id>[A-Za-z0-9_\-]+)/decide$"),
        ep_proposal_decide,
        "write",
    ),
    ("GET", re.compile(r"^/api/pool$"), ep_pool, "none"),
    ("POST", re.compile(r"^/api/pool/tags$"), ep_pool_tags, "write"),
    ("POST", re.compile(r"^/api/pool/(?P<entry_id>[A-Za-z0-9_\-]+)/drop$"), ep_pool_drop, "write"),
    ("GET", re.compile(r"^/api/flow$"), ep_flow, "none"),
    ("POST", re.compile(r"^/api/flow$"), ep_flow_save, "write"),
    ("GET", re.compile(r"^/api/persona$"), ep_persona, "none"),
    # Authoring: create lands as a draft, activate is the user's confirmation,
    # publishing to a host file stays a third, separate step.
    ("POST", re.compile(r"^/api/persona$"), ep_persona_create, "write"),
    # Must precede /api/persona/{host}: "preview" would otherwise parse as a host.
    ("POST", re.compile(r"^/api/persona/preview$"), ep_persona_preview, "none"),
    ("POST", re.compile(r"^/api/persona/(?P<host>[A-Za-z0-9_\-]+)$"), ep_persona_edit, "write"),
    (
        "POST",
        re.compile(r"^/api/persona/(?P<host>[A-Za-z0-9_\-]+)/activate$"),
        ep_persona_activate,
        "write",
    ),
    # Retire keeps the row (one persona per host) so restore is possible; without
    # these two, a retired persona left the host with no graphical way back.
    (
        "POST",
        re.compile(r"^/api/persona/(?P<host>[A-Za-z0-9_\-]+)/retire$"),
        ep_persona_retire,
        "write",
    ),
    (
        "POST",
        re.compile(r"^/api/persona/(?P<host>[A-Za-z0-9_\-]+)/restore$"),
        ep_persona_restore,
        "write",
    ),
    ("POST", re.compile(r"^/api/persona/(?P<host>[A-Za-z0-9_\-]+)/mode$"), ep_persona_mode, "write"),
    (
        "POST",
        re.compile(r"^/api/persona/(?P<host>[A-Za-z0-9_\-]+)/overlay$"),
        ep_persona_overlay,
        "write",
    ),
    # Reading a publish target returns that file's bytes: the token is the
    # boundary, not the browser's SOP (a local process could ask otherwise).
    ("GET", re.compile(r"^/api/publish/plan$"), ep_publish_plan, "token"),
    ("POST", re.compile(r"^/api/publish/apply$"), ep_publish_apply, "write"),
    ("POST", re.compile(r"^/api/publish/verify$"), ep_publish_verify, "token"),
]


def route_paths() -> list[str]:
    """Path patterns without regex anchors - used by the contract test."""
    return [pattern.pattern for _, pattern, _, _ in ROUTES]


class ConsoleServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        address: tuple[str, int],
        paths: EngramPaths,
        *,
        token: str,
        read_only: bool = False,
    ) -> None:
        self.paths = paths
        self.token = token
        self.read_only = read_only
        self._subscribers: set[queue.Queue] = set()
        self._sub_lock = threading.Lock()
        # One model migration at a time: it rewrites settings and moves GBs.
        self.migrate_lock = threading.Lock()
        self.migrate_job: dict[str, Any] | None = None
        self.migrate_thread: threading.Thread | None = None
        super().__init__(address, ConsoleHandler)

    def subscribe(self) -> queue.Queue:
        channel: queue.Queue = queue.Queue(maxsize=256)
        with self._sub_lock:
            self._subscribers.add(channel)
        return channel

    def unsubscribe(self, channel: queue.Queue) -> None:
        with self._sub_lock:
            self._subscribers.discard(channel)

    def publish(self, event: dict[str, Any]) -> None:
        """Fan one event out to every SSE client; a slow client drops, never blocks."""
        with self._sub_lock:
            channels = list(self._subscribers)
        for channel in channels:
            try:
                channel.put_nowait(event)
            except queue.Full:
                pass

    @property
    def port(self) -> int:
        return int(self.server_address[1])


class ConsoleHandler(BaseHTTPRequestHandler):
    server: ConsoleServer
    protocol_version = "HTTP/1.1"

    # Keep the terminal readable: one line per failed request, nothing per hit.
    # The query string is stripped before logging: 4xx lines used to echo
    # arbitrary recall text into the terminal/log files.
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401
        # log_request passes (requestline, code, size); log_error passes
        # (code, message). Try the well-known position first, then fall back
        # to any http-status-looking argument.
        code = _status_code(args)
        if code is None or not 400 <= code < 600:
            return
        sys.stderr.write("engram serve: " + _redact_query(fmt % args) + "\n")

    # -- helpers -------------------------------------------------------
    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _send_static(self, relative: str) -> None:
        # The flow canvas is same-origin but is framed by the console shell
        # (`views/flow.js`), so it must opt out of the blanket clickjacking
        # headers below. The console shell itself stays unframeable.
        serving_canvas = relative in ("flow", "flow/index.html") or relative.startswith("flow/")
        root = WEB_DIR
        if relative in ("flow", "flow/index.html"):
            relative = "flow/"
        if relative.startswith("flow/"):
            root = CANVAS_DIR
            relative = relative[len("flow/") :] or "index.html"
        if not relative:
            relative = "index.html"
        candidate = (root / unquote(relative)).resolve()
        try:
            candidate.relative_to(root.resolve())
        except ValueError as exc:
            raise HttpProblem(404, "找不到资源", "not_found") from exc
        if not candidate.is_file():
            raise HttpProblem(404, "找不到资源", "not_found")
        if candidate.name == "index.html":
            # The page needs the per-process write token; it is injected into a
            # placeholder so the token never lands in a committed file. This
            # covers both the console shell and the embedded flow canvas.
            # Escape for the attribute: a custom `--token` must not be able to
            # break out of `content="..."` (the DOM decodes it back, so the
            # header value still matches the raw token).
            #
            # The theme is injected the same way so the first paint already
            # has the saved palette (theme-boot.js may override it per
            # browser, but never has to flip it afterwards).
            stored = _settings_cached(self.server.paths.home) or {}
            appearance = stored.get("appearance") or {}
            theme = "light" if appearance.get("theme") == "light" else "dark"
            html = candidate.read_text(encoding="utf-8")
            data = (
                html.replace(
                    "__ENGRAM_TOKEN__", html_module.escape(self.server.token, quote=True)
                )
                .replace("__ENGRAM_THEME__", html_module.escape(theme, quote=True))
                .encode("utf-8")
            )
        else:
            data = candidate.read_bytes()
        ctype = MIME.get(candidate.suffix.lower()) or mimetypes.guess_type(candidate.name)[0]
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if (ctype or "").startswith("text/html"):
            if serving_canvas:
                # Only the console shell at the same origin may frame it.
                self.send_header("X-Frame-Options", "SAMEORIGIN")
                self.send_header("Content-Security-Policy", "frame-ancestors 'self'")
            else:
                # The console is never meant to be framed; a clickjacked page
                # could otherwise drive the token-authenticated write routes.
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def _content_length(self) -> int:
        """Parse Content-Length once, with an actionable 400 instead of a 500.

        `int(headers.get(...) or 0)` raised a bare ValueError for a non-numeric
        header, which the generic handler turned into a 500 "内部错误". A
        malformed framing header is the client's problem: 400.
        """
        raw = self.headers.get("Content-Length")
        if raw is None or raw.strip() == "":
            return 0
        value = raw.strip()
        if not value.isdigit():
            raise HttpProblem(400, "Content-Length 必须是数字", "bad_content_length")
        length = int(value)
        if length > MAX_BODY_BYTES:
            raise HttpProblem(413, "请求体过大", "too_large")
        return length

    def _read_body(self) -> Any:
        length = self._content_length()
        if length <= 0:
            return None
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise HttpProblem(400, "请求体不是合法 JSON", "bad_json") from exc

    def _drain_body(self) -> bool:
        """Read and discard an unread body so a rejected request cannot desync.

        Returns True when the body is fully consumed (safe to keep the
        connection alive); False when the length is invalid/too large or the
        socket ends early, in which case the caller must close.
        """
        try:
            length = self._content_length()
        except HttpProblem:
            return False
        if length <= 0:
            return True
        remaining = length
        try:
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 65536))
                if not chunk:
                    return False
                remaining -= len(chunk)
        except OSError:
            return False
        return True

    def _stream_events(self) -> None:
        """Server-Sent Events: one long-lived response per client."""
        channel = self.server.subscribe()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            self.wfile.write(b"retry: 1500\n\n: connected\n\n")
            self.wfile.flush()
            while True:
                try:
                    event = channel.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                body = json.dumps(event, ensure_ascii=False)
                frame = f"event: {event.get('type', 'message')}\ndata: {body}\n\n"
                self.wfile.write(frame.encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.server.unsubscribe(channel)
            self.close_connection = True

    def _check_host(self) -> None:
        host = (self.headers.get("Host") or "").strip().lower()
        if not host:
            # An absent Host used to pass the allowlist: only a *mismatched*
            # host was rejected. HTTP/1.1 requires Host, and the DNS-rebinding
            # guard is meaningless if omitting the header bypasses it.
            raise HttpProblem(403, "缺少 Host 头，只接受本机访问", "bad_host")
        port = self.server.port
        allowed = {
            f"127.0.0.1:{port}",
            f"localhost:{port}",
            f"[::1]:{port}",
        }
        if host not in allowed:
            raise HttpProblem(403, "只接受本机访问", "bad_host")

    def _check_auth(self, mode: str, read_only: bool = False) -> None:
        """`token` protects data the browser's same-origin policy does not.

        Reads that only expose the local store stay open to the page; anything
        that touches arbitrary files or mutates state needs the per-process
        token. `write` additionally respects the effective read-only mode
        (CLI flag or `advanced.read_only`), with one exception: saving settings
        stays allowed so the person can turn read-only back off.
        """
        if mode == "none":
            return
        token = self.headers.get(TOKEN_HEADER) or ""
        if not secrets.compare_digest(token, self.server.token):
            raise HttpProblem(401, "该操作需要控制台 token", "bad_token")
        origin = self.headers.get("Origin")
        if origin:
            parsed = urlparse(origin)
            if parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
                raise HttpProblem(403, "跨站请求被拒绝", "bad_origin")
        if mode == "write" and read_only:
            if not (self.command == "POST" and urlparse(self.path).path == "/api/settings"):
                raise HttpProblem(403, "服务处于只读模式", "read_only")

    # -- dispatch ------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_PUT(self) -> None:  # noqa: N802
        # Route it like any other unsupported method so the shared 405 path
        # drains the body instead of answering with a still-unread payload.
        self._dispatch("PUT")

    def _dispatch(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
        try:
            self._check_host()
            if path == "/api/events":
                if method != "GET":
                    raise HttpProblem(405, "事件流只支持 GET", "method_not_allowed")
                self._stream_events()
                return
            if not path.startswith("/api/"):
                if method != "GET":
                    raise HttpProblem(405, "静态资源只支持 GET", "method_not_allowed")
                self._send_static(path.lstrip("/"))
                return
            match = None
            for route_method, pattern, handler, auth_mode in ROUTES:
                if route_method != method:
                    continue
                found = pattern.match(path)
                if found:
                    match = (found, handler, auth_mode)
                    break
            if match is None:
                known = any(pattern.match(path) for _, pattern, _, _ in ROUTES)
                raise HttpProblem(405 if known else 404, "找不到接口" if not known else "方法不允许", "not_found")
            found, handler, auth_mode = match
            read_only = effective_read_only(self.server)
            self._check_auth(auth_mode, read_only)
            body = self._read_body() if method == "POST" else None
            with Store(self.server.paths) as store:
                request = Request(
                    method=method,
                    path=path,
                    query=query,
                    body=body,
                    store=store,
                    params={k: v for k, v in found.groupdict().items()},
                    read_only=read_only,
                    server=self.server,
                )
                payload = handler(request)
            self._send_json(payload)
        except HttpProblem as problem:
            # The body may still be unread (auth/host/method failures). When it
            # can be drained, do that and keep the connection usable; otherwise
            # close, because a keep-alive socket would parse the leftover bytes
            # as the next request line.
            if problem.status != 405 or not self._drain_body():
                self.close_connection = True
            self._send_json(
                {"error": problem.message, "code": problem.code}, problem.status
            )
        except EngramError as exc:
            self.close_connection = True
            self._send_json({"error": str(exc), "code": "engram_error"}, 400)
        except sqlite3.OperationalError:
            # Never put the exception text in the response: it embeds the
            # absolute sqlite path (and with it the user's home directory).
            # Operators get the detail on stderr via log_message instead.
            self.close_connection = True
            self._send_json(
                {"error": "数据库忙或暂时不可用，请稍后重试", "code": "db_busy"}, 503
            )
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:  # noqa: BLE001 - a console must not die on one request
            traceback.print_exc()
            self.close_connection = True
            self._send_json(
                {"error": f"内部错误：{exc.__class__.__name__}", "code": "internal"}, 500
            )


# -- entry point -------------------------------------------------------------


def serve(
    home: str | Path | None = None,
    *,
    port: int = 8765,
    open_browser: bool = True,
    token: str | None = None,
    read_only: bool = False,
    print_endpoint: bool = False,
) -> int:
    paths = resolve_paths(home)
    if not paths.db.exists():
        raise EngramError(
            f"数据库不存在：{paths.db}\n先运行 `python -m engram init --home {paths.home}`"
        )
    boot_token = token or secrets.token_urlsafe(24)
    server = ConsoleServer(
        ("127.0.0.1", int(port)), paths, token=boot_token, read_only=read_only
    )
    host = f"127.0.0.1:{server.port}"
    url = f"http://{host}/"
    if print_endpoint:
        # One line, flushed immediately: the native app reads it to get the
        # port and the per-process token without parsing human output.
        print(
            json.dumps(
                {
                    "port": server.port,
                    "token": boot_token,
                    "pid": os.getpid(),
                    "home": str(paths.home),
                    "api_version": API_VERSION,
                    "url": url,
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
    print(f"engram serve · {url}")
    print(f"home  {paths.home}")
    if read_only:
        print("mode  read-only（写接口禁用）")
    else:
        print(f"token {boot_token}")
        print("      写操作需要浏览器页面自带的 token；这个值只在本进程有效。")
    print("Ctrl+C 退出")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001 - opening a browser is best-effort
            pass
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        server.server_close()
    return 0
