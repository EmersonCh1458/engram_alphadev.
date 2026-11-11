"""Local p3b model paths: one resolver, one validator, one migration.

The paths live in `p3b/config.json`, which is a tracked template: role names,
ngl/ctx, tagging and budget settings belong to the pipeline, while the machine
specific files belong to the person using it. Rewriting a tracked file from a
GUI is wrong (it dirties the checkout and a portable bundle has no `p3b/` at
all), so the editable copy lives in `settings.json` under `models` and this
module is the only place that merges the two.

Semantics:

* `models.root` is the model directory. A relative `path`/`mmproj` is resolved
  against it; an absolute one is used as-is. That makes "move the tree, edit
  one field" possible.
* A role entry in settings is an *override*: `null`/absent inherits the
  template value, `""` on `mmproj` means "this role has no projector".
* `None` for `root`/`server_exe` means "use the template value".

Setuid-free, dependency-free; the console, the desktop app and the CLI all go
through here so they cannot disagree about what is configured.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import settings as settings_mod
from .config import resolve_paths
from .model import EngramError

REPO_ROOT = Path(__file__).resolve().parents[1]
P3B_DIR = REPO_ROOT / "p3b"
CONFIG_NAME = "config.json"
REQUIRED_ROLES = ("summarizer", "reflector")
MODEL_KEYS = ("path", "mmproj")

#: Marker for "leave this field alone" in `apply`.
UNSET: Any = object()

Progress = Callable[[int, int, str], None]


def default_config_path() -> Path:
    """The pipeline template; `ENGRAM_P3B_CONFIG` points it elsewhere.

    Tests and side-by-side installs use the override so they never read (or
    depend on) whatever the checkout happens to carry.
    """
    override = os.environ.get("ENGRAM_P3B_CONFIG", "").strip()
    if override:
        return Path(override).expanduser()
    return P3B_DIR / CONFIG_NAME


def load_template(config_path: str | Path | None = None) -> dict[str, Any]:
    """Read the pipeline template; a missing file is simply an empty template."""
    path = Path(config_path) if config_path else default_config_path()
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise EngramError(f"p3b 配置无法解析：{path}（{exc}）") from exc
    if not isinstance(payload, dict):
        raise EngramError(f"p3b 配置顶层必须是对象：{path}")
    return payload


def human_bytes(size: int | float | None) -> str:
    if not size or size < 0:
        return "0 B"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} TB"


# -- resolved state ----------------------------------------------------------


@dataclass
class ModelRole:
    name: str
    required: bool
    path: str | None
    mmproj: str | None
    source: str  # "settings" | "template" | "default"
    exists: bool
    mmproj_exists: bool
    size_bytes: int


@dataclass
class ModelState:
    settings_path: str
    config_path: str
    root: str | None
    root_exists: bool
    server_exe: str | None
    server_exists: bool
    roles: list[ModelRole] = field(default_factory=list)
    problems: list[dict[str, Any]] = field(default_factory=list)

    @property
    def available(self) -> bool:
        return not any(item["level"] == "error" for item in self.problems)

    @property
    def reason(self) -> str:
        for item in self.problems:
            if item["level"] == "error":
                return item["message"]
        return ""

    @property
    def common_root(self) -> str | None:
        """The deepest shared directory of the configured model files."""
        parents = []
        for role in self.roles:
            for value in (role.path, role.mmproj):
                if value and Path(value).is_absolute():
                    parents.append(str(Path(value).parent))
        if not parents:
            return None
        try:
            return os.path.commonpath(parents)
        except ValueError:  # different drives
            return None

    def role_names(self) -> list[str]:
        return [role.name for role in self.roles if role.path]

    def to_dict(self) -> dict[str, Any]:
        return {
            "settings_path": self.settings_path,
            "config_path": self.config_path,
            "available": self.available,
            "reason": self.reason,
            "root": self.root,
            "root_exists": self.root_exists,
            "common_root": self.common_root,
            "server_exe": self.server_exe,
            "server_exists": self.server_exists,
            "roles": [
                {
                    "name": role.name,
                    "required": role.required,
                    "path": role.path,
                    "mmproj": role.mmproj,
                    "source": role.source,
                    "exists": role.exists,
                    "mmproj_exists": role.mmproj_exists,
                    "size_bytes": role.size_bytes,
                }
                for role in self.roles
            ],
            "problems": list(self.problems),
        }


def _absolute(value: str | None, root: str | None) -> Path | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    candidate = Path(text).expanduser()
    if candidate.is_absolute():
        return candidate
    if root:
        return Path(root).expanduser() / candidate
    return candidate


def _under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def effective(home: str | Path | None = None, config_path: str | Path | None = None) -> ModelState:
    """Merge template + settings into one validated snapshot.

    Never raises for missing files: an unavailable pipeline is reported state,
    not an exception, because every surface has to render "not usable, here is
    why" anyway.
    """
    home_path = resolve_paths(home).home
    config = Path(config_path) if config_path else default_config_path()
    state = ModelState(
        settings_path=str(settings_mod.settings_path(home_path)),
        config_path=str(config),
        root=None,
        root_exists=False,
        server_exe=None,
        server_exists=False,
    )
    try:
        document = settings_mod.load(home_path)
    except EngramError as exc:
        state.problems.append({"id": "settings", "level": "error", "message": str(exc)})
        return state
    models_settings = document.get("models") or {}
    state.root = models_settings.get("root")
    if state.root:
        state.root_exists = Path(state.root).expanduser().is_dir()
        if not state.root_exists:
            state.problems.append(
                {
                    "id": "models.root",
                    "level": "warning",
                    "message": f"模型根目录不存在: {state.root}",
                }
            )
    try:
        template = load_template(config)
    except EngramError as exc:
        template = {}
        state.problems.append({"id": "template", "level": "error", "message": str(exc)})
    else:
        if not template:
            state.problems.append(
                {
                    "id": "template",
                    "level": "error",
                    "message": f"找不到 {config}（本地模型流水线未安装）",
                }
            )

    exe_value = models_settings.get("server_exe")
    exe_source = "settings"
    if exe_value is None:
        exe_value = (template.get("server") or {}).get("exe")
        exe_source = "template"
    if isinstance(exe_value, str) and exe_value.strip():
        state.server_exe = str(Path(exe_value.strip()).expanduser())
        state.server_exists = Path(state.server_exe).is_file()
        if not state.server_exists:
            state.problems.append(
                {
                    "id": "server.exe",
                    "level": "error",
                    "message": f"llama-server 不存在: {state.server_exe}",
                }
            )
    else:
        state.problems.append(
            {
                "id": "server.exe",
                "level": "error",
                "message": "未配置 llama-server 可执行文件（p3b/config.json 的 server.exe）",
            }
        )

    tpl_models = template.get("models") or {}
    overrides = models_settings.get("paths") or {}
    order: list[str] = []
    for name in list(tpl_models) + list(overrides) + list(REQUIRED_ROLES):
        if name not in order:
            order.append(name)
    for name in order:
        block = tpl_models.get(name) or {}
        override = overrides.get(name) or {}
        role = ModelRole(
            name=name,
            required=name in REQUIRED_ROLES,
            path=None,
            mmproj=None,
            source="default",
            exists=False,
            mmproj_exists=False,
            size_bytes=0,
        )
        sourced = []
        for key in MODEL_KEYS:
            if key in override:
                raw = override[key]
                source = "settings"
            elif key in block:
                raw = block[key]
                source = "template"
            else:
                raw = None
                source = "default"
            if raw is not None and str(raw).strip():
                sourced.append(source)
            resolved = _absolute(None if raw is None else str(raw), state.root)
            if resolved is None:
                continue
            exists = resolved.is_file()
            if key == "path":
                role.path = str(resolved)
                role.exists = exists
                if exists:
                    try:
                        role.size_bytes = resolved.stat().st_size
                    except OSError:
                        role.size_bytes = 0
            else:
                role.mmproj = str(resolved)
                role.mmproj_exists = exists
        role.source = sourced[0] if sourced else "default"
        state.roles.append(role)
        if role.path is None:
            if role.required:
                state.problems.append(
                    {
                        "id": f"models.paths.{role.name}",
                        "role": role.name,
                        "level": "error",
                        "message": f"p3b/config.json 缺少 {role.name} 模型配置",
                    }
                )
            continue
        if not role.exists:
            state.problems.append(
                {
                    "id": f"models.paths.{role.name}.path",
                    "role": role.name,
                    "level": "error",
                    "message": f"{role.name} 模型不存在: {role.path}",
                }
            )
        if role.mmproj and not role.mmproj_exists:
            state.problems.append(
                {
                    "id": f"models.paths.{role.name}.mmproj",
                    "role": role.name,
                    "level": "error",
                    "message": f"{role.name} 多模态投影不存在: {role.mmproj}",
                }
            )
    return state


def role_names(home: str | Path | None = None, config_path: str | Path | None = None) -> list[str]:
    """Model names a flow may reference; settings-only roles count too."""
    return effective(home, config_path).role_names()


def effective_payload(
    home: str | Path | None = None, config_path: str | Path | None = None
) -> dict[str, Any]:
    """Template with the resolved model paths baked in, ready for p3b/worker.py."""
    try:
        payload = copy.deepcopy(load_template(config_path))
    except EngramError:
        payload = {}
    state = effective(home, config_path)
    models_out: dict[str, Any] = {}
    template_models = payload.get("models") or {}
    for role in state.roles:
        if not role.path:
            continue
        block = dict(template_models.get(role.name) or {})
        block["path"] = role.path
        if role.mmproj:
            block["mmproj"] = role.mmproj
        elif "mmproj" in block:
            block["mmproj"] = ""
        models_out[role.name] = block
    payload["models"] = models_out
    if state.server_exe:
        payload.setdefault("server", {})["exe"] = state.server_exe
    return payload


# -- editing -----------------------------------------------------------------


def _clean_absolute(value: Any, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, (str, os.PathLike)):
        raise EngramError(f"{field_name} 必须是字符串或 null")
    text = str(value).strip()
    if not text:
        return None
    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        raise EngramError(f"{field_name} 必须是绝对路径: {text}")
    return str(candidate)


def _stored_form(absolute: Path, root: Path | None) -> str:
    """Absolute paths under the root are stored relative to it."""
    if root is not None and _under(absolute, root):
        return absolute.relative_to(root).as_posix()
    return str(absolute)


# -- discovery ---------------------------------------------------------------

SCAN_MAX_DEPTH = 4
SCAN_LIMIT = 4000


def scan_root(
    root: str | Path,
    *,
    max_depth: int = SCAN_MAX_DEPTH,
    limit: int = SCAN_LIMIT,
) -> dict[str, Any]:
    """List `.gguf` files under a model directory, as root-relative paths.

    The front ends offer these as dropdown options; picking one stores the
    relative form, so the whole tree can move without rewriting settings.
    """
    if not isinstance(max_depth, int) or max_depth < 0:
        raise EngramError("扫描深度必须是非负整数")
    if not isinstance(limit, int) or limit < 1:
        raise EngramError("扫描上限必须是正整数")
    base_text = _clean_absolute(root, "模型根目录")
    if base_text is None:
        raise EngramError("需要提供模型根目录")
    base = Path(base_text)
    if not base.exists():
        raise EngramError(f"模型根目录不存在：{base}")
    if not base.is_dir():
        raise EngramError(f"不是目录：{base}")

    files: list[dict[str, Any]] = []
    truncated = False

    def on_error(exc: OSError) -> None:
        raise EngramError(f"无法读取目录：{exc.filename or base}（{exc.strerror or exc}）") from exc

    for dirpath, dirnames, filenames in os.walk(base, onerror=on_error, followlinks=False):
        current = Path(dirpath)
        try:
            depth = len(current.relative_to(base).parts)
        except ValueError:  # pragma: no cover - os.walk always stays under base
            depth = 0
        if depth + 1 >= max_depth:
            dirnames[:] = []
        dirnames[:] = [
            name for name in sorted(dirnames) if not name.startswith(".") and name != "__pycache__"
        ]
        for name in sorted(filenames, key=str.lower):
            if not name.lower().endswith(".gguf"):
                continue
            absolute = current / name
            try:
                size = absolute.stat().st_size
            except OSError:
                continue
            files.append(
                {
                    "path": str(absolute),
                    "rel_path": absolute.relative_to(base).as_posix(),
                    "name": name,
                    "size_bytes": size,
                    "is_mmproj": "mmproj" in name.lower(),
                }
            )
            if len(files) >= limit:
                truncated = True
                break
        if truncated:
            break

    files.sort(key=lambda item: item["rel_path"].lower())
    return {
        "root": base_text,
        "max_depth": max_depth,
        "truncated": truncated,
        "files": files,
    }


def apply(
    home: str | Path | None = None,
    *,
    root: Any = UNSET,
    server_exe: Any = UNSET,
    role_paths: dict[str, dict[str, Any]] | None = None,
) -> tuple[ModelState, list[dict[str, Any]]]:
    """Save path overrides; returns the new snapshot and the settings diff.

    `role_paths` entries are partial: `{"path": ...}` or `{"mmproj": ...}`.
    `None` inherits the template value, `""` clears an inherited mmproj, a
    string is an override (absolute, or relative to `root`).
    """
    home_path = resolve_paths(home).home
    before = settings_mod.load(home_path)
    current = before.get("models") or {}
    try:
        template = load_template()
    except EngramError:
        template = {}
    tpl_models = template.get("models") or {}

    new_root = current.get("root") if root is UNSET else _clean_absolute(root, "models.root")
    new_exe = (
        current.get("server_exe")
        if server_exe is UNSET
        else _clean_absolute(server_exe, "models.server_exe")
    )
    root_path = Path(new_root) if new_root else None
    entries: dict[str, dict[str, Any]] = {
        name: dict(entry or {}) for name, entry in (current.get("paths") or {}).items()
    }

    for role, want in (role_paths or {}).items():
        if not isinstance(want, dict):
            raise EngramError(f"models.paths.{role} 必须是对象")
        entry = entries.setdefault(role, {})
        block = tpl_models.get(role) or {}
        for key in MODEL_KEYS:
            if key not in want:
                continue
            raw = want[key]
            if raw is None:
                entry.pop(key, None)
                continue
            if not isinstance(raw, str):
                raise EngramError(f"models.paths.{role}.{key} 必须是字符串或 null")
            text = raw.strip()
            if not text:
                if key == "path":
                    raise EngramError(f"{role} 的模型文件路径不能为空")
                # Explicitly clear an inherited projector.
                if str(block.get(key) or "").strip():
                    entry[key] = ""
                else:
                    entry.pop(key, None)
                continue
            candidate = Path(text).expanduser()
            if not candidate.is_absolute():
                if root_path is None:
                    raise EngramError(
                        f"models.paths.{role}.{key} 是相对路径但没有设置 models.root"
                    )
                candidate = root_path / candidate
            if str(block.get(key) or "").strip():
                inherited = _absolute(str(block[key]), new_root)
                if inherited is not None and inherited == candidate:
                    entry.pop(key, None)
                    continue
            entry[key] = _stored_form(candidate, root_path)
        if not entry:
            entries.pop(role, None)

    document = copy.deepcopy(before)
    document["models"] = {
        "root": new_root,
        "server_exe": new_exe,
        "paths": {name: entry for name, entry in entries.items() if entry},
    }
    saved = settings_mod.save(home_path, document, merge=False)
    state = effective(home_path)
    return state, settings_mod.diff(before, saved)


def rebase(home: str | Path | None = None, new_root: str | Path | None = None) -> tuple[ModelState, list[dict[str, Any]]]:
    """Rewrite the current effective paths relative to `new_root` (no file IO)."""
    home_path = resolve_paths(home).home
    target = _clean_absolute(new_root, "models.root")
    if target is None:
        raise EngramError("需要提供新的模型根目录")
    state = effective(home_path)
    old_root = state.root or state.common_root
    if not old_root:
        raise EngramError("当前没有可重定位的模型路径")
    old_path = Path(old_root).expanduser()
    updates: dict[str, dict[str, Any]] = {}
    for role in state.roles:
        entry: dict[str, Any] = {}
        for key, value in (("path", role.path), ("mmproj", role.mmproj)):
            if not value:
                continue
            absolute = Path(value)
            if _under(absolute, old_path):
                stored = absolute.relative_to(old_path).as_posix()
            else:
                stored = str(absolute)
            entry[key] = stored
        if entry:
            updates[role.name] = entry
    return apply(home_path, root=target, role_paths=updates)


# -- migration ---------------------------------------------------------------


@dataclass
class MigrationFile:
    role: str
    kind: str  # "path" | "mmproj"
    source: str
    target: str
    tail: str
    size: int
    action: str  # "copy" | "skip" | "conflict"

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "kind": self.kind,
            "source": self.source,
            "target": self.target,
            "tail": self.tail,
            "size": self.size,
            "action": self.action,
        }


@dataclass
class MigrationPlan:
    dest_root: str
    current_root: str | None
    files: list[MigrationFile] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    free_bytes: int | None = None

    @property
    def total_bytes(self) -> int:
        return sum(item.size for item in self.files if item.action != "skip")

    @property
    def skip_bytes(self) -> int:
        return sum(item.size for item in self.files if item.action == "skip")

    @property
    def ok(self) -> bool:
        return not self.errors and any(item.action == "copy" for item in self.files)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dest_root": self.dest_root,
            "current_root": self.current_root,
            "files": [item.to_dict() for item in self.files],
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "total_bytes": self.total_bytes,
            "skip_bytes": self.skip_bytes,
            "free_bytes": self.free_bytes,
            "ok": self.ok,
        }


def _nearest_existing(path: Path) -> Path:
    current = path
    while not current.exists() and current != current.parent:
        current = current.parent
    return current


def plan_migration(
    state: ModelState, dest_root: str | Path, *, overwrite: bool = False
) -> MigrationPlan:
    dest = _clean_absolute(dest_root, "迁移目标目录")
    if dest is None:
        raise EngramError("需要提供迁移目标目录")
    dest_path = Path(dest).expanduser()
    current_root = state.root or state.common_root
    plan = MigrationPlan(dest_root=str(dest_path), current_root=current_root)
    if current_root and Path(current_root).expanduser() == dest_path:
        plan.errors.append("目标目录与当前模型根目录相同")
    if dest_path.exists() and not dest_path.is_dir():
        plan.errors.append(f"目标不是目录: {dest_path}")
    current_path = Path(current_root).expanduser() if current_root else None
    seen: set[str] = set()
    for role in state.roles:
        for kind, value in (("path", role.path), ("mmproj", role.mmproj)):
            if not value:
                continue
            source = Path(value)
            if not source.is_file():
                continue
            if str(source) in seen:
                continue
            seen.add(str(source))
            tail: str
            if current_path is not None and _under(source, current_path):
                tail = source.relative_to(current_path).as_posix()
            else:
                tail = source.name
                plan.warnings.append(
                    f"{role.name} 的 {kind} 不在当前模型根目录下，按文件名迁移: {source}"
                )
            target = dest_path / Path(tail)
            size = source.stat().st_size
            action = "copy"
            if target.exists():
                if target.stat().st_size == size:
                    action = "skip"
                elif overwrite:
                    action = "copy"
                else:
                    plan.errors.append(f"目标文件已存在且大小不同: {target}（用 --overwrite 覆盖）")
                    action = "conflict"
            plan.files.append(
                MigrationFile(
                    role=role.name,
                    kind=kind,
                    source=str(source),
                    target=str(target),
                    tail=tail,
                    size=size,
                    action=action,
                )
            )
    if not plan.files:
        plan.errors.append("没有找到可迁移的模型文件")
    holder = _nearest_existing(dest_path)
    try:
        plan.free_bytes = shutil.disk_usage(holder).free
    except OSError:
        plan.free_bytes = None
    if plan.free_bytes is not None and plan.total_bytes > plan.free_bytes:
        plan.errors.append(
            f"目标磁盘空间不足：需要 {human_bytes(plan.total_bytes)}，"
            f"可用 {human_bytes(plan.free_bytes)}"
        )
    return plan


def _copy_with_progress(source: Path, target: Path, progress: Progress | None,
                        done: int, total: int) -> int:
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    try:
        with open(source, "rb") as src, open(part, "wb") as dst:
            while True:
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                dst.write(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total, target.name)
        if part.stat().st_size != source.stat().st_size:
            raise EngramError(f"复制后大小不一致: {source} → {target}")
        os.replace(part, target)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return done


def migrate(
    plan: MigrationPlan,
    home: str | Path | None = None,
    *,
    move: bool = False,
    progress: Progress | None = None,
) -> dict[str, Any]:
    """Copy the planned files, repoint settings, optionally delete the sources."""
    home_path = resolve_paths(home).home
    report: dict[str, Any] = {
        "status": "failed",
        "dest_root": plan.dest_root,
        "current_root": plan.current_root,
        "files_total": len(plan.files),
        "files_done": 0,
        "bytes_total": plan.total_bytes,
        "bytes_done": 0,
        "current": "",
        "error": "",
        "deleted": [],
        "kept": [],
    }
    if plan.errors:
        report["error"] = "；".join(plan.errors)
        return report
    total = plan.total_bytes
    done = 0
    tails: dict[str, dict[str, str]] = {}
    try:
        for item in plan.files:
            report["current"] = Path(item.target).name
            if progress is not None:
                progress(done, total, report["current"])
            if item.action == "copy":
                done = _copy_with_progress(
                    Path(item.source), Path(item.target), progress, done, total
                )
            tails.setdefault(item.role, {})[item.kind] = item.tail
            report["files_done"] += 1
        document = settings_mod.load(home_path)
        current = document.get("models") or {}
        entries = {name: dict(entry) for name, entry in (current.get("paths") or {}).items()}
        for role, want in tails.items():
            entries.setdefault(role, {}).update(want)
        document["models"] = {
            "root": plan.dest_root,
            "server_exe": current.get("server_exe"),
            "paths": {name: entry for name, entry in entries.items() if entry},
        }
        settings_mod.save(home_path, document, merge=False)
        report["bytes_done"] = done
        report["status"] = "done"
        if move:
            for item in plan.files:
                source = Path(item.source)
                try:
                    source.unlink()
                    report["deleted"].append(str(source))
                except FileNotFoundError:
                    report["deleted"].append(str(source))
                except OSError as exc:
                    report["kept"].append(f"{source}（{exc}）")
    except BaseException as exc:
        report["status"] = "failed"
        report["error"] = f"迁移失败：{exc}（设置未改动；已复制的文件保留，可直接重试）"
        report["bytes_done"] = done
        if isinstance(exc, KeyboardInterrupt):
            raise
    return report
