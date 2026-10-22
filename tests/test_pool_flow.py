"""P3c tests: the sleep pool and the flow description file.

Both are pure data, so nothing here needs a GPU or a model.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import flow, model, pool, sleep  # noqa: E402
from engram.config import resolve_paths  # noqa: E402
from engram.store import Store  # noqa: E402


class PoolCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.paths = resolve_paths(self._tmp.name)
        self.store = Store(self.paths)
        self.addCleanup(self.store.close)
        self.experience = self.store.add_node(
            "experience",
            {"intent": "改配置后要重启", "outcome": "success", "session_id": "s-1"},
            host="dsh",
        )
        self.other = self.store.add_node(
            "experience",
            {"intent": "问图片颜色", "outcome": "success", "session_id": "s-2"},
            host="dsh",
        )

    def payload(self, items, source="manual"):
        return {"version": 1, "source": source, "items": items}


class TagProtocolTest(PoolCase):
    def test_manual_batch_is_stored(self) -> None:
        outcome = pool.add_batch(
            self.store,
            self.payload([{"experience_id": self.experience, "tag": "worth_sleep",
                           "reason": "跨会话约定"}]),
        )
        self.assertEqual(outcome["added"], 1)
        rows = pool.list_entries(self.store)
        self.assertEqual(rows[0]["tag"], "worth_sleep")
        self.assertEqual(rows[0]["state"], "pending")
        self.assertEqual(rows[0]["source"], "manual")

    def test_repeat_is_idempotent(self) -> None:
        batch = self.payload([{"experience_id": self.experience, "tag": "worth_sleep"}])
        pool.add_batch(self.store, batch)
        second = pool.add_batch(self.store, batch)
        self.assertEqual(second, {"source": "manual", "added": 0, "updated": 0, "unchanged": 1})
        self.assertEqual(len(pool.list_entries(self.store)), 1)

    def test_retag_updates_in_place(self) -> None:
        pool.add_batch(self.store, self.payload([{"experience_id": self.experience, "tag": "worth_sleep"}]))
        outcome = pool.add_batch(
            self.store,
            self.payload([{"experience_id": self.experience, "tag": "trivial"}], source="auto"),
        )
        self.assertEqual(outcome["updated"], 1)
        rows = pool.list_entries(self.store)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tag"], "trivial")
        self.assertEqual(rows[0]["source"], "auto")

    def test_unknown_experience_rejects_the_whole_batch(self) -> None:
        with self.assertRaises(model.EngramError):
            pool.add_batch(
                self.store,
                self.payload(
                    [
                        {"experience_id": self.experience, "tag": "trivial"},
                        {"experience_id": "experience_missing", "tag": "worth_sleep"},
                    ]
                ),
            )
        # nothing was written, not even the valid first item
        self.assertEqual(pool.list_entries(self.store), [])

    def test_non_experience_node_is_refused(self) -> None:
        lesson = self.store.add_node("lesson", {"when": "a", "do": "b", "because": "c"}, host="dsh")
        with self.assertRaises(model.EngramError):
            pool.add_batch(self.store, self.payload([{"experience_id": lesson, "tag": "worth_sleep"}]))

    def test_unknown_tag_is_refused(self) -> None:
        with self.assertRaises(model.EngramError):
            pool.add_batch(self.store, self.payload([{"experience_id": self.experience, "tag": "maybe"}]))

    def test_unknown_source_is_refused(self) -> None:
        with self.assertRaises(model.EngramError):
            pool.add_batch(
                self.store,
                self.payload([{"experience_id": self.experience, "tag": "worth_sleep"}], source="robot"),
            )

    def test_unsupported_protocol_version_is_refused(self) -> None:
        with self.assertRaises(model.EngramError):
            pool.add_batch(
                self.store,
                {"version": 99, "source": "manual",
                 "items": [{"experience_id": self.experience, "tag": "worth_sleep"}]},
            )

    def test_empty_items_is_refused(self) -> None:
        with self.assertRaises(model.EngramError):
            pool.add_batch(self.store, {"version": 1, "source": "manual", "items": []})


class PoolStateTest(PoolCase):
    def add(self, tag="worth_sleep") -> str:
        pool.add_batch(self.store, self.payload([{"experience_id": self.experience, "tag": tag}]))
        return pool.list_entries(self.store)[0]["id"]

    def test_only_worth_sleep_entries_are_consumed(self) -> None:
        pool.add_batch(
            self.store,
            self.payload(
                [
                    {"experience_id": self.experience, "tag": "worth_sleep"},
                    {"experience_id": self.other, "tag": "trivial"},
                ]
            ),
        )
        self.assertEqual(pool.pending_experience_ids(self.store), [self.experience])

    def test_done_entries_stop_being_pending(self) -> None:
        entry = self.add()
        self.assertEqual(pool.pending_experience_ids(self.store), [self.experience])
        pool.set_state(self.store, entry, "done")
        self.assertEqual(pool.pending_experience_ids(self.store), [])

    def test_failed_entries_do_not_loop_forever(self) -> None:
        entry = self.add()
        pool.set_state(self.store, entry, "failed")
        self.assertEqual(pool.pending_experience_ids(self.store), [])

    def test_drop_keeps_the_experience_itself(self) -> None:
        entry = self.add()
        row = pool.drop(self.store, entry, reason="人工判断无需沉淀")
        self.assertEqual(row["state"], "skipped")
        self.assertIsNotNone(self.store.get_node(self.experience))

    def test_unknown_state_is_refused(self) -> None:
        entry = self.add()
        with self.assertRaises(model.EngramError):
            pool.set_state(self.store, entry, "archived")

    def test_missing_entry_raises(self) -> None:
        with self.assertRaises(model.EngramError):
            pool.set_state(self.store, "pool_missing", "done")


class FlowValidateTest(unittest.TestCase):
    def test_default_flow_is_valid(self) -> None:
        self.assertEqual(flow.validate(flow.load()), [])

    def test_default_flow_orders_stages(self) -> None:
        ids = [node["id"] for node in flow.order(flow.load())]
        self.assertLess(ids.index("tag"), ids.index("summarize"))
        self.assertLess(ids.index("summarize"), ids.index("cooldown"))
        self.assertLess(ids.index("cooldown"), ids.index("reflect"))
        self.assertLess(ids.index("reflect"), ids.index("structure"))

    def test_auto_is_off_by_default(self) -> None:
        self.assertFalse(flow.auto_enabled(flow.load()))

    def test_auto_can_be_enabled(self) -> None:
        body = flow.load()
        body["modes"]["auto"]["enabled"] = True
        self.assertTrue(flow.auto_enabled(body))

    def test_auto_gets_the_longer_summarize_budget(self) -> None:
        body = flow.load()
        manual = flow.mode_settings(body, "manual")["summarize_limit_minutes"]
        auto = flow.mode_settings(body, "auto")["summarize_limit_minutes"]
        self.assertEqual(manual, 120)
        self.assertEqual(auto, 180)

    def test_dangling_dependency_is_reported(self) -> None:
        body = flow.load()
        body["nodes"].append({"id": "extra", "kind": "structure", "model": "summarizer",
                              "after": ["nope"]})
        problems = flow.validate(body)
        self.assertTrue(any("不存在的节点 nope" in item for item in problems))

    def test_cycle_is_reported(self) -> None:
        body = flow.load()
        for node in body["nodes"]:
            if node["id"] == "summarize":
                node["after"] = ["structure"]
        problems = flow.validate(body)
        self.assertTrue(any("环" in item for item in problems))

    def test_duplicate_id_is_reported(self) -> None:
        body = flow.load()
        body["nodes"].append({"id": "tag", "kind": "tag", "model": "auto"})
        self.assertTrue(any("重复" in item for item in flow.validate(body)))

    def test_unknown_kind_is_reported(self) -> None:
        body = flow.load()
        body["nodes"].append({"id": "weird", "kind": "teleport", "model": "summarizer"})
        self.assertTrue(any("kind" in item for item in flow.validate(body)))

    def test_unknown_model_is_reported_when_checked(self) -> None:
        body = flow.load()
        problems = flow.validate(body, models=["summarizer"])
        self.assertTrue(any("未配置的模型 reflector" in item for item in problems))

    def test_missing_file_falls_back_to_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            body = flow.load(Path(tmp) / "absent.json")
        self.assertEqual(body["version"], flow.FLOW_VERSION)
        self.assertEqual(flow.validate(body), [])

    def test_broken_file_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "flow.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(model.EngramError):
                flow.load(path)

    def test_round_trips_through_json(self) -> None:
        body = flow.load()
        self.assertEqual(json.loads(json.dumps(body)), body)


class JobOrderTest(unittest.TestCase):
    """A flow must be able to describe the whole sleep process, not half of it."""

    def test_without_a_flow_the_builtin_order_is_used(self) -> None:
        self.assertEqual(sleep.job_order_from_flow(None), list(sleep.JOB_ORDER))

    def test_rule_jobs_are_valid_node_kinds(self) -> None:
        # decay/dedupe/... are rule-only stages; a flow that cannot name them
        # could not describe a real night.
        for kind in ("decay", "dedupe", "contradiction", "perception"):
            self.assertIn(kind, flow.NODE_KINDS)
            body = {
                "version": flow.FLOW_VERSION,
                "nodes": [{"id": "x", "kind": kind, "model": "summarizer"}],
            }
            self.assertEqual(flow.validate(body), [], kind)

    def test_flow_order_is_followed(self) -> None:
        body = {
            "version": flow.FLOW_VERSION,
            "nodes": [
                {"id": "b", "kind": "dedupe"},
                {"id": "a", "kind": "perception", "after": ["b"]},
            ],
        }
        self.assertEqual(sleep.job_order_from_flow(body), ["dedupe", "perception"])

    def test_nodes_outside_the_flow_are_not_run(self) -> None:
        body = {
            "version": flow.FLOW_VERSION,
            "nodes": [{"id": "only", "kind": "decay"}],
        }
        self.assertEqual(sleep.job_order_from_flow(body), ["decay"])

    def test_unknown_kind_is_skipped_not_fatal(self) -> None:
        body = {
            "version": flow.FLOW_VERSION,
            "nodes": [
                {"id": "a", "kind": "decay"},
                {"id": "b", "kind": "cooldown", "after": ["a"]},
            ],
        }
        # cooldown is a real kind but has no rule job behind it here
        self.assertEqual(sleep.job_order_from_flow(body), ["decay"])

    def test_malformed_flow_falls_back_to_builtin(self) -> None:
        self.assertEqual(
            sleep.job_order_from_flow({"nodes": "not a list"}), list(sleep.JOB_ORDER)
        )
        self.assertEqual(sleep.job_order_from_flow({"nodes": []}), list(sleep.JOB_ORDER))

    def test_cycle_does_not_hang_the_ordering(self) -> None:
        body = {
            "version": flow.FLOW_VERSION,
            "nodes": [
                {"id": "a", "kind": "decay", "after": ["b"]},
                {"id": "b", "kind": "dedupe", "after": ["a"]},
            ],
        }
        # ordering must terminate even if validation would have rejected it
        self.assertIsInstance(sleep.job_order_from_flow(body), list)


class AutoModeTest(unittest.TestCase):
    """The automatic entry point must respect the switch before doing anything."""

    def test_switch_is_off_in_the_shipped_flow(self) -> None:
        # If this ever flips, a scheduled task starts spending GPU time by
        # itself - the exact surprise the design forbids.
        self.assertFalse(flow.auto_enabled(flow.load()))

    def test_auto_settings_carry_the_longer_budget(self) -> None:
        settings = flow.mode_settings(flow.load(), "auto")
        self.assertEqual(settings["summarize_limit_minutes"], 180)
        self.assertEqual(settings["since_days"], 7)

    def test_missing_modes_block_means_disabled(self) -> None:
        self.assertFalse(flow.auto_enabled({"version": 1, "nodes": []}))


if __name__ == "__main__":
    unittest.main()
