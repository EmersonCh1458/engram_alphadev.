"""Graph core: nodes, edges, evidence, lexical lookup and explain.

Design rules enforced here:

* A node that cannot quote an episode never leaves `draft`.
* `add_evidence` refuses quotes that are not literally present in the episode.
* Every write goes through a short `BEGIN IMMEDIATE` transaction (single
  writer per database, per the plan).
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

from .config import EngramPaths, resolve_paths
from .db import connect, ensure_schema
from .episode import EpisodeStore
from .model import (
    DEAD_STATUSES,
    EngramError,
    content_hash,
    new_id,
    node_text,
    node_title,
    now_iso,
    requires_evidence,
    validate_body,
    validate_host,
    validate_mode,
    validate_node_type,
    validate_relation,
    validate_scope,
    validate_status,
)

EDGE_DIRECTIONS = ("out", "in", "both")

# Persona is delivered as a fixed anchor block, never through retrieval; and
# dead nodes must not come back as recall candidates.
RECALL_EXCLUDED_TYPES = ("persona", "persona_overlay")
RECALL_DEAD_STATUSES = DEAD_STATUSES

# The FTS5 index is `tokenize='trigram'`, so three characters is the smallest
# string it can match at all. A long CJK sentence is never one stored phrase;
# splitting it into 3-character windows is what makes fallback recall possible.
CJK_WINDOW = 3
# A cap keeps the OR expression bounded; sampling keeps the whole sentence
# covered instead of only its first window.
FUZZY_WINDOW_CAP = 40


def _is_cjk_ideograph(char: str) -> bool:
    """True for CJK ideographs (the runs `cjk_windows` slices).

    Punctuation, kana and full-width Latin deliberately break a run: they are
    not what a trigram match over stored body text should be built from.
    """
    code = ord(char)
    return (
        0x3400 <= code <= 0x4DBF  # CJK Unified Ideographs Extension A
        or 0x4E00 <= code <= 0x9FFF  # CJK Unified Ideographs
        or 0xF900 <= code <= 0xFAFF  # CJK Compatibility Ideographs
        or 0x20000 <= code <= 0x2FA1F  # Extensions B..F and Compatibility Supplement
    )


def cjk_windows(
    text: str, *, size: int = CJK_WINDOW, cap: int = FUZZY_WINDOW_CAP
) -> list[str]:
    """Sliding `size`-character windows over each run of CJK ideographs.

    Windows are deduplicated in first-seen order. When there are more than
    `cap`, the surviving windows are sampled at an even stride so the tail of
    a long sentence is covered too; taking the first `cap` would only ever
    describe the opening clause.

    Returns [] when there is no CJK text or the window is shorter than two
    characters: a single character is exactly what trigram FTS cannot match.
    """
    size = int(size)
    cap = int(cap)
    if size < 2 or cap < 1:
        return []
    windows: list[str] = []
    seen: set[str] = set()

    def collect(chars: list[str]) -> None:
        for start in range(len(chars) - size + 1):
            window = "".join(chars[start : start + size])
            if window not in seen:
                seen.add(window)
                windows.append(window)

    run: list[str] = []
    for char in str(text or ""):
        if _is_cjk_ideograph(char):
            run.append(char)
            continue
        if run:
            collect(run)
            run = []
    if run:
        collect(run)
    if len(windows) <= cap:
        return windows
    if cap == 1:
        return [windows[len(windows) // 2]]
    step = (len(windows) - 1) / (cap - 1)
    return [windows[round(index * step)] for index in range(cap)]


def _recall_filter_sql() -> tuple[str, list[Any]]:
    """The node-level guard shared by every recall candidate query.

    One definition so `candidate_ids_with_meta` and `fuzzy_candidate_ids`
    cannot drift: persona nodes never enter retrieval and dead nodes never
    come back.
    """
    filters = (
        " AND n.type NOT IN ({types})"
        " AND n.status NOT IN ({statuses})".format(
            types=",".join("?" for _ in RECALL_EXCLUDED_TYPES),
            statuses=",".join("?" for _ in RECALL_DEAD_STATUSES),
        )
    )
    return filters, [*RECALL_EXCLUDED_TYPES, *RECALL_DEAD_STATUSES]


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# Punctuation that never carries meaning on its own. Quotes are stripped from
# whole tokens (a quoted phrase is prose, not FTS syntax), edge punctuation is
# trimmed so `"rollback cache",` and `rollback cache` agree, and the leading
# `-`/`+` of a pasted token is dropped so it cannot read as FTS NOT syntax.
_QUERY_EDGE_CHARS = "\"'`“”‘’()[]{}<>«»「」『』《》，。、；;：:！？!?.,…·—–-+*/\\|=~#^&@$"


def normalize_query(text: str) -> list[str]:
    """Split a user query into FTS-safe terms, shared by every lookup path.

    The previous `text.split()` kept the quotes, so `"rollback cache"` became
    the single phrase token `"rollback cache"` and matched zero rows. The same
    splitter also turned a dash-prefixed token into FTS `NOT` syntax and raised
    `fts5: syntax error`. One normalizer keeps `find`, candidate generation and
    recall consistent:

    * quotes are removed, so a quoted phrase behaves like its words;
    * leading FTS operators (`-`, `+`) are dropped;
    * pure-punctuation fragments are discarded (`%` and `_` are kept: they are
      literal characters in a search - the LIKE path escapes them);
    * duplicates are deduplicated case-insensitively, terms lowercased.

    Returns [] when nothing searchable remains; callers raise the user-facing
    "nothing to search" error.
    """
    terms: list[str] = []
    seen: set[str] = set()
    for fragment in str(text or "").split():
        term = fragment.strip(_QUERY_EDGE_CHARS).lstrip("+-").strip(_QUERY_EDGE_CHARS)
        if not term or not any(
            ch.isalnum() or ch in "%_" or _is_cjk_ideograph(ch) for ch in term
        ):
            continue
        term = term.lower()
        if term in seen:
            continue
        seen.add(term)
        terms.append(term)
    return terms


def _row_to_node(row: sqlite3.Row) -> dict[str, Any]:
    node = dict(row)
    node["body"] = json.loads(node["body"])
    return node


class Store:
    def __init__(self, paths: EngramPaths | None = None) -> None:
        self.paths = paths or resolve_paths()
        self.conn = connect(self.paths.db)
        try:
            ensure_schema(self.conn)
        except BaseException:
            # A rejected (too new) database must not leave the connection and
            # its WAL file open behind the exception.
            self.conn.close()
            raise
        self.episodes = EpisodeStore(self.paths)
        self._tx_depth = 0
        self._closed = False

    # -- lifecycle -----------------------------------------------------
    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.conn.close()
        except sqlite3.Error:
            pass

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc_info: object) -> bool:
        self.close()
        return False

    @contextmanager
    def tx(self) -> Iterator["Store"]:
        """BEGIN IMMEDIATE for the outer scope, SAVEPOINT for nested ones.

        Nested scopes are real savepoints: if an inner block fails and the
        caller swallows the error, its writes are undone instead of leaking
        into the outer commit.

        `_tx_depth` records *committed* nesting, not attempted nesting: it is
        restored only after COMMIT/RELEASE returns. Decrementing before the
        commit meant a failed COMMIT (disk full, a deferred foreign key, a
        busy database) left the counter one too deep, so every later `tx()`
        took the SAVEPOINT branch and never opened a real transaction.
        """
        depth = self._tx_depth
        savepoint = f"engram_sp_{depth}"
        if depth == 0:
            self.conn.execute("BEGIN IMMEDIATE")
        else:
            self.conn.execute(f"SAVEPOINT {savepoint}")
        self._tx_depth += 1
        try:
            yield self
        except BaseException:
            self._rollback(depth, savepoint)
            raise
        try:
            if depth == 0:
                self.conn.execute("COMMIT")
            else:
                self.conn.execute(f"RELEASE {savepoint}")
        except BaseException:
            # COMMIT can fail after the block body succeeded. The transaction
            # is still open, so undo it and reset the depth before re-raising.
            self._rollback(depth, savepoint)
            raise
        self._tx_depth = depth

    def _rollback(self, depth: int, savepoint: str) -> None:
        """Undo the current scope and restore `_tx_depth` even if SQLite fails."""
        try:
            if depth == 0:
                self.conn.execute("ROLLBACK")
            else:
                self.conn.execute(f"ROLLBACK TO {savepoint}")
                self.conn.execute(f"RELEASE {savepoint}")
        except sqlite3.Error:
            # Best effort: the connection may already be unusable. The depth
            # is still reset so the next tx() starts a fresh outer scope.
            pass
        finally:
            self._tx_depth = depth

    # -- nodes ---------------------------------------------------------
    def add_node(
        self,
        node_type: str,
        body: dict[str, Any],
        *,
        host: str | None = None,
        project: str | None = None,
        scope: str = "global",
        status: str = "draft",
        mode: str | None = None,
        managed: bool = False,
    ) -> str:
        validate_node_type(node_type)
        if node_type in ("persona", "persona_overlay") and not managed:
            raise EngramError(
                f"{node_type} 不能直接写库：请通过 persona 模块创建"
                "（注入扫描、预算与版本快照都在那里）"
            )
        validate_scope(scope)
        validate_host(host)
        if mode is not None:
            validate_mode(mode)
        normalized = validate_body(node_type, body)
        validate_status(status, node_type)
        if requires_evidence(status, node_type):
            raise EngramError(
                f"{node_type} 以 {status} 状态新建需要证据：先建 draft，"
                f"engram evidence add 之后再 engram node status"
            )
        node_id = new_id(node_type)
        now = now_iso()
        digest = content_hash({"type": node_type, "body": normalized})
        title = node_title(node_type, normalized)
        searchable = node_text(node_type, normalized)
        with self.tx():
            self.conn.execute(
                "INSERT INTO node (id, type, status, title, body, scope, host, project,"
                " persona_mode, content_hash, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    node_id,
                    node_type,
                    status,
                    title,
                    json.dumps(normalized, ensure_ascii=False, sort_keys=True),
                    scope,
                    host,
                    project,
                    mode,
                    digest,
                    now,
                    now,
                ),
            )
            self._index(node_id, searchable)
        return node_id

    def get_node(self, node_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM node WHERE id = ?", (node_id,)
        ).fetchone()
        return _row_to_node(row) if row else None

    def require_node(self, node_id: str) -> dict[str, Any]:
        node = self.get_node(node_id)
        if node is None:
            raise EngramError(f"节点不存在: {node_id}")
        return node

    def list_nodes(
        self,
        *,
        node_type: str | None = None,
        status: str | None = None,
        host: str | None = None,
        project: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in (
            ("type", node_type),
            ("status", status),
            ("host", host),
            ("project", project),
        ):
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(int(limit), 1000)))
        params.append(max(0, int(offset)))
        rows = self.conn.execute(
            f"SELECT * FROM node{where} ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
            params,
        ).fetchall()
        return [_row_to_node(row) for row in rows]

    def facets(self) -> dict[str, list[str]]:
        """Distinct filter values for the console's facets.

        Column names are module constants, never user input.
        """

        def distinct(column: str) -> list[str]:
            rows = self.conn.execute(
                f"SELECT DISTINCT {column} FROM node"
                f" WHERE {column} IS NOT NULL AND {column} != '' ORDER BY {column}"
            ).fetchall()
            return [str(row[0]) for row in rows]

        return {
            "types": distinct("type"),
            "statuses": distinct("status"),
            "hosts": distinct("host"),
            "projects": distinct("project"),
        }

    def replace_body(self, node_id: str, body: dict[str, Any]) -> None:
        node = self.require_node(node_id)
        normalized = validate_body(node["type"], body)
        digest = content_hash({"type": node["type"], "body": normalized})
        with self.tx():
            self.conn.execute(
                "UPDATE node SET title = ?, body = ?, content_hash = ?, updated_at = ?"
                " WHERE id = ?",
                (
                    node_title(node["type"], normalized),
                    json.dumps(normalized, ensure_ascii=False, sort_keys=True),
                    digest,
                    now_iso(),
                    node_id,
                ),
            )
            self._index(node_id, node_text(node["type"], normalized), replace=True)

    def set_status(
        self,
        node_id: str,
        status: str,
        *,
        reason: str | None = None,
        source: str = "user",
    ) -> None:
        """Change a node's status.

        `expired` is a terminal state written by the sleep jobs; a manual
        caller may only retire a node through it if it says why, so the audit
        log always explains where a terminal status came from.
        """
        node = self.require_node(node_id)
        validate_status(status, node["type"])
        if status == "expired" and source != "sleep":
            if not (reason or "").strip():
                raise EngramError(
                    "手工把节点置为 expired 需要 --reason（终态需要审计依据）；"
                    "常规衰减由 engram sleep run 自动完成"
                )
        if requires_evidence(status, node["type"]) and not self.list_evidence(node_id):
            raise EngramError(
                f"{node['type']} 状态 {status} 需要至少一条证据："
                f"先 engram evidence add {node_id} <episode_id> --quote ..."
            )
        with self.tx():
            self.conn.execute(
                "UPDATE node SET status = ?, updated_at = ? WHERE id = ?",
                (status, now_iso(), node_id),
            )
            self._log_access(
                "status_change",
                node_id,
                {
                    "from": node["status"],
                    "to": status,
                    "reason": reason,
                    "source": source,
                },
            )

    def set_persona_mode(self, node_id: str, mode: str) -> None:
        node = self.require_node(node_id)
        if node["type"] != "persona":
            raise EngramError(f"{node_id} 不是 persona 节点")
        validate_mode(mode)
        with self.tx():
            self.conn.execute(
                "UPDATE node SET persona_mode = ?, updated_at = ? WHERE id = ?",
                (mode, now_iso(), node_id),
            )

    # -- edges ---------------------------------------------------------
    def add_edge(self, src: str, rel: str, dst: str) -> str:
        validate_relation(rel)
        self.require_node(src)
        self.require_node(dst)
        existing = self.conn.execute(
            "SELECT id FROM edge WHERE src = ? AND rel = ? AND dst = ?", (src, rel, dst)
        ).fetchone()
        if existing:
            return str(existing["id"])
        edge_id = new_id("edge")
        with self.tx():
            self.conn.execute(
                "INSERT OR IGNORE INTO edge (id, src, rel, dst, weight, created_at)"
                " VALUES (?,?,?,?,?,?)",
                (edge_id, src, rel, dst, 1.0, now_iso()),
            )
        row = self.conn.execute(
            "SELECT id FROM edge WHERE src = ? AND rel = ? AND dst = ?", (src, rel, dst)
        ).fetchone()
        if row is None:
            raise EngramError(f"写入边失败: {src} -{rel}-> {dst}")
        return str(row["id"])

    def remove_edge(self, src: str, rel: str, dst: str) -> int:
        validate_relation(rel)
        with self.tx():
            cursor = self.conn.execute(
                "DELETE FROM edge WHERE src = ? AND rel = ? AND dst = ?", (src, rel, dst)
            )
        return int(cursor.rowcount or 0)

    def list_edges(
        self, node_id: str, *, rel: str | None = None, direction: str = "both"
    ) -> list[dict[str, Any]]:
        if direction not in EDGE_DIRECTIONS:
            raise EngramError(f"direction 只能是 {'|'.join(EDGE_DIRECTIONS)}")
        results: list[dict[str, Any]] = []
        if direction in ("out", "both"):
            sql = "SELECT * FROM edge WHERE src = ?"
            params: list[Any] = [node_id]
            if rel:
                sql += " AND rel = ?"
                params.append(rel)
            for row in self.conn.execute(sql + " ORDER BY rel, dst", params):
                item = dict(row)
                item["direction"] = "out"
                results.append(item)
        if direction in ("in", "both"):
            sql = "SELECT * FROM edge WHERE dst = ?"
            params = [node_id]
            if rel:
                sql += " AND rel = ?"
                params.append(rel)
            for row in self.conn.execute(sql + " ORDER BY rel, src", params):
                item = dict(row)
                item["direction"] = "in"
                results.append(item)
        return results

    # -- evidence ------------------------------------------------------
    def add_evidence(self, node_id: str, episode_id: str, quote: str) -> None:
        self.require_node(node_id)
        quote = (quote or "").strip()
        if not quote:
            raise EngramError("证据 quote 不能为空")
        if len(quote) > 500:
            raise EngramError("证据 quote 超过 500 字符，请截取关键片段")
        if not self.episodes.exists(episode_id):
            raise EngramError(f"episode 不存在: {episode_id}")
        if quote not in self.episodes.text(episode_id):
            raise EngramError(
                "证据 quote 不是 episode 原文子串：节点必须可回源，请复制原文"
            )
        with self.tx():
            self.conn.execute(
                "INSERT OR IGNORE INTO node_evidence"
                " (node_id, episode_id, quote, created_at) VALUES (?,?,?,?)",
                (node_id, episode_id, quote, now_iso()),
            )

    def list_evidence(self, node_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM node_evidence WHERE node_id = ? ORDER BY created_at, episode_id",
            (node_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def list_evidence_bulk(self, node_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        """Evidence for many nodes in one query, keyed by node id.

        Same columns and per-node order as `list_evidence`, but chunked to stay
        under SQLite's host-variable limit: a recall candidate set can be
        hundreds of ids, and `IN (...)` cannot take them all at once.
        """
        ids = list(dict.fromkeys(str(node_id) for node_id in node_ids if node_id))
        result: dict[str, list[dict[str, Any]]] = {node_id: [] for node_id in ids}
        for start in range(0, len(ids), 900):
            chunk = ids[start : start + 900]
            placeholders = ",".join("?" for _ in chunk)
            rows = self.conn.execute(
                "SELECT * FROM node_evidence"
                f" WHERE node_id IN ({placeholders})"
                " ORDER BY node_id, created_at, episode_id",
                chunk,
            ).fetchall()
            for row in rows:
                result[str(row["node_id"])].append(dict(row))
        return result

    # -- persona versions ---------------------------------------------
    def next_persona_version(self, persona_id: str) -> int:
        row = self.conn.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 AS next FROM persona_version"
            " WHERE persona_id = ?",
            (persona_id,),
        ).fetchone()
        return int(row["next"])

    def record_persona_version(
        self,
        persona_id: str,
        body: dict[str, Any],
        rendered: str,
        hash_value: str,
        *,
        reason: str = "update",
        version: int | None = None,
        mode: str | None = None,
        overlay_id: str | None = None,
    ) -> int:
        with self.tx():
            version = version or self.next_persona_version(persona_id)
            self.conn.execute(
                "INSERT INTO persona_version"
                " (id, persona_id, version, body, rendered, hash, reason, created_at,"
                "  mode, overlay_id)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    new_id("pv"),
                    persona_id,
                    version,
                    json.dumps(body, ensure_ascii=False, sort_keys=True),
                    rendered,
                    hash_value,
                    reason,
                    now_iso(),
                    mode,
                    overlay_id,
                ),
            )
        return version

    def persona_version(self, persona_id: str, version: int) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM persona_version WHERE persona_id = ? AND version = ?",
            (persona_id, version),
        ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["body"] = json.loads(item["body"])
        return item

    def latest_persona_version(self, persona_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM persona_version WHERE persona_id = ?"
            " ORDER BY version DESC LIMIT 1",
            (persona_id,),
        ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["body"] = json.loads(item["body"])
        return item

    def persona_versions(self, persona_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT version, hash, reason, created_at FROM persona_version"
            " WHERE persona_id = ? ORDER BY version",
            (persona_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    # -- lookup / explain ---------------------------------------------
    def find(
        self,
        query: str,
        *,
        limit: int = 20,
        active_only: bool = False,
    ) -> list[dict[str, Any]]:
        """Lexical lookup.

        This is the *administrative* view: unlike recall it can include
        forgotten/expired nodes, but always reports the status so a forgotten
        memory is visible as forgotten rather than looking active. Use
        `active_only=True` for the recall-shaped answer.
        """
        text = (query or "").strip()
        if not text:
            raise EngramError("查询不能为空")
        limit = max(1, min(int(limit), 200))
        terms = normalize_query(text)
        if not terms:
            raise EngramError("查询没有可检索的词（只有标点或符号）")
        filters = ""
        extra: list[Any] = []
        if active_only:
            filters = (
                " AND n.status NOT IN ("
                + ",".join("?" for _ in RECALL_DEAD_STATUSES)
                + ")"
            )
            extra = list(RECALL_DEAD_STATUSES)
        if all(len(term) >= 3 for term in terms):
            # FTS5 joins quoted phrases with implicit AND, so "配置 重启"
            # means "both terms", not "this exact phrase".
            match = " ".join('"' + term.replace('"', '""') + '"' for term in terms)
            rows = self.conn.execute(
                "SELECT n.* FROM node_fts JOIN node n ON n.id = node_fts.node_id"
                " WHERE node_fts MATCH ?" + filters
                + " ORDER BY bm25(node_fts), n.id LIMIT ?",
                (match, *extra, limit),
            ).fetchall()
        else:
            # trigram cannot match fewer than 3 characters; LIKE is the
            # deliberate fallback (measured: MATCH returns 0 rows silently).
            clauses = " AND ".join("f.text LIKE ? ESCAPE '\\'" for _ in terms)
            params: list[Any] = ["%" + _escape_like(term) + "%" for term in terms]
            rows = self.conn.execute(
                "SELECT n.* FROM node n JOIN node_fts f ON f.node_id = n.id"
                f" WHERE {clauses}" + filters
                + " ORDER BY n.updated_at DESC, n.id LIMIT ?",
                (*params, *extra, limit),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "type": row["type"],
                "status": row["status"],
                "title": row["title"],
                "host": row["host"],
                "project": row["project"],
                "scope": row["scope"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    def find_experience_by_session(self, session_id: str) -> dict[str, Any] | None:
        """Capture idempotency without a capture table: the experience body
        carries the session id, and one session keeps one experience card."""
        row = self.conn.execute(
            "SELECT * FROM node WHERE type = 'experience'"
            " AND json_extract(body, '$.session_id') = ?"
            " ORDER BY updated_at DESC, id LIMIT 1",
            (session_id,),
        ).fetchone()
        return _row_to_node(row) if row else None

    def candidate_ids_with_meta(
        self, query: str, *, limit: int = 200
    ) -> tuple[list[str], bool]:
        """Candidate generation for recall.

        No `ORDER BY bm25`: a full FTS sort measured ~158 ms at 100k nodes, so
        ranking happens in Python. Candidates are taken newest-FTS-row first,
        which is deterministic and keeps freshly written or rewritten nodes in
        the candidate set instead of biasing toward the oldest inserts.

        Returns `(ids, truncated)`; `truncated` is true when the candidate
        limit was reached (an approximation: there may be exactly that many).
        The <3-character LIKE branch is a known slow path (full table scan).
        """
        text = (query or "").strip()
        if not text:
            raise EngramError("查询不能为空")
        limit = max(1, min(int(limit), 500))
        scan_limit = min(limit * 2, 1000)
        filters, filter_params = _recall_filter_sql()
        terms = normalize_query(text)
        if not terms:
            raise EngramError("查询没有可检索的词（只有标点或符号）")
        if all(len(term) >= 3 for term in terms):
            match = " ".join('"' + term.replace('"', '""') + '"' for term in terms)
            sql = (
                "SELECT m.rowid AS rid, n.id AS id FROM ("
                "  SELECT rowid, node_id FROM node_fts"
                "  WHERE node_fts MATCH ? ORDER BY rowid DESC LIMIT ?"
                ") m JOIN node n ON n.id = m.node_id"
                + filters
                + " ORDER BY rid DESC LIMIT ?"
            )
            params: list[Any] = [
                match,
                scan_limit,
                *filter_params,
                limit,
            ]
        else:
            clauses = " AND ".join("f.text LIKE ? ESCAPE '\\'" for _ in terms)
            sql = (
                "SELECT f.rowid AS rid, n.id AS id FROM node_fts f"
                " JOIN node n ON n.id = f.node_id"
                f" WHERE {clauses}" + filters
                + " ORDER BY f.rowid DESC LIMIT ?"
            )
            params = [
                *["%" + _escape_like(term) + "%" for term in terms],
                *filter_params,
                limit,
            ]
        rows = self.conn.execute(sql, params).fetchall()
        ids = [str(row["id"]) for row in rows]
        return ids, len(ids) >= limit

    def fuzzy_candidate_ids(self, text: str, *, limit: int = 200) -> list[str]:
        """Candidate ids for a CJK query the exact phrase path cannot match.

        The query is cut into 3-character windows and OR-joined, because
        trigram FTS can only match a contiguous trigram: a 20-character
        sentence is a phrase no stored node contains. This is candidate
        generation only; `recall._ranked` re-counts how many windows a node
        really holds and keeps the ones with at least two.

        The type/status filter is the same helper used by
        `candidate_ids_with_meta`, and there is deliberately no LIKE fallback:
        a window shorter than a trigram cannot match this index anyway.

        Returns [] when the query yields fewer than two windows.
        """
        windows = cjk_windows(text)
        if len(windows) < 2:
            return []
        limit = max(1, min(int(limit), 500))
        match = " OR ".join(
            '"' + window.replace('"', '""') + '"' for window in windows
        )
        filters, filter_params = _recall_filter_sql()
        rows = self.conn.execute(
            "SELECT n.id AS id FROM node_fts"
            " JOIN node n ON n.id = node_fts.node_id"
            " WHERE node_fts MATCH ?" + filters
            + " ORDER BY node_fts.rowid DESC LIMIT ?",
            (match, *filter_params, limit),
        ).fetchall()
        return [str(row["id"]) for row in rows]

    def candidate_ids(self, query: str, *, limit: int = 200) -> list[str]:
        return self.candidate_ids_with_meta(query, limit=limit)[0]

    def explain(self, node_id: str) -> dict[str, Any]:
        node = self.require_node(node_id)
        payload: dict[str, Any] = {
            "node": node,
            "edges_out": self.list_edges(node_id, direction="out"),
            "edges_in": self.list_edges(node_id, direction="in"),
            "evidence": self.list_evidence(node_id),
        }
        if node["type"] == "persona":
            latest = self.latest_persona_version(node_id)
            payload["persona"] = {
                "mode": node["persona_mode"] or "work",
                "latest_version": latest["version"] if latest else None,
                "latest_hash": latest["hash"] if latest else None,
                "versions": self.persona_versions(node_id),
            }
        return payload

    # -- misc ----------------------------------------------------------
    def _log_access(self, kind: str, subject: str | None = None, detail: Any = None) -> None:
        self.conn.execute(
            "INSERT INTO access_log (ts, kind, subject, detail) VALUES (?,?,?,?)",
            (
                now_iso(),
                kind,
                subject,
                json.dumps(detail, ensure_ascii=False, sort_keys=True)
                if detail is not None
                else None,
            ),
        )

    def log_access(self, kind: str, subject: str | None = None, detail: Any = None) -> None:
        with self.tx():
            self._log_access(kind, subject, detail)

    def recent_access(self, *, kind: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        if kind:
            rows = self.conn.execute(
                "SELECT * FROM access_log WHERE kind = ? ORDER BY id DESC LIMIT ?",
                (kind, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM access_log ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            if item.get("detail"):
                item["detail"] = json.loads(item["detail"])
            items.append(item)
        return items

    def stats(self) -> dict[str, Any]:
        counts = {}
        for table in ("node", "edge", "node_evidence", "persona_version", "access_log"):
            counts[table] = int(
                self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            )
        by_type = {
            row["type"]: int(row["n"])
            for row in self.conn.execute(
                "SELECT type, COUNT(*) AS n FROM node GROUP BY type ORDER BY type"
            )
        }
        by_status = {
            row["status"]: int(row["n"])
            for row in self.conn.execute(
                "SELECT status, COUNT(*) AS n FROM node GROUP BY status ORDER BY status"
            )
        }
        return {
            "home": str(self.paths.home),
            "db": str(self.paths.db),
            "schema_version": int(self.conn.execute("PRAGMA user_version").fetchone()[0]),
            "counts": counts,
            "by_type": by_type,
            "by_status": by_status,
        }

    # -- internal ------------------------------------------------------
    def unindex(self, node_id: str) -> int:
        """Drop a node's rows from the FTS index.

        `node_fts` is a virtual table, so `ON DELETE CASCADE` cannot reach it:
        a plain `DELETE FROM node` leaves the text indexed forever. `find`
        joins `node` and hides it, but a raw `MATCH` still returns the purged
        text - and a purge that leaves searchable residue is not a purge.

        Returns the number of index rows removed (0 when already clean), so a
        purge can be retried without failing.
        """
        cursor = self.conn.execute(
            "DELETE FROM node_fts WHERE node_id = ?", (node_id,)
        )
        return int(cursor.rowcount or 0)

    def _index(self, node_id: str, text: str, *, replace: bool = False) -> None:
        if replace:
            self.conn.execute("DELETE FROM node_fts WHERE node_id = ?", (node_id,))
        self.conn.execute(
            "INSERT INTO node_fts (node_id, text) VALUES (?, ?)", (node_id, text)
        )
