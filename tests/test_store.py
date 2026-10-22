"""S1 graph-core tests: nodes, evidence gate, edges, persona versions, stats."""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import model  # noqa: E402
from engram.config import resolve_paths  # noqa: E402
from engram.db import SCHEMA_VERSION  # noqa: E402
from engram.store import Store, cjk_windows  # noqa: E402


def episode_line(text: str) -> str:
    return json.dumps({"text": text}, ensure_ascii=False)


class StoreCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.paths = resolve_paths(self._tmp.name)
        self.store = Store(self.paths)
        self.addCleanup(self.store.close)

    def make_episode(self, text: str = "改 DSH 插件配置：先改 cordis.yml 再重启") -> str:
        return self.store.episodes.put_text(episode_line(text))

    def make_lesson(self, **overrides):
        body = {"when": "改 DSH 插件配置", "do": "先改 cordis.yml 再重启", "because": "否则不生效"}
        body.update(overrides)
        return self.store.add_node("lesson", body, host="dsh", project="engram")

    def read_claim(self) -> str:
        episode = self.make_episode("用户偏好：先计划再动手")
        claim = self.store.add_node(
            "claim",
            {"subject": "用户", "predicate": "偏好", "object": "先计划再动手"},
            host="dsh",
        )
        self.store.add_evidence(claim, episode, "先计划再动手")
        self.store.set_status(claim, "current")
        return claim


class NodeTest(StoreCase):
    def test_add_and_get(self) -> None:
        lesson_id = self.make_lesson()
        node = self.store.get_node(lesson_id)
        self.assertIsNotNone(node)
        self.assertEqual(node["type"], "lesson")
        self.assertEqual(node["status"], "draft")
        self.assertEqual(node["host"], "dsh")
        self.assertEqual(node["title"], "改 DSH 插件配置")
        self.assertEqual(len(node["content_hash"]), 16)

    def test_content_hash_is_stable(self) -> None:
        first = self.make_lesson()
        second = self.make_lesson()
        self.assertEqual(
            self.store.get_node(first)["content_hash"],
            self.store.get_node(second)["content_hash"],
        )

    def test_unknown_type_rejected(self) -> None:
        with self.assertRaises(model.EngramError):
            self.store.add_node("memory", {"x": 1})

    def test_active_without_evidence_rejected(self) -> None:
        with self.assertRaises(model.EngramError):
            self.store.add_node(
                "lesson",
                {"when": "a", "do": "b", "because": "c"},
                status="active",
            )

    def test_status_gate_uses_evidence(self) -> None:
        lesson_id = self.make_lesson()
        with self.assertRaises(model.EngramError):
            self.store.set_status(lesson_id, "validated")
        episode = self.make_episode()
        self.store.add_evidence(lesson_id, episode, "先改 cordis.yml")
        self.store.set_status(lesson_id, "validated")
        self.assertEqual(self.store.get_node(lesson_id)["status"], "validated")

    def test_list_filters(self) -> None:
        self.make_lesson()
        self.read_claim()
        only_lessons = self.store.list_nodes(node_type="lesson")
        self.assertEqual(len(only_lessons), 1)
        self.assertEqual(only_lessons[0]["type"], "lesson")
        self.assertEqual(self.store.list_nodes(node_type="claim")[0]["status"], "current")

    def test_replace_body_reindexes(self) -> None:
        lesson_id = self.make_lesson()
        old_hash = self.store.get_node(lesson_id)["content_hash"]
        new_body = {
            "when": "改 DSH 插件配置",
            "do": "先改 cordis.yml 再重启",
            "because": "否则插件不会重新加载",
        }
        self.store.replace_body(lesson_id, new_body)
        node = self.store.get_node(lesson_id)
        self.assertNotEqual(node["content_hash"], old_hash)
        self.assertEqual(len(self.store.find("重新加载")), 1)

    def test_update_status_logs_access(self) -> None:
        lesson_id = self.make_lesson()
        episode = self.make_episode()
        self.store.add_evidence(lesson_id, episode, "先改 cordis.yml")
        self.store.set_status(lesson_id, "experimental", reason="first run")
        entries = self.store.recent_access(kind="status_change")
        self.assertEqual(entries[0]["subject"], lesson_id)
        self.assertEqual(entries[0]["detail"]["to"], "experimental")

    def test_experimental_without_evidence_rejected(self) -> None:
        lesson_id = self.make_lesson()
        with self.assertRaises(model.EngramError):
            self.store.set_status(lesson_id, "experimental")

    def test_proposed_without_evidence_rejected_at_creation(self) -> None:
        with self.assertRaises(model.EngramError):
            self.store.add_node(
                "lesson",
                {"when": "a", "do": "b", "because": "c"},
                status="proposed",
            )

    def test_persona_requires_managed_entry(self) -> None:
        body = model.validate_persona_body({"identity": {"name": "灵枢"}})
        with self.assertRaises(model.EngramError):
            self.store.add_node("persona", body, host="dsh", status="active")


