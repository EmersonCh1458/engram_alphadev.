"""P3c tests: automatic tagging (screen the week, fill the pool).

Everything here is pure logic - the prompt builder, the reply sanitizer, and
the time-window filter - so no GPU is needed.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tagger  # noqa: E402


def candidate(experience_id: str, *, updated="2026-10-20T00:00:00Z", pooled=False):
    return {
        "experience_id": experience_id,
        "updated_at": updated,
        "intent": "做点事",
        "outcome": "success",
        "actions": 2,
        "pooled": pooled,
    }


class WindowTest(unittest.TestCase):
    def test_recent_and_unpooled_survive(self) -> None:
        rows = [
            candidate("a", updated="2026-10-19T00:00:00Z"),
            candidate("b", updated="2026-09-01T00:00:00Z"),
            candidate("c", updated="2026-10-19T00:00:00Z", pooled=True),
        ]
        kept = tagger.window_candidates(
            rows, since_days=7, now_iso="2026-10-20T00:00:00Z"
        )
        self.assertEqual([item["experience_id"] for item in kept], ["a"])

    def test_window_boundary_is_inclusive(self) -> None:
        rows = [candidate("edge", updated="2026-10-13T00:00:00Z")]
        kept = tagger.window_candidates(
            rows, since_days=7, now_iso="2026-10-20T00:00:00Z"
        )
        self.assertEqual(len(kept), 1)

    def test_one_second_before_the_window_is_excluded(self) -> None:
        rows = [candidate("old", updated="2026-10-12T23:59:59Z")]
        kept = tagger.window_candidates(
            rows, since_days=7, now_iso="2026-10-20T00:00:00Z"
        )
        self.assertEqual(kept, [])

    def test_unparseable_timestamp_is_skipped_not_crashed(self) -> None:
        rows = [candidate("bad", updated="not-a-date")]
        self.assertEqual(
            tagger.window_candidates(rows, since_days=7, now_iso="2026-10-20T00:00:00Z"),
            [],
        )

    def test_bad_now_falls_back_to_current_time(self) -> None:
        rows = [candidate("a")]
        # Should not raise; result depends on the real clock, so only assert type.
        self.assertIsInstance(
            tagger.window_candidates(rows, since_days=7, now_iso="garbage"), list
        )


class ParseReplyTest(unittest.TestCase):
    def reply(self, items):
        import json

        return json.dumps({"items": items}, ensure_ascii=False)

    def test_valid_judgments_are_kept(self) -> None:
        text = self.reply([
            {"experience_id": "a", "tag": "worth_sleep", "reason": "约定"},
            {"experience_id": "b", "tag": "trivial", "reason": "闲聊"},
        ])
        kept = tagger.parse_reply(text, allowed_ids={"a", "b"})
        self.assertEqual([item["tag"] for item in kept], ["worth_sleep", "trivial"])

    def test_invented_id_is_dropped(self) -> None:
        # A screener must not be able to insert a row for a session it never saw.
        text = self.reply([{"experience_id": "ghost", "tag": "worth_sleep", "reason": "x"}])
        self.assertEqual(tagger.parse_reply(text, allowed_ids={"a"}), [])

    def test_unknown_tag_is_dropped(self) -> None:
        text = self.reply([{"experience_id": "a", "tag": "maybe", "reason": "x"}])
        self.assertEqual(tagger.parse_reply(text, allowed_ids={"a"}), [])

    def test_duplicate_ids_are_collapsed(self) -> None:
        text = self.reply([
            {"experience_id": "a", "tag": "trivial", "reason": "first"},
            {"experience_id": "a", "tag": "worth_sleep", "reason": "second"},
        ])
        kept = tagger.parse_reply(text, allowed_ids={"a"})
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["tag"], "trivial")

    def test_garbage_reply_yields_nothing(self) -> None:
        self.assertEqual(tagger.parse_reply("完全不是 JSON", allowed_ids={"a"}), [])

    def test_missing_items_key_yields_nothing(self) -> None:
        self.assertEqual(tagger.parse_reply('{"other": 1}', allowed_ids={"a"}), [])

    def test_reason_is_length_capped(self) -> None:
        text = self.reply([
            {"experience_id": "a", "tag": "trivial", "reason": "长" * 200}
        ])
        kept = tagger.parse_reply(text, allowed_ids={"a"})
        self.assertLessEqual(len(kept[0]["reason"]), 80)


class PromptTest(unittest.TestCase):
    def test_prompt_lists_every_candidate(self) -> None:
        messages = tagger.build_messages(
            [candidate("experience_a"), candidate("experience_b")]
        )
        body = messages[-1]["content"]
        self.assertIn("experience_a", body)
        self.assertIn("experience_b", body)

    def test_git_lines_are_labelled_as_reference_only(self) -> None:
        messages = tagger.build_messages(
            [candidate("a")], git_lines=["2026-10-19 abc 修复 bug"]
        )
        body = messages[-1]["content"]
        self.assertIn("仅供参考", body)
        self.assertIn("修复 bug", body)

    def test_node_titles_are_included_for_duplicate_detection(self) -> None:
        messages = tagger.build_messages(
            [candidate("a")], node_titles=["insight: 配置改动需重启"]
        )
        self.assertIn("配置改动需重启", messages[-1]["content"])

    def test_schema_requires_all_fields(self) -> None:
        item = tagger.TAG_SCHEMA["properties"]["items"]["items"]
        for key in ("experience_id", "tag", "reason"):
            self.assertIn(key, item["required"])
        self.assertEqual(
            item["properties"]["tag"]["enum"],
            ["worth_sleep", "trivial", "duplicate", "sensitive"],
        )


class PayloadTest(unittest.TestCase):
    def test_payload_is_marked_auto(self) -> None:
        payload = tagger.tagging_payload([{"experience_id": "a", "tag": "trivial"}])
        self.assertEqual(payload["source"], "auto")
        self.assertEqual(payload["version"], 1)

    def test_describe_counts_tags(self) -> None:
        text = tagger.describe(
            [candidate("a"), candidate("b")],
            [{"tag": "worth_sleep"}, {"tag": "trivial"}],
        )
        self.assertIn("候选 2", text)
        self.assertIn("worth_sleep=1", text)


if __name__ == "__main__":
    unittest.main()
