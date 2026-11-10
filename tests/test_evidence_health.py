"""Health checks that read the DB without a host installation.

`engram doctor` must be able to say "this evidence points at an episode that no
longer exists". Since 2026-10-27 that is a *provenance* warning, not a broken
memory: the row was written while the episode existed and is counted at lost
weight (see `engram/provenance.py`).
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from engram import install
from engram.config import resolve_paths
from engram.store import Store


class DanglingEvidenceCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.paths = resolve_paths(self.home)
        self.store = Store(self.paths)

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def _doctor(self) -> dict:
        checks = install.doctor(self.home, "dsh")
        return {check.id: check for check in checks}

    def _evidence(self, text: str = "证据回源") -> str:
        """Write a real evidence row and return its (live) episode id."""
        episode = self.store.episodes.put_text(
            json.dumps({"text": text}, ensure_ascii=False) + "\n"
        )
        node_id = self.store.add_node(
            "lesson",
            {"when": "复核提案时", "do": "先回源", "because": "quote 必须逐字"},
            host="dsh",
        )
        self.store.add_evidence(node_id, episode, "证据回源")
        return episode

    def _lose(self, episode: str) -> None:
        digest = episode[len("ep_") :]
        path = self.paths.episodes / digest[:2] / f"{episode}.jsonl"
        self.assertTrue(path.exists())
        path.unlink()

    def test_no_database_is_a_skip_not_a_failure(self) -> None:
        self.store.close()
        self.paths.db.unlink(missing_ok=True)
        checks = install.doctor(self.home, "dsh")
        evidence = {check.id: check for check in checks}["evidence"]
        self.assertEqual(evidence.status, "skip")

    def test_missing_episode_is_reported_as_warn(self) -> None:
        episode = self._evidence()
        self._lose(episode)
        check = self._doctor()["evidence"]
        self.assertEqual(check.status, "warn")
        self.assertIn(episode, check.detail)
        # the message states the new semantics: counted, not rejected
        self.assertIn("权重 1.5", check.detail)

    def test_present_episode_is_ok(self) -> None:
        self._evidence()
        self.assertEqual(self._doctor()["evidence"].status, "ok")

    def test_many_missing_episodes_are_summarised_not_dumped(self) -> None:
        for index in range(5):
            episode = self._evidence(f"证据回源 {index}")
            self._lose(episode)
        detail = self._doctor()["evidence"].detail
        self.assertIn("5 条证据", detail)
        self.assertIn("等 5 个", detail)
