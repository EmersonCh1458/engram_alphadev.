"""Publication: write the persona managed block into a host-native file.

Invariants (they are the P4 gate, so they are enforced in one place):

* **Block-external bytes never change.** The rewrite is a splice of the
  region between the BEGIN/END markers; everything before and after is copied
  byte for byte.
* **Encoding and line endings are preserved.** A CRLF file is written back as
  CRLF, a BOM file keeps its BOM, and a file we cannot decode as UTF-8 is
  refused instead of being mangled.
* **Idempotent.** Publishing the same persona version twice produces no diff.
* **CAS.** `apply()` takes the content hash observed by `plan()`; if the file
  changed in between it refuses instead of clobbering.
* **Backups.** The previous bytes are written next to the file before the
  atomic replace, so a bad publish can always be rolled back by hand.

Nothing here infers a path for you: the caller passes the target file, or the
registry supplies a *candidate*, and the file must already exist. Creating a
host config file on the user's behalf is not something a memory tool should do.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import atomic_write_bytes
from .hosts import PERSONA_TAG, PERSONA_TARGETS, SUPPORTED_PERSONA_HOSTS
from .model import EngramError
from .persona import render_text

UTF8_BOM = "\ufeff"

# Candidate host-native persona files. These are *candidates*: a missing file
# is never created, because guessing where a host keeps its identity text and
# then writing there is how memories get corrupted.
# The registry in `hosts.py` is the single owner of host-native paths; this
# name stays for the persona publish flow (verified global instruction files).
HOST_TARGETS: dict[str, str] = dict(PERSONA_TARGETS)

BOM = b"\xef\xbb\xbf"

SUPPORTED_HOSTS = tuple(SUPPORTED_PERSONA_HOSTS)


@dataclass(frozen=True)
class PublishPlan:
    target: Path
    before_hash: str
    after_bytes: bytes
    changed: bool
    created: bool
    block_hash: str
    mode: str
    version: int
    newline: str

    def summary(self) -> dict[str, Any]:
        return {
            "target": str(self.target),
            "before_hash": self.before_hash,
            "changed": self.changed,
            "created": self.created,
            "block_hash": self.block_hash,
            "mode": self.mode,
            "version": self.version,
            "newline": "crlf" if self.newline == "\r\n" else "lf",
        }


def candidate_target(host: str) -> Path | None:
    template = HOST_TARGETS.get(host)
    return Path(template).expanduser() if template else None


def content_hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


# -- cross-process write lock -----------------------------------------
LOCK_SUFFIX = ".engram.lock"
LOCK_STALE_SECONDS = 600


def lock_path(target: Path) -> Path:
    return target.with_name(f".{target.name}{LOCK_SUFFIX}")


class PublishLock:
    """Exclusive create-file lock, held only while one publish runs.

    A crashed process leaves the lock file behind, so a lock older than
    `LOCK_STALE_SECONDS` is treated as stale and replaced; the file records
    pid and start time so the operator can see who held it.
    """

    def __init__(self, target: Path, *, stale_seconds: int = LOCK_STALE_SECONDS) -> None:
        self.path = lock_path(target)
        self.stale_seconds = stale_seconds
        self._held = False

    def __enter__(self) -> "PublishLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline_payload = json.dumps(
            {"pid": os.getpid(), "at": time.time()}, ensure_ascii=False
        ).encode("utf-8")
        for attempt in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if attempt == 0 and self._is_stale():
                    try:
                        self.path.unlink()
                    except OSError:
                        pass
                    continue
                holder = ""
                try:
                    holder = self.path.read_text(encoding="utf-8").strip()
                except OSError:
                    pass
                raise EngramError(
                    f"另一个 engram 正在发布 {self.path.name}（锁持有者 {holder or '未知'}）："
                    "等它结束；若是崩溃残留，删除该锁文件或等待自动过期"
                ) from None
            try:
                os.write(fd, deadline_payload)
            finally:
                os.close(fd)
            self._held = True
            return self
        raise EngramError(f"无法获取发布锁：{self.path}")

    def _is_stale(self) -> bool:
        try:
            age = time.time() - self.path.stat().st_mtime
        except OSError:
            return False
        return age > self.stale_seconds

    def __exit__(self, *exc_info: object) -> bool:
        if self._held:
            try:
                self.path.unlink()
            except OSError:
                pass
            self._held = False
        return False


def detect_newline(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


BLOCK_MARKER = "<!-- {edge} ENGRAM {tag}: {host} -->"


def _markers(host: str, tag: str = PERSONA_TAG) -> tuple[str, str]:
    """The two marker lines for one managed block.

    `PERSONA` is the original block; `PROTOCOL` is written by `engram install`.
    Both use the same splice/verify machinery so there is one block owner.
    """
    return (
        BLOCK_MARKER.format(edge="BEGIN", tag=tag, host=host),
        BLOCK_MARKER.format(edge="END", tag=tag, host=host),
    )


def managed_block(
    rendered: str, host: str, newline: str = "\n", *, tag: str = PERSONA_TAG
) -> str:
    """The managed block, always terminated by exactly one newline.

    A block that does not end with a newline would glue whatever follows it
    (or the next publish) onto the END marker line.
    """
    begin, end = _markers(host, tag)
    body = rendered.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    lines = body.split("\n")
    block = begin + "\n" + "\n".join(lines) + "\n" + end + "\n"
    if newline != "\n":
        block = block.replace("\n", newline)
    return block


def _locate(text: str, host: str, *, tag: str = PERSONA_TAG) -> tuple[int, int] | None:
    """Return the [start, end) span covering BEGIN..END, plus its trailing
    newline if there is one. Including the newline is what keeps a second
    publish byte-identical: otherwise the old terminator survives the splice.
    """
    begin, end = _markers(host, tag)
    start = text.find(begin)
    if start < 0:
        return None
    stop = text.find(end, start)
    if stop < 0:
        return None
    stop += len(end)
    if text.startswith("\r\n", stop):
        stop += 2
    elif text.startswith("\n", stop):
        stop += 1
    return start, stop


def splice(original: str, block: str, host: str, *, tag: str = PERSONA_TAG) -> str:
    """Replace the existing managed block, or append one. Nothing else moves.

    A BEGIN marker with no matching END means the file was hand-edited or
    corrupted; inserting a second block would silently multiply identities,
    so that case is refused.
    """
    begin, end = _markers(host, tag)
    begin_count = original.count(begin)
    end_count = original.count(end)
    span = _locate(original, host, tag=tag)
    if span is None:
        if begin_count or end_count:
            raise EngramError(
                f"文件里有不完整的受管块标记（BEGIN {begin_count} 个 / END {end_count} 个）："
                "请先手工修复或删除残留标记，Engram 不会插入第二个块"
            )
        if original == "":
            return block
        # The block starts on its own line: if the original does not end with
        # a newline, add exactly one separator. This is the only byte ever
        # added outside the block, and it is what keeps re-publish idempotent.
        if original.endswith("\n"):
            return original + block
        return original + detect_newline(original) + block
    if begin_count > 1 or end_count > 1:
        raise EngramError(
            f"文件里有多个受管块（BEGIN {begin_count} 个 / END {end_count} 个）："
            "请先手工合并，Engram 只维护一个块"
        )
    start, stop = span
    return original[:start] + block + original[stop:]


def plan(
    store: Any,
    host: str,
    *,
    target: str | Path | None = None,
    mode: str | None = None,
    overlay: dict[str, Any] | None = None,
) -> PublishPlan:
    from . import persona as persona_module

    path = Path(target).expanduser() if target else candidate_target(host)
    if path is None:
        raise EngramError(
            f"宿主 {host} 没有已知的原生面路径：请用 --target 指定文件"
        )
    exists = path.exists()
    if not exists:
        raise EngramError(
            f"目标文件不存在：{path}\n"
            "Engram 不会替你创建宿主配置文件（创建后宿主的行为未经你确认）。"
            "确认这是你要写入的位置后，先手动建一个空文件或改 --target。"
        )
    if exists:
        raw = path.read_bytes()
    else:
        raw = b""
    before_hash = content_hash_bytes(raw)
    had_bom = raw.startswith(BOM)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise EngramError(f"目标文件不是 UTF-8 文本，拒绝改写：{path}") from exc
    newline = detect_newline(text)

    editing = persona_module.persona_for_edit(store, host)
    persona_status = str(editing.get("status") or "")
    if persona_status != "active":
        # publish is the step that hands the persona to a live host: a draft is
        # a normal authoring state, but writing it here would make unconfirmed
        # text live and silently beat the user's three-step confirm.
        raise EngramError(
            f"persona {editing['id']} 状态是 {persona_status}，没有生效："
            "publish 只写入 active 的人格；先在控制台「人格」页启用"
            f"（engram persona activate --host {host}）"
        )
    state = persona_module.resolve(store, host)
    persona_module.validate_persona_text(state.persona["body"])
    effective_mode = mode or state.mode
    version = state.version or 1
    rendered = render_text(
        state.persona, mode=effective_mode, overlay=overlay or state.overlay, version=version
    )
    block = managed_block(rendered, host, newline)
    after_text = splice(text, block, host)
    after_bytes = after_text.encode("utf-8")
    if had_bom:
        after_bytes = BOM + after_bytes
    return PublishPlan(
        target=path,
        before_hash=before_hash,
        after_bytes=after_bytes,
        changed=after_bytes != raw,
        created=not exists,
        block_hash=data_hash(block),
        mode=effective_mode,
        version=version,
        newline=newline,
    )


def data_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _readonly(target: Path) -> bool:
    """Windows read-only attribute (or a mode with no owner write bit).

    Measured on this platform: `os.replace` onto a read-only target fails with
    WinError 5, so this check exists to produce an actionable message instead
    of a raw PermissionError - not to protect the OS from us.
    """
    try:
        mode = target.stat().st_mode
    except OSError:
        return False
    if not mode & 0o200:
        return True
    return not os.access(target, os.W_OK)


def backup_files(target: Path) -> list[Path]:
    return sorted(target.parent.glob(f"{target.name}.engram-backup-*"))


def backup_for(target: Path, before_hash: str) -> Path:
    return target.with_name(f"{target.name}.engram-backup-{before_hash}")


def _restore_origin(target: Path, original: bytes | None) -> bool:
    """Put the pre-publish bytes back after a failed read-back check.

    Returns False when even the restore failed; the caller still raises the
    original error and the backup file left on disk stays available for
    `engram publish rollback`.
    """
    try:
        if original is None:
            target.unlink(missing_ok=True)
        else:
            atomic_write_bytes(target, original)
        return True
    except Exception:  # noqa: BLE001 - reported in the raised message, not hidden
        return False


def apply(
    store: Any,
    plan_obj: PublishPlan,
    *,
    expected_hash: str | None = None,
) -> dict[str, Any]:
    """Write the plan under a cross-process lock, with CAS and a backup."""
    target = plan_obj.target
    if target.exists() and _readonly(target):
        raise EngramError(
            f"目标文件是只读的：{target}；请先去掉只读属性（Attrib -R / chmod +w）再发布"
        )
    backup: Path | None = None
    detail: dict[str, Any] = {}
    with PublishLock(target):
        expected = expected_hash or plan_obj.before_hash
        current = (
            content_hash_bytes(target.read_bytes())
            if target.exists()
            else content_hash_bytes(b"")
        )
        if current != expected:
            raise EngramError(
                f"文件在规划之后被改动（CAS 失败）：{target}；重新运行 publish 生成新计划"
            )
        if not plan_obj.changed:
            return {
                "status": "unchanged",
                "target": str(target),
                "block_hash": plan_obj.block_hash,
            }

        original: bytes | None = None
        if target.exists():
            original = target.read_bytes()
            backup = backup_for(target, plan_obj.before_hash)
            atomic_write_bytes(backup, original)
        atomic_write_bytes(target, plan_obj.after_bytes)
        written = content_hash_bytes(target.read_bytes())
        if written != content_hash_bytes(plan_obj.after_bytes):
            # A mismatch means something else wrote/rewrote the target between
            # our write and the read-back. Leaving the half-applied file (and a
            # managed block the user never confirmed) is worse than failing:
            # restore the exact pre-publish bytes, then raise.
            restored = _restore_origin(target, original)
            raise EngramError(
                f"写入后回读不一致：{target}（文件可能被其它程序改写）"
                + (
                    "；已恢复发布前的字节"
                    if restored
                    else "；自动恢复失败，请用 engram publish rollback 恢复"
                )
            )
        detail = {
            "block_hash": plan_obj.block_hash,
            "mode": plan_obj.mode,
            "version": plan_obj.version,
            "before": plan_obj.before_hash,
            "after": written,
            "backup": backup.name if backup else None,
        }
    # The audit row is outside the lock on purpose: it opens its own write
    # transaction, and a busy access_log must neither hold the cross-process
    # publish lock nor fail a write that already landed. Best effort by
    # contract - the file is the deliverable, the row is telemetry.
    try:
        store.log_access("publish", str(target), detail)
    except Exception:  # noqa: BLE001 - audit is best effort, the write succeeded
        pass
    return {
        "status": "published",
        "target": str(target),
        "block_hash": plan_obj.block_hash,
        "backup": str(backup) if backup else None,
        "created": plan_obj.created,
    }


def rollback(store: Any, target: str | Path, *, to: str | None = None) -> dict[str, Any]:
    """Restore the target from a backup left by the most recent publish.

    This restores *file bytes*, not a persona version: a rollback is for
    undoing an unwanted write, while going back to an older persona is
    `persona set` + publish.
    """
    path = Path(target).expanduser()
    candidates = backup_files(path)
    if not candidates:
        raise EngramError(f"没有找到备份：{path.with_name(path.name + '.engram-backup-*')}")
    if to:
        chosen = backup_for(path, to)
        if not chosen.exists():
            names = ", ".join(item.name for item in candidates[-5:])
            raise EngramError(f"没有 hash 为 {to} 的备份；最近的有：{names}")
    else:
        chosen = candidates[-1]
    restored = chosen.read_bytes()
    if path.exists() and _readonly(path):
        raise EngramError(f"目标文件是只读的，无法回滚：{path}")
    with PublishLock(path):
        current = (
            content_hash_bytes(path.read_bytes())
            if path.exists()
            else content_hash_bytes(b"")
        )
        atomic_write_bytes(path, restored)
        store.log_access(
            "rollback",
            str(path),
            {
                "from": current,
                "to": content_hash_bytes(restored),
                "backup": chosen.name,
            },
        )
        chosen.unlink(missing_ok=True)
    return {
        "status": "rolled_back",
        "target": str(path),
        "restored_hash": content_hash_bytes(restored),
        "removed_backup": chosen.name,
        "remaining_backups": len(backup_files(path)),
    }


def verify_file(store: Any, host: str, path: str | Path) -> dict[str, Any]:
    """Read the file back and compare its managed block with a fresh render."""
    from . import persona as persona_module

    target = Path(path).expanduser()
    if not target.exists():
        raise EngramError(f"目标文件不存在：{target}")
    raw = target.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise EngramError(f"目标文件不是 UTF-8 文本：{target}") from exc
    result = persona_module.verify_text(store, host, text)
    span = _locate(text, host)
    result["target"] = str(target)
    result["bytes"] = len(raw)
    result["block_found"] = span is not None
    if span is not None:
        body_start = span[0] + len(_markers(host)[0])
        result["block_hash"] = data_hash(text[body_start:span[1]])
    else:
        result["block_hash"] = None
    return result


def block_external_text(text: str, host: str, *, tag: str = PERSONA_TAG) -> str:
    """Everything outside the managed block, for zero-diff comparisons.

    `_locate` covers the block plus its trailing newline, so this is a pure
    removal. The separator inserted before BEGIN, when the original did not
    end with a newline, stays part of the surrounding text; callers comparing
    before/after should compare that one inserted newline explicitly.
    """
    span = _locate(text, host, tag=tag)
    if span is None:
        return text
    start, stop = span
    return text[:start] + text[stop:]
