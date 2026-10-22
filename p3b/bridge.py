"""Bridge to the Engram store: read a snapshot, write through the CLI.

The worker never opens the live database for writing. It reads a `VACUUM INTO`
snapshot (the same mechanism `engram sleep` uses) and performs every write by
calling the `engram` CLI, so evidence gating and proposal review stay in one
place.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

REPO_ROOT = Path(__file__).resolve().parents[1]


def cli(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    """Invoke the engram CLI with the repo importable.

    The worker lives in `p3b/`, so `python -m engram` resolved from the parent
    directory would not find the package; PYTHONPATH pins it explicitly.
    """
    command = [sys.executable, "-m", "engram", *args]
    env = dict(**__import__("os").environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + (
        ";" + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    return subprocess.run(
        command,
        input=stdin,
        text=True,
        encoding="utf-8",
        capture_output=True,
        cwd=REPO_ROOT,
        env=env,
    )


class StoreBridge:
    def __init__(self, db_path: Path, *, cli_home: Path | None = None) -> None:
        self.db_path = db_path
        self.cli_home = cli_home or db_path.parent
        self._tmp: tempfile.TemporaryDirectory | None = None
        self._snapshot: sqlite3.Connection | None = None

    # -- snapshot -------------------------------------------------------
    def open_snapshot(self) -> sqlite3.Connection:
        self._tmp = tempfile.TemporaryDirectory(prefix="p3b-")
        target = Path(self._tmp.name) / "snap.db"
        source = sqlite3.connect(str(self.db_path))
        try:
            source.execute(f"VACUUM INTO '{str(target).replace(chr(39), chr(39) * 2)}'")
        finally:
            source.close()
        conn = sqlite3.connect(str(target))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        self._snapshot = conn
        return conn

    def close(self) -> None:
        if self._snapshot is not None:
            self._snapshot.close()
            self._snapshot = None
        if self._tmp is not None:
            self._tmp.cleanup()
            self._tmp = None

    @contextmanager
    def snapshot(self) -> Iterator[sqlite3.Connection]:
        conn = self.open_snapshot()
        try:
            yield conn
        finally:
            self.close()

    # -- reads ----------------------------------------------------------
    def experiences(self, conn: sqlite3.Connection, *, after: tuple[str, str] | None = None,
                    limit: int = 20, host: str | None = None) -> list[dict[str, Any]]:
        clauses = ["type = 'experience'"]
        params: list[Any] = []
        if host:
            clauses.append("host = ?")
            params.append(host)
        if after:
            clauses.append("(updated_at > ? OR (updated_at = ? AND id > ?))")
            params.extend([after[0], after[0], after[1]])
        params.append(limit)
        rows = conn.execute(
            "SELECT * FROM node WHERE " + " AND ".join(clauses)
            + " ORDER BY updated_at, id LIMIT ?",
            params,
        ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["body"] = json.loads(item["body"])
            result.append(item)
        return result

    def episodes_for(self, conn: sqlite3.Connection, node_id: str) -> list[str]:
        rows = conn.execute(
            "SELECT DISTINCT episode_id FROM node_evidence WHERE node_id = ?", (node_id,)
        ).fetchall()
        return [str(row[0]) for row in rows]

    def experiences_in_pool(
        self, conn: sqlite3.Connection, *, limit: int = 8
    ) -> list[dict[str, Any]]:
        """Only the experiences a tagging run marked `worth_sleep` and pending.

        This is what keeps a night's work proportional to what was chosen,
        instead of re-summarising every session that ever existed.
        """
        rows = conn.execute(
            "SELECT n.* FROM sleep_pool p JOIN node n ON n.id = p.experience_id"
            " WHERE p.state = 'pending' AND p.tag = 'worth_sleep'"
            " ORDER BY p.created_at, p.id LIMIT ?",
            (limit,),
        ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["body"] = json.loads(item["body"])
            result.append(item)
        return result

    def pool_entry_for(self, conn: sqlite3.Connection, experience_id: str) -> dict[str, Any] | None:
        row = conn.execute(
            "SELECT * FROM sleep_pool WHERE experience_id = ?", (experience_id,)
        ).fetchone()
        return dict(row) if row else None

    def pool_entries(self, conn: sqlite3.Connection) -> list[dict[str, Any]]:
        """Every pool row, keyed lookup left to the caller."""
        rows = conn.execute("SELECT * FROM sleep_pool").fetchall()
        return [dict(row) for row in rows]

    def active_nodes(self, conn: sqlite3.Connection, *, limit: int = 40) -> list[dict[str, Any]]:
        placeholders = ",".join("?" for _ in DEAD)
        rows = conn.execute(
            "SELECT id, type, status, title FROM node"
            f" WHERE type NOT IN ('persona','persona_overlay') AND status NOT IN ({placeholders})"
            " ORDER BY updated_at DESC LIMIT ?",
            (*DEAD, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    # -- writes (via CLI) -----------------------------------------------
    def episode_text(self, episode_id: str) -> str:
        proc = cli("--home", str(self.cli_home), "episode", "show", episode_id, "--json")
        if proc.returncode != 0:
            return ""
        try:
            payload = json.loads(proc.stdout)
        except ValueError:
            return ""
        return "\n".join(payload.get("lines", []))

    def episode_images(self, episode_id: str, *, limit: int = 2) -> list[str]:
        """Base64 images carried by an episode, oldest first.

        Only `user` records carry images; tool results and assistant messages
        never do, so scanning just those keeps this cheap.
        """
        proc = cli("--home", str(self.cli_home), "episode", "show", episode_id, "--json")
        if proc.returncode != 0:
            return []
        try:
            payload = json.loads(proc.stdout)
        except ValueError:
            return []
        found: list[str] = []
        for line in payload.get("lines", []):
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict) or record.get("kind") != "user":
                continue
            for image in record.get("images") or []:
                data = image.get("data") if isinstance(image, dict) else None
                if isinstance(data, str) and data:
                    found.append(data)
                    if len(found) >= limit:
                        return found
        return found

    def remember(
        self,
        node_type: str,
        body: dict[str, Any],
        *,
        episode_text: str,
        quote: str,
        host: str | None = None,
        status: str = "draft",
    ) -> dict[str, Any]:
        # `--input` and `--episode` cannot both read stdin, so the episode goes
        # through a temp file and stdin carries only the node body.
        with tempfile.NamedTemporaryFile(
            "w", suffix=".jsonl", delete=False, encoding="utf-8", newline="\n"
        ) as handle:
            handle.write(episode_text if episode_text.endswith("\n") else episode_text + "\n")
            episode_path = handle.name
        try:
            proc = cli(
                "--home", str(self.cli_home), "remember",
                "--type", node_type,
                "--input", "-",
                "--episode", episode_path,
                "--quote", quote,
                "--status", status,
                "--json",
                *(["--host", host] if host else []),
                stdin=json.dumps(body, ensure_ascii=False),
            )
        finally:
            Path(episode_path).unlink(missing_ok=True)
        if proc.returncode != 0:
            return {"ok": False, "error": (proc.stderr or "").strip()[:300]}
        return {"ok": True, "payload": json.loads(proc.stdout)}


DEAD = ("deprecated", "superseded", "expired", "rejected")
