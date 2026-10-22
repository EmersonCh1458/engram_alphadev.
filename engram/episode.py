"""Immutable, content-addressed episode store.

An episode is a JSONL file. Its name is derived from its bytes, so the same
content always maps to the same id and a file is never rewritten once it
exists. The evidence gate in `store.py` points back here.

Files are written as UTF-8 bytes with `\n` line endings and replaced
atomically, so Windows CRLF conversion can never change the content hash.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from .config import EngramPaths, atomic_write_bytes
from .model import EngramError, canonical_json, text_hash

EPISODE_PREFIX = "ep_"
HASH_LEN = 16


def normalize_text(text: str) -> str:
    """Normalize line endings and guarantee exactly one trailing newline."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.endswith("\n"):
        normalized += "\n"
    return normalized


class EpisodeStore:
    def __init__(self, paths: EngramPaths) -> None:
        self.paths = paths
        self.root = paths.episodes

    @staticmethod
    def id_for_text(text: str) -> str:
        return EPISODE_PREFIX + text_hash(normalize_text(text))[:HASH_LEN]

    @staticmethod
    def id_for_hash(normalized_text: str) -> str:
        return text_hash(normalized_text)[:HASH_LEN]

    def _path(self, episode_id: str) -> Path:
        if (
            not episode_id.startswith(EPISODE_PREFIX)
            or len(episode_id) != len(EPISODE_PREFIX) + HASH_LEN
            or any(ch not in "0123456789abcdef" for ch in episode_id[len(EPISODE_PREFIX):])
        ):
            raise EngramError(f"非法 episode id: {episode_id}")
        digest = episode_id[len(EPISODE_PREFIX):]
        return self.root / digest[:2] / f"{episode_id}.jsonl"

    def put_text(self, text: str) -> str:
        normalized = normalize_text(text)
        self._validate_lines(normalized)
        if not any(line.strip() for line in normalized.split("\n")):
            raise EngramError("episode 不能为空：至少需要一行 JSON 对象")
        episode_id = EPISODE_PREFIX + self.id_for_hash(normalized)
        path = self._path(episode_id)
        if path.exists():
            return episode_id
        atomic_write_bytes(path, normalized.encode("utf-8"))
        return episode_id

    def put_records(self, records: Iterable[dict]) -> str:
        lines: list[str] = []
        for record in records:
            if not isinstance(record, dict):
                raise EngramError("episode 记录必须是 JSON 对象")
            lines.append(canonical_json(record))
        return self.put_text("\n".join(lines) + "\n")

    def _validate_lines(self, text: str) -> None:
        for number, line in enumerate(text.split("\n"), start=1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except ValueError as exc:
                raise EngramError(f"episode 第 {number} 行不是合法 JSON: {exc}") from exc
            if not isinstance(value, dict):
                raise EngramError(f"episode 第 {number} 行不是 JSON 对象")

    def exists(self, episode_id: str) -> bool:
        return self._path(episode_id).exists()

    def text(self, episode_id: str) -> str:
        path = self._path(episode_id)
        if not path.exists():
            raise EngramError(f"episode 不存在: {episode_id}")
        return path.read_text(encoding="utf-8")

    def lines(self, episode_id: str) -> list[str]:
        return [line for line in self.text(episode_id).split("\n") if line.strip()]