class FuzzyCandidateTest(StoreCase):
    """Trigram fallback candidate generation over the real FTS schema."""

    QUERY = "这个项目里改 DSH 插件配置的时候到底应该先做什么"

    def long_lesson(self) -> str:
        return self.store.add_node(
            "lesson",
            {
                "when": "改 DSH 插件配置的时候先做什么",
                "do": "先改 cordis.yml 再重启",
                "because": "否则插件不会重新加载",
            },
            host="dsh",
        )

    def test_windows_are_three_character_sliding_windows(self) -> None:
        self.assertEqual(
            cjk_windows("这个项目里改"),
            ["这个项", "个项目", "项目里", "目里改"],
        )

    def test_windows_dedupe_across_ascii_runs(self) -> None:
        self.assertEqual(cjk_windows("插件配置 DSH 插件配置"), ["插件配", "件配置"])

    def test_windows_need_cjk_and_a_trigram(self) -> None:
        self.assertEqual(cjk_windows("no cjk here"), [])
        self.assertEqual(cjk_windows("插件配置", size=1), [])
        self.assertEqual(cjk_windows("插件", size=3), [])

    def test_windows_sample_the_whole_sentence_when_capped(self) -> None:
        text = "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉"
        sampled = cjk_windows(text, cap=5)
        self.assertEqual(len(sampled), 5)
        self.assertEqual(sampled[0], text[:3])
        self.assertEqual(sampled[-1], text[-3:])
        self.assertTrue(all(window in text for window in sampled))

    def test_fuzzy_candidates_find_the_chinese_lesson(self) -> None:
        node_id = self.long_lesson()
        self.assertEqual(self.store.fuzzy_candidate_ids(self.QUERY), [node_id])
        self.assertEqual(self.store.fuzzy_candidate_ids("插件"), [])

    def test_fuzzy_candidates_skip_persona_and_dead_nodes(self) -> None:
        self.store.add_node(
            "persona",
            model.validate_persona_body(
                {
                    "identity": {"name": "灵枢"},
                    "values": ["改 DSH 插件配置的时候先做什么"],
                }
            ),
            host="dsh",
            status="active",
            managed=True,
        )
        self.assertEqual(self.store.fuzzy_candidate_ids(self.QUERY), [])
        lesson_id = self.long_lesson()
        self.assertEqual(self.store.fuzzy_candidate_ids(self.QUERY), [lesson_id])
        episode = self.make_episode("改 DSH 插件配置的时候先做什么")
        self.store.add_evidence(lesson_id, episode, "插件配置的时候")
        self.store.set_status(lesson_id, "deprecated")
        self.assertEqual(self.store.fuzzy_candidate_ids(self.QUERY), [])

    def test_fuzzy_candidates_are_newest_first_and_bounded(self) -> None:
        self.long_lesson()
        newest = self.long_lesson()
        self.assertEqual(self.store.fuzzy_candidate_ids(self.QUERY, limit=1), [newest])


class EvidenceTest(StoreCase):
    def test_quote_must_come_from_episode(self) -> None:
        lesson_id = self.make_lesson()
        episode = self.make_episode()
        with self.assertRaises(model.EngramError):
            self.store.add_evidence(lesson_id, episode, "这句话不在 episode 里")
        self.store.add_evidence(lesson_id, episode, "先改 cordis.yml")
        self.assertEqual(len(self.store.list_evidence(lesson_id)), 1)

    def test_missing_episode_rejected(self) -> None:
        lesson_id = self.make_lesson()
        with self.assertRaises(model.EngramError):
            self.store.add_evidence(lesson_id, "ep_0000000000000000", "任意")

    def test_empty_quote_rejected(self) -> None:
        lesson_id = self.make_lesson()
        episode = self.make_episode()
        with self.assertRaises(model.EngramError):
            self.store.add_evidence(lesson_id, episode, "   ")

    def test_episode_is_immutable_and_content_addressed(self) -> None:
        first = self.make_episode("同样的内容")
        second = self.make_episode("同样的内容")
        self.assertEqual(first, second)
        path = self.store.episodes._path(first)
        self.assertTrue(path.exists())
        stat_before = path.stat().st_mtime_ns
        self.make_episode("同样的内容")
        self.assertEqual(path.stat().st_mtime_ns, stat_before)

    def test_crlf_and_lf_share_the_same_id(self) -> None:
        lf = episode_line("内容")
        crlf = lf.replace("\n", "\r\n")
        self.assertEqual(
            self.store.episodes.id_for_text(lf), self.store.episodes.id_for_text(crlf)
        )

    def test_non_json_line_rejected(self) -> None:
        with self.assertRaises(model.EngramError):
            self.store.episodes.put_text("not json")

    def test_empty_episode_rejected(self) -> None:
        with self.assertRaises(model.EngramError):
            self.store.episodes.put_text("\n\n")

    def test_persona_is_unique_per_host(self) -> None:
        body = model.validate_persona_body({"identity": {"name": "灵枢"}})
        self.store.add_node("persona", body, host="dsh", status="active", managed=True)
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.add_node(
                "persona", body, host="dsh", status="active", managed=True
            )


