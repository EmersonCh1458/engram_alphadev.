"""P4b tests: cross-process lock, readonly guard, rollback, forget."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import forget, model, persona, publish, recall  # noqa: E402
from engram.config import resolve_paths  # noqa: E402
from engram.store import Store  # noqa: E402


class PublishCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.paths = resolve_paths(self.root / "home")
        self.store = Store(self.paths)
        self.addCleanup(self.store.close)
        persona.ensure_persona(self.store, "dsh", "灵枢", role="助手")
        self.target = self.root / "AGENTS.md"
        self.target.write_bytes(b"# head\n")
        self.addCleanup(self._make_writable)

    def _make_writable(self) -> None:
        try:
            if self.target.exists():
                os.chmod(self.target, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass

    def publish(self) -> dict:
        plan = publish.plan(self.store, "dsh", target=self.target)
        return publish.apply(self.store, plan)


class LockTest(PublishCase):
    def test_lock_is_exclusive(self) -> None:
        with publish.PublishLock(self.target):
            with self.assertRaises(model.EngramError) as caught:
                with publish.PublishLock(self.target):
                    pass
        self.assertIn("正在发布", str(caught.exception))
        self.assertFalse(publish.lock_path(self.target).exists())

    def test_stale_lock_is_reclaimed(self) -> None:
        lock = publish.lock_path(self.target)
        lock.write_text('{"pid": 1}', encoding="utf-8")
        old = time.time() - publish.LOCK_STALE_SECONDS - 10
        os.utime(lock, (old, old))
        with publish.PublishLock(self.target):
            self.assertTrue(lock.exists())
        self.assertFalse(lock.exists())

    def test_lock_records_holder(self) -> None:
        lock = publish.lock_path(self.target)
        with publish.PublishLock(self.target):
            payload = json.loads(lock.read_text(encoding="utf-8"))
            self.assertEqual(payload["pid"], os.getpid())

    def test_concurrent_publish_does_not_corrupt(self) -> None:
        with publish.PublishLock(self.target):
            plan = publish.plan(self.store, "dsh", target=self.target)
            with self.assertRaises(model.EngramError):
                publish.apply(self.store, plan)
        self.assertEqual(self.target.read_bytes(), b"# head\n")


class ReadonlyTest(PublishCase):
    def test_readonly_target_is_refused_with_guidance(self) -> None:
        os.chmod(self.target, stat.S_IREAD)
        plan = publish.plan(self.store, "dsh", target=self.target)
        with self.assertRaises(model.EngramError) as caught:
            publish.apply(self.store, plan)
        self.assertIn("只读", str(caught.exception))
        self.assertEqual(self.target.read_bytes(), b"# head\n")

    def test_published_bytes_are_verified_after_write(self) -> None:
        outcome = self.publish()
        self.assertEqual(outcome["status"], "published")
        self.assertTrue(self.target.read_bytes().endswith(b"\n"))
        self.assertIn(b"BEGIN ENGRAM PERSONA: dsh", self.target.read_bytes())


class RollbackTest(PublishCase):
    def test_rollback_restores_original_bytes(self) -> None:
        original = self.target.read_bytes()
        self.publish()
        self.assertNotEqual(self.target.read_bytes(), original)
        outcome = publish.rollback(self.store, self.target)
        self.assertEqual(outcome["status"], "rolled_back")
        self.assertEqual(self.target.read_bytes(), original)

    def test_rollback_removes_the_used_backup(self) -> None:
        self.publish()
        before = len(publish.backup_files(self.target))
        self.assertEqual(before, 1)
        self.publish()  # v1 again: unchanged, no second backup
        self.assertEqual(len(publish.backup_files(self.target)), 1)
        outcome = publish.rollback(self.store, self.target)
        self.assertEqual(outcome["remaining_backups"], 0)

    def test_rollback_without_backup_errors(self) -> None:
        with self.assertRaises(model.EngramError) as caught:
            publish.rollback(self.store, self.target)
        self.assertIn("没有找到备份", str(caught.exception))

    def test_rollback_is_audited(self) -> None:
        self.publish()
        publish.rollback(self.store, self.target)
        entries = self.store.recent_access(kind="rollback")
        self.assertTrue(entries)
        self.assertIn("to", entries[0]["detail"])

    def test_rollback_by_hash(self) -> None:
        original = self.target.read_bytes()
        first = self.publish()
        backup_hash = first["backup"].rsplit("-", 1)[-1]
        publish.rollback(self.store, self.target, to=backup_hash)
        self.assertEqual(self.target.read_bytes(), original)


class ForgetTest(PublishCase):
    def setUp(self) -> None:
        super().setUp()
        self.episode = self.store.episodes.put_text('{"text":"证据原文"}\n')
        self.lesson = self.store.add_node(
            "lesson", {"when": "插件配置", "do": "先改配置", "because": "否则不生效"}, host="dsh"
        )
        self.store.add_evidence(self.lesson, self.episode, "证据原文")

    def test_soft_forget_hides_from_recall_but_keeps_record(self) -> None:
        self.assertIn(self.lesson, [card["id"] for card in recall.recall(self.store, "插件配置")["cards"]])
        outcome = forget.forget(self.store, self.lesson)
        self.assertEqual(outcome["mode"], "soft")
        self.assertEqual(self.store.get_node(self.lesson)["status"], "expired")
        self.assertEqual(recall.recall(self.store, "插件配置")["cards"], [])
        self.assertIsNotNone(self.store.get_node(self.lesson))
        self.assertIn("保留", outcome["note"])

    def test_soft_forget_is_audited(self) -> None:
        forget.forget(self.store, self.lesson)
        entries = self.store.recent_access(kind="forget")
        self.assertEqual(entries[0]["subject"], self.lesson)
        self.assertFalse(entries[0]["detail"]["purge"])

    def test_purge_requires_confirmation_and_reports_impact(self) -> None:
        facts = forget.impact(self.store, self.lesson)
        self.assertEqual(facts["evidence"], 1)
        with self.assertRaises(model.EngramError) as caught:
            forget.forget(self.store, self.lesson, purge=True)
        self.assertIn("--yes", str(caught.exception))
        self.assertIsNotNone(self.store.get_node(self.lesson))

    def test_purge_deletes_node_but_keeps_episode(self) -> None:
        forget.forget(self.store, self.lesson, purge=True, confirm=True)
        self.assertIsNone(self.store.get_node(self.lesson))
        self.assertEqual(self.store.list_evidence(self.lesson), [])
        self.assertTrue(self.store.episodes.exists(self.episode))

    def test_purge_removes_the_fts_residue(self) -> None:
        # `node_fts` is a virtual table: deleting the node row left its text
        # searchable, so a purge still answered MATCH with the forgotten text.
        self.assertIn(self.lesson, [hit["id"] for hit in self.store.find("插件配置")])
        forget.forget(self.store, self.lesson, purge=True, confirm=True)
        self.assertEqual(self.store.find("插件配置"), [])
        rows = self.store.conn.execute(
            "SELECT COUNT(*) FROM node_fts WHERE node_id = ?", (self.lesson,)
        ).fetchone()[0]
        self.assertEqual(rows, 0)

    def test_purge_note_says_the_index_is_gone_and_files_are_kept(self) -> None:
        outcome = forget.forget(self.store, self.lesson, purge=True, confirm=True)
        self.assertIn("检索索引", outcome["note"])
        self.assertIn("episode 文件", outcome["note"])
        self.assertIn("保留", outcome["note"])

    def test_impact_names_other_nodes_affected_by_cascade(self) -> None:
        other = self.store.add_node(
            "lesson", {"when": "别的教训", "do": "做点事", "because": "原因"}, host="dsh"
        )
        self.store.add_edge(other, "contradicts", self.lesson)
        facts = forget.impact(self.store, self.lesson)
        self.assertIn(other, facts["neighbours_affected"])

    def test_persona_cannot_be_forgotten(self) -> None:
        pid = persona.require_persona(self.store, "dsh")["id"]
        with self.assertRaises(model.EngramError) as caught:
            forget.forget(self.store, pid)
        self.assertIn("不能 forget", str(caught.exception))

    def test_find_shows_forgotten_as_expired_but_active_only_hides_it(self) -> None:
        forget.forget(self.store, self.lesson)
        hits = self.store.find("插件配置")
        self.assertEqual([hit["status"] for hit in hits], ["expired"])
        self.assertEqual(self.store.find("插件配置", active_only=True), [])


class ApplyIntegrityTest(PublishCase):
    """M2-06: a bad read-back must not leave unconfirmed bytes in the file."""

    def test_read_back_mismatch_restores_the_original(self) -> None:
        original = self.target.read_bytes()
        plan = publish.plan(self.store, "dsh", target=self.target)
        real = publish.atomic_write_bytes
        writes = {"target": 0}

        def corrupting(path, data):
            if Path(path) == self.target:
                writes["target"] += 1
                if writes["target"] == 1:
                    # Another writer lands between our write and the read-back.
                    real(path, b"# tampered by another writer\n")
                    return
            real(path, data)

        with mock.patch.object(publish, "atomic_write_bytes", corrupting):
            with self.assertRaises(model.EngramError) as caught:
                publish.apply(self.store, plan)
        message = str(caught.exception)
        self.assertIn("回读不一致", message)
        self.assertIn("已恢复", message)
        self.assertEqual(self.target.read_bytes(), original)
        # The pre-write backup is still on disk for a manual rollback.
        self.assertTrue(publish.backup_files(self.target))

    def test_access_log_is_written_outside_the_publish_lock(self) -> None:
        plan = publish.plan(self.store, "dsh", target=self.target)
        observed: dict[str, object] = {}

        def audit(kind, subject, detail):
            # The file is already swapped; the audit row must not hold the
            # cross-process lock, or a busy log blocks the next publisher.
            observed["lock_exists"] = publish.lock_path(self.target).exists()
            raise sqlite3.OperationalError("database is locked")

        with mock.patch.object(self.store, "log_access", side_effect=audit):
            outcome = publish.apply(self.store, plan)
        self.assertEqual(outcome["status"], "published")
        self.assertFalse(observed["lock_exists"])
        self.assertIn("BEGIN ENGRAM PERSONA", self.target.read_text(encoding="utf-8"))
        self.assertFalse(publish.lock_path(self.target).exists())


if __name__ == "__main__":
    unittest.main()
