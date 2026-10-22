"""SQLite storage bootstrap.

Only the tables that P1 actually writes are created here. Sleep runs,
proposals and publications are held back until P3/P4 so we do not freeze
columns for behaviour that has not been designed yet.

Schema version lives in `PRAGMA user_version`, not in a meta table.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .model import EngramError

SCHEMA_VERSION = 4

SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS node (
        id TEXT PRIMARY KEY,
        type TEXT NOT NULL,
        status TEXT NOT NULL,
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        scope TEXT NOT NULL DEFAULT 'global',
        host TEXT,
        project TEXT,
        persona_mode TEXT,
        content_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS node_type_status ON node(type, status)",
    "CREATE INDEX IF NOT EXISTS node_host ON node(host)",
    "CREATE INDEX IF NOT EXISTS node_project ON node(project)",
    # Persona is isolated per host: exactly one persona node per host.
    "CREATE UNIQUE INDEX IF NOT EXISTS persona_one_per_host"
    " ON node(host) WHERE type = 'persona'",
    # One experience card per captured session; this also makes the
    # session lookup an index seek instead of a json_extract table scan.
    "CREATE UNIQUE INDEX IF NOT EXISTS experience_one_per_session"
    " ON node(json_extract(body, '$.session_id'))"
    " WHERE type = 'experience' AND json_extract(body, '$.session_id') IS NOT NULL",
    """
    CREATE TABLE IF NOT EXISTS edge (
        id TEXT PRIMARY KEY,
        src TEXT NOT NULL REFERENCES node(id) ON DELETE CASCADE,
        rel TEXT NOT NULL,
        dst TEXT NOT NULL REFERENCES node(id) ON DELETE CASCADE,
        weight REAL NOT NULL DEFAULT 1.0,
        created_at TEXT NOT NULL,
        UNIQUE(src, rel, dst)
    )
    """,
    "CREATE INDEX IF NOT EXISTS edge_src ON edge(src, rel)",
    "CREATE INDEX IF NOT EXISTS edge_dst ON edge(dst, rel)",
    """
    CREATE TABLE IF NOT EXISTS node_evidence (
        node_id TEXT NOT NULL REFERENCES node(id) ON DELETE CASCADE,
        episode_id TEXT NOT NULL,
        quote TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY(node_id, episode_id, quote)
    )
    """,
    "CREATE INDEX IF NOT EXISTS evidence_node ON node_evidence(node_id)",
    "CREATE INDEX IF NOT EXISTS evidence_episode ON node_evidence(episode_id)",
    """
    CREATE TABLE IF NOT EXISTS persona_version (
        id TEXT PRIMARY KEY,
        persona_id TEXT NOT NULL REFERENCES node(id) ON DELETE CASCADE,
        version INTEGER NOT NULL,
        body TEXT NOT NULL,
        rendered TEXT NOT NULL,
        hash TEXT NOT NULL,
        reason TEXT,
        created_at TEXT NOT NULL,
        mode TEXT,
        overlay_id TEXT,
        UNIQUE(persona_id, version)
    )
    """,
    "CREATE INDEX IF NOT EXISTS persona_version_node ON persona_version(persona_id, version)",
    """
    CREATE TABLE IF NOT EXISTS access_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL,
        kind TEXT NOT NULL,
        subject TEXT,
        detail TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS access_log_kind ON access_log(kind, ts)",
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS node_fts USING fts5(
        node_id UNINDEXED,
        text,
        tokenize='trigram'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sleep_run (
        id TEXT PRIMARY KEY,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        status TEXT NOT NULL,
        host TEXT,
        budget INTEGER NOT NULL,
        cursor TEXT NOT NULL DEFAULT '{}',
        snapshot TEXT,
        jobs TEXT NOT NULL DEFAULT '[]',
        notes TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS sleep_run_started ON sleep_run(started_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS proposal (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES sleep_run(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        subject TEXT,
        fingerprint TEXT NOT NULL,
        payload TEXT NOT NULL,
        confidence REAL NOT NULL DEFAULT 0,
        status TEXT NOT NULL,
        reviewer TEXT,
        created_at TEXT NOT NULL,
        decided_at TEXT,
        decided_by TEXT,
        UNIQUE(run_id, fingerprint)
    )
    """,
    "CREATE INDEX IF NOT EXISTS proposal_status ON proposal(status, created_at DESC)",
    # v4: the sleep pool. Tagging marks which experiences are worth spending
    # model time on; the pool persists those decisions so a night's run can be
    # interrupted and resumed, and so an experience is never judged twice.
    """
    CREATE TABLE IF NOT EXISTS sleep_pool (
        id TEXT PRIMARY KEY,
        experience_id TEXT NOT NULL REFERENCES node(id) ON DELETE CASCADE,
        state TEXT NOT NULL,
        tag TEXT,
        reason TEXT,
        source TEXT NOT NULL,
        age_days REAL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE(experience_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS sleep_pool_state ON sleep_pool(state, updated_at DESC)",
    # v4: one row per flow execution. The flow body is snapshotted, so editing
    # flow.json later never rewrites the history of a run that already happened.
    """
    CREATE TABLE IF NOT EXISTS flow_run (
        id TEXT PRIMARY KEY,
        flow TEXT NOT NULL,
        mode TEXT NOT NULL,
        status TEXT NOT NULL,
        node_states TEXT NOT NULL DEFAULT '[]',
        started_at TEXT NOT NULL,
        finished_at TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS flow_run_started ON flow_run(started_at DESC)",
)


def connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _migrate(conn: sqlite3.Connection, from_version: int) -> None:
    """Additive migrations. Each step is idempotent on its own columns."""
    if from_version < 3:
        # v3: persona versions remember the mode and overlay they were
        # rendered with, so a published file can be verified against what it
        # actually contains instead of the persona's current mode.
        columns = _columns(conn, "persona_version")
        if "mode" not in columns:
            conn.execute("ALTER TABLE persona_version ADD COLUMN mode TEXT")
        if "overlay_id" not in columns:
            conn.execute("ALTER TABLE persona_version ADD COLUMN overlay_id TEXT")


def _apply_schema(conn: sqlite3.Connection, version: int) -> None:
    for statement in SCHEMA_STATEMENTS:
        conn.execute(statement)
    _migrate(conn, version)


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create the schema once, then trust `PRAGMA user_version`.

    Every `Store` open calls this, and the console opens a Store per HTTP
    request: replaying ~21 DDL statements on an already-current database is
    pure latency (measured 5.46 ms on an empty file). `user_version` is the
    existence proof - a database that reports the current version already has
    every table and index the statements would create, so the fast path is a
    single pragma read.

    A *newer* version is rejected before any statement runs: an older binary
    must not touch a database written by a newer one, not even with
    `CREATE ... IF NOT EXISTS`. Older versions run the DDL (which also fills
    in anything a partial file is missing) plus the additive migrations inside
    one transaction, so a crash cannot leave a half-migrated database. If the
    caller already owns a transaction, the DDL joins it and the caller commits.
    """
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if version > SCHEMA_VERSION:
        raise EngramError(
            f"数据库 schema 版本 {version} 高于本程序支持的 {SCHEMA_VERSION}，请升级 engram"
        )
    if version == SCHEMA_VERSION:
        return
    if conn.in_transaction:
        # A caller owns the transaction boundary: join it, and let it commit
        # the version stamp together with the schema changes.
        _apply_schema(conn, version)
        conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        _apply_schema(conn, version)
        conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        conn.execute("COMMIT")
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise


def close_quietly(conn: sqlite3.Connection | None) -> None:
    if conn is None:
        return
    try:
        conn.close()
    except sqlite3.Error:
        pass