class EdgeTest(StoreCase):
    def test_add_and_list_edges(self) -> None:
        lesson_id = self.make_lesson()
        claim_id = self.read_claim()
        edge_id = self.store.add_edge(lesson_id, "contradicts", claim_id)
        self.assertEqual(self.store.add_edge(lesson_id, "contradicts", claim_id), edge_id)
        out = self.store.list_edges(lesson_id, direction="out")
        incoming = self.store.list_edges(claim_id, direction="in")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["dst"], claim_id)
        self.assertEqual(incoming[0]["direction"], "in")
        self.assertEqual(len(self.store.list_edges(claim_id)), 1)

    def test_unknown_relation_rejected(self) -> None:
        lesson_id = self.make_lesson()
        with self.assertRaises(model.EngramError):
            self.store.add_edge(lesson_id, "likes", lesson_id)

    def test_missing_endpoint_rejected(self) -> None:
        lesson_id = self.make_lesson()
        with self.assertRaises(model.EngramError):
            self.store.add_edge(lesson_id, "contradicts", "lesson_missing")

    def test_remove_edge(self) -> None:
        lesson_id = self.make_lesson()
        claim_id = self.read_claim()
        self.store.add_edge(lesson_id, "contradicts", claim_id)
        self.assertEqual(self.store.remove_edge(lesson_id, "contradicts", claim_id), 1)
        self.assertEqual(self.store.list_edges(lesson_id), [])


class PersonaVersionStorageTest(StoreCase):
    def test_versions_increment_and_latest_wins(self) -> None:
        persona_id = self.store.add_node(
            "persona",
            model.validate_persona_body({"identity": {"name": "灵枢", "role": "助手"}}),
            host="dsh",
            status="active",
            mode="work",
            managed=True,
        )
        first = self.store.record_persona_version(
            persona_id, {"identity": {"name": "灵枢"}}, "rendered-1", "hash-1", reason="create"
        )
        second = self.store.record_persona_version(
            persona_id, {"identity": {"name": "灵枢"}}, "rendered-2", "hash-2"
        )
        self.assertEqual((first, second), (1, 2))
        latest = self.store.latest_persona_version(persona_id)
        self.assertEqual(latest["version"], 2)
        self.assertEqual(latest["hash"], "hash-2")
        self.assertEqual(len(self.store.persona_versions(persona_id)), 2)


class TransactionTest(StoreCase):
    def test_rollback_on_error(self) -> None:
        lesson_id = self.make_lesson()
        with self.assertRaises(RuntimeError):
            with self.store.tx():
                self.store.conn.execute(
                    "UPDATE node SET status = 'validated' WHERE id = ?", (lesson_id,)
                )
                raise RuntimeError("boom")
        self.assertEqual(self.store.get_node(lesson_id)["status"], "draft")

    def test_nested_failure_rolls_back_only_inner_scope(self) -> None:
        lesson_id = self.make_lesson()
        with self.store.tx():
            self.store.conn.execute(
                "UPDATE node SET title = 'outer' WHERE id = ?", (lesson_id,)
            )
            try:
                with self.store.tx():
                    self.store.conn.execute(
                        "UPDATE node SET title = 'inner' WHERE id = ?", (lesson_id,)
                    )
                    raise RuntimeError("inner boom")
            except RuntimeError:
                pass
        self.assertEqual(self.store.get_node(lesson_id)["title"], "outer")

    def test_cascade_delete(self) -> None:
        lesson_id = self.make_lesson()
        episode = self.make_episode()
        self.store.add_evidence(lesson_id, episode, "先改 cordis.yml")
        with self.store.tx():
            self.store.conn.execute("DELETE FROM node WHERE id = ?", (lesson_id,))
        row = self.store.conn.execute(
            "SELECT COUNT(*) FROM node_evidence WHERE node_id = ?", (lesson_id,)
        ).fetchone()
        self.assertEqual(row[0], 0)


class StatsTest(StoreCase):
    def test_stats_shape(self) -> None:
        self.make_lesson()
        stats = self.store.stats()
        self.assertEqual(stats["schema_version"], SCHEMA_VERSION)
        self.assertEqual(stats["counts"]["node"], 1)
        self.assertEqual(stats["by_type"]["lesson"], 1)
        self.assertIn("engram.db", stats["db"])


if __name__ == "__main__":
    unittest.main()
