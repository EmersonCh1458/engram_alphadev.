"""M2 store guards: schema fast path, transaction commit failure, FTS unindex."""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import db, model  # noqa: E402
from engram.config import resolve_paths  # noqa: E402
from engram.db import SCHEMA_VERSION  # noqa: E402
from engram.store import Store  # noqa: E402


# v2 persona_version: the additive migration adds `mode` / `overlay_id`.
OLD_V2_PERSONA_VERSION = (
    "CREATE TABLE persona_version ("
    " id TEXT PRIMARY KEY, persona_id TEXT NOT NULL,"
    " version INTEGER NOT NULL, body TEXT NOT NULL,"
    " rendered TEXT NOT NULL, hash TEXT NOT NULL,"
    " reason TEXT, created_at TEXT NOT NULL,"
    " UNIQUE(persona_id, version))"
)


def episode_line(text: str) -> str:
    return json.dumps({"text": text}, ensure_ascii=False)


class StoreCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.paths = resolve_paths(self._tmp.name)
        self.store = Store(self.paths)
        self.addCleanup(self.store.close)


class SchemaFastPathTest(unittest.TestCase):
    """M2-01: reopening an initialized database must not replay the DDL.

    Every `Store` open runs `ensure_schema`, and the console opens one Store
    per HTTP request; 21 `CREATE ... IF NOT EXISTS` statements on every open
    were pure latency. `PRAGMA user_version` is the existence proof.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.paths = resolve_paths(self._tmp.name)

    def test_reopen_takes_the_fast_path(self) -> None:
        with Store(self.paths) as first:
            self.assertEqual(
                first.conn.execute("PRAGMA user_version").fetchone()[0],
                SCHEMA_VERSION,
            )
        calls: list[int] = []
        real = db._apply_schema

        def record(conn, version):
            calls.append(version)
            return real(conn, version)

        db._apply_schema = record
        self.addCleanup(setattr, db, "_apply_schema", real)
        with Store(self.paths) as reopened:
            self.assertEqual(
                reopened.conn.execute("PRAGMA user_version").fetchone()[0],
                SCHEMA_VERSION,
            )
        self.assertEqual(calls, [], "second open replayed the DDL")

    def test_reopen_executes_no_ddl_statements(self) -> None:
        conn = db.connect(self.paths.db)
        try:
            db.ensure_schema(conn)
            seen: list[str] = []
            conn.set_trace_callback(seen.append)
            try:
                db.ensure_schema(conn)
            finally:
                conn.set_trace_callback(None)
        finally:
            conn.close()
        ddl = [
            statement
            for statement in seen
            if statement.lstrip().upper().startswith(("CREATE", "ALTER", "DROP"))
        ]
        self.assertEqual(ddl, [])
        self.assertTrue(any("user_version" in statement.lower() for statement in seen))

    def test_old_v3_database_is_restamped_without_altering_tables(self) -> None:
        # A v3 file already has every column; opening it must replay the
        # additive DDL idempotently, stamp v4 and be usable.
        with Store(self.paths):
            pass
        conn = db.connect(self.paths.db)
        conn.execute("PRAGMA user_version=3")
        conn.close()
        with Store(self.paths) as store:
            self.assertEqual(
                store.conn.execute("PRAGMA user_version").fetchone()[0],
                SCHEMA_VERSION,
            )
            with store.tx():
                pass

    def test_v2_database_gets_the_additive_columns(self) -> None:
        conn = db.connect(self.paths.db)
        conn.execute(OLD_V2_PERSONA_VERSION)
        conn.execute("PRAGMA user_version=2")
        conn.close()
        with Store(self.paths) as store:
            columns = {
                row["name"]
                for row in store.conn.execute("PRAGMA table_info(persona_version)")
            }
            self.assertTrue({"mode", "overlay_id"} <= columns)
            self.assertEqual(
                store.conn.execute("PRAGMA user_version").fetchone()[0],
                SCHEMA_VERSION,
            )

    def test_schema_upgrade_can_join_a_caller_transaction(self) -> None:
        # Some callers (pool/sleep bootstraps) run ensure_schema inside their
        # own transaction. The version must be stamped in that transaction;
        # opening a second BEGIN would fail and silently skip the stamp.
        conn = db.connect(self.paths.db)
        try:
            conn.execute(OLD_V2_PERSONA_VERSION)
            conn.execute("PRAGMA user_version=2")
            conn.execute("BEGIN IMMEDIATE")
            db.ensure_schema(conn)
            self.assertTrue(conn.in_transaction)
            conn.execute("COMMIT")
            self.assertEqual(
                conn.execute("PRAGMA user_version").fetchone()[0],
                SCHEMA_VERSION,
            )
            columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(persona_version)")
            }
            self.assertTrue({"mode", "overlay_id"} <= columns)
        finally:
            conn.close()

    def test_newer_database_is_refused_before_any_ddl(self) -> None:
        with Store(self.paths):
            pass
        conn = db.connect(self.paths.db)
        conn.execute("DROP TABLE proposal")
        conn.execute(f"PRAGMA user_version={SCHEMA_VERSION + 1}")
        conn.close()
        with self.assertRaises(model.EngramError) as caught:
            Store(self.paths)
        self.assertIn("请升级 engram", str(caught.exception))
        conn = db.connect(self.paths.db)
        try:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            # No statement ran before the refusal: the dropped table is still
            # missing, so the newer database was not mutated at all.
            self.assertNotIn("proposal", tables)
            self.assertEqual(
                conn.execute("PRAGMA user_version").fetchone()[0],
                SCHEMA_VERSION + 1,
            )
        finally:
            conn.close()


class CommitFailureTest(StoreCase):
    """M2-02: a failed COMMIT must not leave the store logically nested."""

    class _FailingCommit:
        def __init__(self, conn):
            self._conn = conn

        def __getattr__(self, name):
            return getattr(self._conn, name)

        def execute(self, sql, *params):
            if sql.strip().upper() == "COMMIT":
                raise sqlite3.OperationalError("disk I/O error")
            return self._conn.execute(sql, *params)

    def test_commit_failure_rolls_back_and_resets_depth(self) -> None:
        node = self.store.add_node(
            "claim", {"subject": "a", "predicate": "b", "object": "c"}, host="dsh"
        )
        real = self.store.conn
        self.store.conn = self._FailingCommit(real)
        try:
            with self.assertRaises(sqlite3.OperationalError):
                with self.store.tx():
                    real.execute(
                        "UPDATE node SET status = 'expired' WHERE id = ?", (node,)
                    )
        finally:
            self.store.conn = real
        self.assertEqual(self.store._tx_depth, 0)
        self.assertFalse(real.in_transaction)
        # The failed transaction was undone instead of being blessed later.
        self.assertEqual(self.store.require_node(node)["status"], "draft")
        # The store is still usable and the next tx() is a real transaction.
        with self.store.tx():
            real.execute("UPDATE node SET status = 'expired' WHERE id = ?", (node,))
        self.assertEqual(self.store.require_node(node)["status"], "expired")


class UnindexTest(StoreCase):
    def test_unindex_removes_only_the_fts_rows(self) -> None:
        node = self.store.add_node(
            "claim",
            {"subject": "改动", "predicate": "需要", "object": "重启宿主"},
            host="dsh",
        )
        self.assertIn(node, [hit["id"] for hit in self.store.find("重启宿主")])
        self.assertEqual(self.store.unindex(node), 1)
        self.assertEqual(self.store.find("重启宿主"), [])
        self.assertIsNotNone(self.store.get_node(node))
        # Idempotent: a second purge cannot fail on an already-clean index.
        self.assertEqual(self.store.unindex(node), 0)


if __name__ == "__main__":
    unittest.main()
