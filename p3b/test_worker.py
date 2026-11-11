"""P3b worker tests: quote verification, JSON extraction, resume state.

These run without a GPU: the model-facing parts are exercised through the
pure helpers, so the suite stays fast and CI-friendly.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from worker import (  # noqa: E402
    RunLog,
    _insight_id,
    extract_json,
    load_config,
    spec_from,
    summary_budget,
    summary_retry_text,
)


class SummaryBudgetTest(unittest.TestCase):
    """The summarize stage must not drop long sessions on a flat token cap."""

    def test_short_sessions_keep_the_floor(self) -> None:
        self.assertEqual(summary_budget(0), 600)
        self.assertEqual(summary_budget(400), 600)

    def test_long_sessions_get_more_room(self) -> None:
        self.assertEqual(summary_budget(8000), 1000)
        self.assertGreater(summary_budget(8000), summary_budget(2000))

    def test_budget_never_exceeds_the_context_safe_cap(self) -> None:
        self.assertEqual(summary_budget(70000), 1100)

    def test_retry_uses_the_tail_of_a_long_session(self) -> None:
        text = "a" * 9000 + "tail"
        window = summary_retry_text(text)
        self.assertEqual(len(window), 4000)
        self.assertTrue(window.endswith("tail"))

    def test_short_sessions_are_retried_unchanged(self) -> None:
        text = "only a little text"
        self.assertEqual(summary_retry_text(text), text)


class ExtractJsonTest(unittest.TestCase):
    def test_plain_json(self) -> None:
        self.assertEqual(extract_json('{"a": 1}'), {"a": 1})

    def test_fenced_json(self) -> None:
        text = '```json\n{"a": 2}\n```'
        self.assertEqual(extract_json(text), {"a": 2})

    def test_json_with_prose_around(self) -> None:
        text = '好的，结果如下：{"a": 3} 以上。'
        self.assertEqual(extract_json(text), {"a": 3})

    def test_garbage_returns_none(self) -> None:
        self.assertIsNone(extract_json("完全不是 JSON"))
        self.assertIsNone(extract_json(""))
        self.assertIsNone(extract_json("[1,2,3]"))


class RunLogTest(unittest.TestCase):
    def test_resume_state_collects_summaries_and_cursor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = RunLog(Path(tmp) / "run.jsonl")
            log.append({"event": "summary", "experience": "exp_1", "summary": {"intent": "a"}})
            log.append({"event": "summary", "experience": "exp_2", "summary": {"intent": "b"}})
            log.append({"event": "cursor", "after": ["2026-01-01T00:00:00Z", "exp_2"]})
            state = log.state()
            self.assertEqual(set(state["summaries"]), {"exp_1", "exp_2"})
            self.assertEqual(state["cursor"], ["2026-01-01T00:00:00Z", "exp_2"])
            self.assertFalse(state["done"])

    def test_done_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = RunLog(Path(tmp) / "run.jsonl")
            log.append({"event": "done"})
            self.assertTrue(log.state()["done"])

    def test_missing_log_is_an_empty_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = RunLog(Path(tmp) / "absent.jsonl")
            state = log.state()
            self.assertEqual(state["summaries"], {})
            self.assertIsNone(state["cursor"])


class InsightHandoffTest(unittest.TestCase):
    """What the sleep job reads back: the ids of the insights we wrote.

    Shape taken from a real run: `engram remember --json` answers with
    `{"ok": true, "payload": {"node": "insight_...", ...}}`.
    """

    def test_id_is_read_from_the_cli_payload(self) -> None:
        event = {
            "event": "insight_written",
            "result": {"ok": True, "payload": {"node": "insight_9dcc", "status": "draft"}},
        }
        self.assertEqual(_insight_id(event), "insight_9dcc")

    def test_failed_write_yields_no_id(self) -> None:
        self.assertEqual(_insight_id({"result": {"ok": False, "error": "x"}}), "")
        self.assertEqual(_insight_id({}), "")

    def test_structure_facts_also_count_as_written_insights(self) -> None:
        # Regression: the structure stage logs `fact_written`, not
        # `insight_written` (real run p3b_5f350b858063 wrote
        # insight_a43687e0899d475c this way). Reading one name only made
        # `engram sleep run` report insights=0 and queue no emergence proposal
        # while the node sat in the database.
        with tempfile.TemporaryDirectory() as tmp:
            log = RunLog(Path(tmp) / "run.jsonl")
            log.append({
                "event": "fact_written",
                "text": "插件计划作为 DSH 第二界面",
                "insight": "insight_a43687e0899d475c",
                "result": {"ok": True, "payload": {"node": "insight_a43687e0899d475c"}},
            })
            log.append({"event": "done"})
            self.assertEqual(
                RunLog(log.path).state()["insights"], ["insight_a43687e0899d475c"]
            )

    def test_written_insights_survive_a_resume(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = RunLog(Path(tmp) / "run.jsonl")
            log.append({"event": "insight_written", "insight": "insight_a",
                        "result": {"ok": True, "payload": {"node": "insight_a"}}})
            log.append({"event": "insight_failed", "pattern": "x",
                        "result": {"ok": False}})
            log.append({"event": "done"})
            self.assertEqual(RunLog(log.path).state()["insights"], ["insight_a"])

    def test_generalizations_are_kept_for_the_caller(self) -> None:
        # They are proposals about existing nodes, so they must travel back to
        # the caller as data; dropping them here made a real run report
        # "0 proposals" while the log clearly held one.
        with tempfile.TemporaryDirectory() as tmp:
            log = RunLog(Path(tmp) / "run.jsonl")
            item = {"statement": "配置改动后需重启", "merges": ["a", "b"],
                    "supported_by": ["S1", "S2"], "confidence": 0.9}
            log.append({"event": "generalizations", "items": [item]})
            log.append({"event": "done"})
            self.assertEqual(RunLog(log.path).state()["generalizations"], [item])


class QuoteVerificationTest(unittest.TestCase):
    """The same rule the pipeline applies: a quote must exist verbatim."""

    @staticmethod
    def verify(source: str, quote: str) -> bool:
        return bool(source) and bool(quote) and quote in source

    def test_literal_quote_accepted(self) -> None:
        source = "用户说：又是修改配置后需要重启宿主才生效"
        self.assertTrue(self.verify(source, "又是修改配置后需要重启宿主才生效"))

    def test_paraphrase_rejected(self) -> None:
        source = "用户说：又是修改配置后需要重启宿主才生效"
        # reordered wording: the meaning is the same, the bytes are not
        self.assertFalse(self.verify(source, "配置改完要重启宿主才生效"))

    def test_unknown_episode_rejected(self) -> None:
        self.assertFalse(self.verify("", "任意片段"))

    def test_empty_quote_rejected(self) -> None:
        self.assertFalse(self.verify("有内容", ""))


class ConfigTest(unittest.TestCase):
    def test_measured_ngl_values_are_loaded(self) -> None:
        config = load_config(Path(__file__).resolve().parent / "config.json")
        summarizer = spec_from(config, "summarizer")
        reflector = spec_from(config, "reflector")
        # measured on this machine: 4B fully on GPU, 12B peak at 36 layers
        self.assertEqual(summarizer.ngl, 99)
        self.assertEqual(reflector.ngl, 36)

    def test_reflector_keeps_multimodal_projector(self) -> None:
        config = load_config(Path(__file__).resolve().parent / "config.json")
        reflector = spec_from(config, "reflector")
        self.assertIsNotNone(reflector.mmproj, "不允许省略多模态投影")
        self.assertTrue(str(reflector.mmproj).endswith(".gguf"))


class VisionRoutingTest(unittest.TestCase):
    """A picture must be read by a model that can actually see it."""

    def setUp(self) -> None:
        from server_mgr import ModelSpec

        self.ModelSpec = ModelSpec
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def pipeline(self, *, summarizer_mmproj, reflector_mmproj, vision_mmproj=None):
        """Build just enough of Pipeline to exercise vision_spec()."""

        class Fake:
            pass

        fake = Fake()
        fake.summarizer = self.ModelSpec(
            "summarizer", Path(self._tmp.name), summarizer_mmproj, 99, 2048
        )
        fake.reflector = self.ModelSpec(
            "reflector", Path(self._tmp.name), reflector_mmproj, 36, 4096
        )
        fake.vision = (
            self.ModelSpec("vision", Path(self._tmp.name), vision_mmproj, 99, 4096)
            if vision_mmproj
            else None
        )
        fake.vision_spec = VisionRoutingTest._bind(fake)
        return fake

    @staticmethod
    def _bind(fake):
        from worker import Pipeline

        return Pipeline.vision_spec.__get__(fake)

    def test_projector_model_is_chosen_for_images(self) -> None:
        fake = self.pipeline(summarizer_mmproj=None, reflector_mmproj=Path("mm.gguf"))
        self.assertEqual(fake.vision_spec().name, "reflector")
        # a machine whose projector sits on the small model also works
        fake = self.pipeline(summarizer_mmproj=Path("mm.gguf"), reflector_mmproj=None)
        self.assertEqual(fake.vision_spec().name, "summarizer")

    def test_summarizer_with_projector_handles_vision_itself(self) -> None:
        # The common case: one model does both, so no swap is ever needed.
        fake = self.pipeline(summarizer_mmproj=Path("mm.gguf"), reflector_mmproj=Path("mm.gguf"))
        fake.vision = None
        self.assertEqual(fake.vision_spec().name, "summarizer")

    def test_dedicated_vision_model_wins_when_configured(self) -> None:
        fake = self.pipeline(summarizer_mmproj=None, reflector_mmproj=Path("mm.gguf"))
        fake.vision = self.ModelSpec("vision", Path(self._tmp.name), Path("v.gguf"), 99, 4096)
        self.assertEqual(fake.vision_spec().name, "vision")

    def test_no_projector_anywhere_refuses_instead_of_guessing(self) -> None:
        from server_mgr import ServerError

        fake = self.pipeline(summarizer_mmproj=None, reflector_mmproj=None)
        fake.vision = None
        with self.assertRaises(ServerError):
            fake.vision_spec()


class ImagePayloadTest(unittest.TestCase):
    """`chat(images=…)` must refuse rather than silently drop the picture."""

    def manager(self):
        from server_mgr import ServerManager

        return ServerManager(
            exe=Path("x"), host="127.0.0.1", port=1, log_path=Path("x.log")
        )

    def test_images_require_a_projector(self) -> None:
        from server_mgr import ServerError

        manager = self.manager()
        manager.current = None  # no server running, therefore no projector
        with self.assertRaises(ServerError):
            manager.chat([{"role": "user", "content": "看图"}], images=["AAAA"])

    def test_images_attach_to_the_last_user_turn(self) -> None:
        from server_mgr import _with_images

        messages = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "第一句"},
            {"role": "assistant", "content": "回复"},
            {"role": "user", "content": "看图"},
        ]
        out = _with_images(messages, ["AAAA"])
        self.assertEqual(out[-1]["content"][0], {"type": "text", "text": "看图"})
        self.assertEqual(out[-1]["content"][1]["type"], "image_url")
        self.assertIn("base64,AAAA", out[-1]["content"][1]["image_url"]["url"])
        self.assertEqual(out[1]["content"], "第一句")

    def test_images_without_a_user_turn_is_an_error(self) -> None:
        from server_mgr import ServerError, _with_images

        with self.assertRaises(ServerError):
            _with_images([{"role": "system", "content": "sys"}], ["AAAA"])


class SchemaEvolutionTest(unittest.TestCase):
    """The two shared schemas gained fields; both sides must stay in step."""

    def test_summarize_schema_requires_facts(self) -> None:
        from prompts import SUMMARIZE_SCHEMA

        self.assertIn("facts", SUMMARIZE_SCHEMA["required"])
        fact = SUMMARIZE_SCHEMA["properties"]["facts"]["items"]
        self.assertIn("text", fact["required"])
        self.assertIn("kind", fact["required"])

    def test_fact_kinds_are_enumerated(self) -> None:
        from prompts import SUMMARIZE_SCHEMA

        kinds = SUMMARIZE_SCHEMA["properties"]["facts"]["items"]["properties"]["kind"]["enum"]
        for expected in ("convention", "environment", "preference", "decision", "api"):
            self.assertIn(expected, kinds)

    def test_reflect_schema_requires_generalizations(self) -> None:
        from prompts import REFLECT_SCHEMA

        self.assertIn("generalizations", REFLECT_SCHEMA["required"])
        item = REFLECT_SCHEMA["properties"]["generalizations"]["items"]
        for key in ("statement", "merges", "supported_by", "confidence"):
            self.assertIn(key, item["required"])

    def test_summarize_prompt_mentions_images_only_when_present(self) -> None:
        from prompts import summarize_messages

        plain = summarize_messages("abc")
        self.assertNotIn("张图片", plain[-1]["content"])
        with_image = summarize_messages("abc", image_count=2)
        self.assertIn("2 张图片", with_image[-1]["content"])


class PoolReadTest(unittest.TestCase):
    """`experiences_in_pool` must honour tag and state, not just existence."""

    def setUp(self) -> None:
        import sqlite3

        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            "CREATE TABLE node (id TEXT PRIMARY KEY, type TEXT, title TEXT, body TEXT,"
            " updated_at TEXT, status TEXT)"
        )
        self.conn.execute(
            "CREATE TABLE sleep_pool (id TEXT PRIMARY KEY, experience_id TEXT,"
            " state TEXT, tag TEXT, created_at TEXT)"
        )

    def tearDown(self) -> None:
        self.conn.close()

    def node(self, node_id: str) -> None:
        self.conn.execute(
            "INSERT INTO node VALUES (?,?,?,?,?,?)",
            (node_id, "experience", "t", '{"intent":"x"}', "2026-01-01", "draft"),
        )

    def entry(self, entry_id: str, experience: str, state: str, tag: str) -> None:
        self.conn.execute(
            "INSERT INTO sleep_pool VALUES (?,?,?,?,?)",
            (entry_id, experience, state, tag, "2026-01-01"),
        )

    def test_only_pending_worth_sleep_is_returned(self) -> None:
        from bridge import StoreBridge

        for name in ("e1", "e2", "e3", "e4"):
            self.node(name)
        self.entry("p1", "e1", "pending", "worth_sleep")
        self.entry("p2", "e2", "pending", "trivial")
        self.entry("p3", "e3", "done", "worth_sleep")
        self.entry("p4", "e4", "pending", "worth_sleep")
        bridge = StoreBridge.__new__(StoreBridge)
        ids = [item["id"] for item in bridge.experiences_in_pool(self.conn)]
        self.assertEqual(ids, ["e1", "e4"])

    def test_empty_pool_returns_nothing(self) -> None:
        from bridge import StoreBridge

        bridge = StoreBridge.__new__(StoreBridge)
        self.assertEqual(bridge.experiences_in_pool(self.conn), [])


class BudgetTest(unittest.TestCase):
    """`budget.reflect_calls` must actually stop the run, not just exist."""

    def make(self, limit, calls):
        from worker import BudgetExceeded, Pipeline

        class Fake:
            pass

        fake = Fake()
        fake.budget = {"minutes": 90, "reflect_calls": limit}
        fake.calls_made = []

        class Manager:
            def chat(self, **kwargs):
                fake.calls_made.append(kwargs)
                return {"_tok_s": 1.0, "usage": {"completion_tokens": 1}}

        fake.manager = Manager()
        fake.call_model = Pipeline.call_model.__get__(fake)
        fake.limit = limit
        return fake, BudgetExceeded

    def test_calls_are_counted(self) -> None:
        fake, _ = self.make(limit=10, calls=0)
        with tempfile.TemporaryDirectory() as tmp:
            log = RunLog(Path(tmp) / "run.jsonl")
            state = {"calls": 0}
            fake.call_model(log, state, "summarize", messages=[])
            fake.call_model(log, state, "reflect", messages=[])
            self.assertEqual(state["calls"], 2)
            events = [e for e in RunLog(log.path).events() if e["event"] == "llm_call"]
            self.assertEqual(len(events), 2)
            self.assertEqual([e["stage"] for e in events], ["summarize", "reflect"])

    def test_exhausted_budget_refuses_the_call(self) -> None:
        fake, BudgetExceeded = self.make(limit=1, calls=0)
        with tempfile.TemporaryDirectory() as tmp:
            log = RunLog(Path(tmp) / "run.jsonl")
            state = {"calls": 1}
            with self.assertRaises(BudgetExceeded):
                fake.call_model(log, state, "reflect", messages=[])
            # The model was never asked, and the counter did not move.
            self.assertEqual(fake.calls_made, [])
            self.assertEqual(state["calls"], 1)

    def test_zero_limit_means_unlimited(self) -> None:
        # 0/absent must not silently mean "no calls allowed".
        fake, _ = self.make(limit=0, calls=0)
        with tempfile.TemporaryDirectory() as tmp:
            log = RunLog(Path(tmp) / "run.jsonl")
            state = {"calls": 500}
            fake.call_model(log, state, "summarize", messages=[])
            self.assertEqual(len(fake.calls_made), 1)

    def test_paused_run_inherits_its_spend(self) -> None:
        # A resumed night must not get a fresh allowance.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.jsonl"
            log = RunLog(path)
            for _ in range(3):
                log.append({"event": "llm_call", "stage": "summarize", "n": 1})
            log.append({"event": "paused", "reason": "budget"})
            self.assertEqual(RunLog(path).state()["calls"], 3)


if __name__ == "__main__":
    unittest.main()

