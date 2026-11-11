"""Evidence provenance: a lost episode keeps its weight (and gains a premium).

The rule under test is the user decision of 2026-10-27: episodes lost by
accident must not turn their node evidence into a rejection. The rows were
written while the episode existed, they are the only surviving copy, and the
proposal that cites them still gets reviewed on its merits.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import provenance  # noqa: E402
from engram.config import resolve_paths  # noqa: E402
from engram.store import Store  # noqa: E402


class ProvenanceTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.paths = resolve_paths(self._tmp.name)
        self.store = Store(self.paths)
        self.addCleanup(self.store.close)
        self.episode = self.store.episodes.put_text(
            json.dumps({"text": "证据回源：这条会话还在"}, ensure_ascii=False) + "\n"
        )

    def lose(self, episode_id: str) -> None:
        digest = episode_id[len("ep_") :]
        path = self.paths.episodes / digest[:2] / f"{episode_id}.jsonl"
        self.assertTrue(path.exists())
        path.unlink()

    def node_with_evidence(self, episode_id: str) -> str:
        node_id = self.store.add_node(
            "lesson", {"when": "复核提案时", "do": "先回源", "because": "quote 必须逐字"}, host="dsh"
        )
        self.store.add_evidence(node_id, episode_id, "证据回源")
        return node_id

    def test_live_episode_is_live_at_weight_one(self) -> None:
        node_id = self.node_with_evidence(self.episode)
        rows = self.store.list_evidence(node_id)
        self.assertEqual(provenance.of(self.store.episodes, self.episode), provenance.LIVE)
        self.assertEqual(provenance.weight(self.store.episodes, self.episode), 1.0)
        summary = provenance.summary(self.store.episodes, rows)
        self.assertEqual(summary["live"], 1)
        self.assertEqual(summary["lost"], 0)
        self.assertEqual(summary["weight"], 1.0)

    def test_lost_episode_keeps_its_row_and_counts_more(self) -> None:
        node_id = self.node_with_evidence(self.episode)
        self.lose(self.episode)
        rows = self.store.list_evidence(node_id)
        self.assertEqual(len(rows), 1, "丢失 episode 不能删掉证据行")
        self.assertEqual(provenance.of(self.store.episodes, self.episode), provenance.LOST)
        self.assertGreater(
            provenance.weight(self.store.episodes, self.episode),
            provenance.WEIGHTS[provenance.LIVE],
        )
        summary = provenance.summary(self.store.episodes, rows)
        self.assertEqual(summary["lost"], 1)
        self.assertEqual(summary["weight"], provenance.WEIGHTS[provenance.LOST])
        self.assertGreater(summary["weight"], 1.0)

    def test_malformed_id_is_unknown_not_lost_history(self) -> None:
        self.assertEqual(provenance.of(self.store.episodes, "not-an-episode"), provenance.UNKNOWN)
        summary = provenance.summary(self.store.episodes, [{"episode_id": "not-an-episode"}])
        self.assertEqual(summary["unknown"], 1)
        self.assertEqual(summary["weight"], 0.0)

    def test_summary_without_evidence_is_zero(self) -> None:
        summary = provenance.summary(self.store.episodes, [])
        self.assertEqual(summary, {"live": 0, "lost": 0, "unknown": 0, "weight": 0.0})
