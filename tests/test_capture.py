"""P2 capture tests: event normalization, idempotency, quotes, DSH zstd path."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import capture, model  # noqa: E402
from engram.config import resolve_paths  # noqa: E402
from engram.store import Store  # noqa: E402

HEADER = {
    "type": "session",
    "version": 4,
    "id": "session-test-0001",
    "createdAt": 1700000000000,
    "cwd": r"C:\test\engram",
}


def event(event_type: str, data: dict, *, seq: int = 1, time: int = 1700000000000) -> dict:
    return {"type": event_type, "seq": seq, "time": time, "data": data}


def user(text: str, *, turn: int = 1) -> dict:
    return event("user/message", {"turn": turn, "content": [{"type": "text", "text": text}]})


def assistant(text: str, *, turn: int = 1, step: int = 1) -> dict:
    return event(
        "assistant/message",
        {"turn": turn, "step": step, "message": {"role": "assistant",
         "content": [{"type": "text", "text": text}]}},
    )


def tool_call(name: str, arguments: str, *, turn: int = 1, step: int = 1) -> dict:
    return event(
        "tool/call",
        {"turn": turn, "step": step, "callId": "call_1", "name": name, "arguments": arguments},
    )


def tool_result(text: str, *, error: bool = False, turn: int = 1, step: int = 1) -> dict:
    return event(
        "tool/result",
        {"turn": turn, "step": step, "toolCallId": "call_1", "isError": error,
         "message": {"role": "tool", "content": [{"type": "text", "text": text}]}},
    )


def turn_end(kind: str, inner: str = "user") -> dict:
    return event("turn/end", {"turn": 1, "reason": {"kind": kind, "reason": {"kind": inner}}})


class ParseEventsTest(unittest.TestCase):
    def test_basic_normalization(self) -> None:
        captured = capture.parse_events(
            [
                HEADER,
                user("改 DSH 插件配置"),
                assistant("先改 cordis.yml"),
                tool_call("pwsh", '{"command":"x"}'),
                tool_result("Ran 3 tests in 0.1s\nOK"),
                turn_end("completed"),
            ]
        )
        self.assertEqual(captured.session_id, "session-test-0001")
        self.assertEqual(captured.project, "engram")
        self.assertEqual(captured.outcome, "success")
        self.assertEqual(captured.first_user_text, "改 DSH 插件配置")
        self.assertEqual(
            [record["kind"] for record in captured.records],
            ["user", "assistant", "tool_call", "tool_result", "turn_end"],
        )
        self.assertEqual(captured.signals["tool_calls"], 1)
        self.assertEqual(captured.signals["test_ok"], 1)
        self.assertEqual(captured.actions, ["pwsh"])

    def test_turn_end_as_first_record_keeps_truncation_state_bound(self) -> None:
        # session-3022: the first capturable record was a turn/end (the session
        # started, then ended without a message of its own). `truncated` used to
        # be bound only by the _cap() branches, so this raised UnboundLocalError.
        captured = capture.parse_events([HEADER, turn_end("completed")])
        self.assertEqual([record["kind"] for record in captured.records], ["turn_end"])
        self.assertEqual(captured.outcome, "success")

    def test_non_user_message_kinds_are_not_user_turns(self) -> None:
        # Real DSH sessions carry hundreds of runtime-context snapshots; only a
        # person typing becomes an experience. Otherwise injected memory feeds
        # itself back into the next episode.
        runtime = event(
            "user/message",
            {
                "turn": 1,
                "content": [{"type": "text", "text": "Current runtime context. This snapshot..."}],
                "source": {"kind": "runtime-context", "form": "snapshot", "sections": []},
            },
            seq=2,
        )
        approval = event(
            "user/message",
            {
                "turn": 1,
                "content": [{"type": "text", "text": "The approval policy changed"}],
                "source": {"kind": "user-approval"},
            },
            seq=3,
        )
        captured = capture.parse_events(
            [HEADER, approval, runtime, user("真的用户输入"), assistant("好"), turn_end("completed")]
        )
        kinds = [record["kind"] for record in captured.records]
        self.assertEqual(kinds, ["user", "assistant", "turn_end"])
        self.assertEqual(captured.first_user_text, "真的用户输入")
        self.assertEqual(
            captured.signals["skipped_user_kinds"],
            {"runtime-context": 1, "user-approval": 1},
        )

    def test_relay_message_is_not_a_user_turn(self) -> None:
        relay = event(
            "user/message",
            {
                "turn": 1,
                "content": [{"type": "text", "text": "Agent 22c62c88 sent a message"}],
                "source": {"kind": "user", "form": "relay"},
            },
            seq=2,
        )
        captured = capture.parse_events([HEADER, relay, user("本人输入"), turn_end("completed")])
        self.assertEqual(captured.first_user_text, "本人输入")
        self.assertEqual(captured.signals["skipped_user_kinds"], {"relay": 1})

    def test_missing_source_still_counts_as_user(self) -> None:
        # Plain JSONL fixtures and other hosts omit `source`; dropping them
        # would make capture silently lose every turn.
        captured = capture.parse_events([HEADER, user("没有 source 的输入")])
        self.assertEqual(captured.records[0]["kind"], "user")
        self.assertNotIn("skipped_user_kinds", captured.signals)

    def test_outcome_mapping(self) -> None:
        base = [HEADER, user("做点事")]
        self.assertEqual(
            capture.parse_events(base + [turn_end("aborted", "user")]).outcome, "partial"
        )
        self.assertEqual(
            capture.parse_events(base + [turn_end("failed")]).outcome, "fail"
        )
        self.assertEqual(capture.parse_events(base).outcome, "unknown")

    def test_text_caps_are_marked(self) -> None:
        captured = capture.parse_events([HEADER, user("做点事"), assistant("很" * 5000)])
        assistant_record = captured.records[1]
        self.assertTrue(assistant_record["truncated"])
        self.assertEqual(len(assistant_record["text"]), capture.MAX_ASSISTANT_TEXT)

    def test_record_limit_inserts_marker(self) -> None:
        events = [HEADER] + [user(f"消息 {index}") for index in range(6)]
        captured = capture.parse_events(events, max_records=3)
        kinds = [record["kind"] for record in captured.records]
        self.assertIn("truncated", kinds)
        self.assertEqual(len(captured.records), 4)


# 1x1 PNG
_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmM"
    "IQAAAABJRU5ErkJggg=="
)


def user_with_image(text: str, data: str = _PNG_B64, *, mime: str = "image/png") -> dict:
    content = [{"type": "text", "text": text}] if text else []
    content.append({"type": "image", "mimeType": mime, "data": data})
    return event("user/message", {"turn": 1, "content": content})


class ImageCaptureTest(unittest.TestCase):
    """A picture the user sent is part of the session, not decoration."""

    def test_image_bytes_survive_into_the_episode(self) -> None:
        captured = capture.parse_events([HEADER, user_with_image("看这张截图")])
        record = captured.records[0]
        self.assertEqual(record["text"], "看这张截图")
        self.assertEqual(len(record["images"]), 1)
        self.assertEqual(record["images"][0]["data"], _PNG_B64)
        self.assertEqual(record["images"][0]["media_type"], "image/png")

    def test_image_only_message_is_not_dropped(self) -> None:
        captured = capture.parse_events([HEADER, user_with_image("")])
        self.assertEqual(captured.records[0]["kind"], "user")
        self.assertEqual(captured.records[0]["text"], "")
        self.assertEqual(len(captured.records[0]["images"]), 1)

    def test_data_url_prefix_is_stripped(self) -> None:
        captured = capture.parse_events(
            [HEADER, user_with_image("看图", f"data:image/jpeg;base64,{_PNG_B64}")]
        )
        image = captured.records[0]["images"][0]
        self.assertEqual(image["data"], _PNG_B64)
        self.assertEqual(image["media_type"], "image/jpeg")

    def test_invalid_base64_is_replaced_by_a_placeholder(self) -> None:
        captured = capture.parse_events([HEADER, user_with_image("看图", "这不是 base64!!")])
        image = captured.records[0]["images"][0]
        self.assertEqual(image["data"], "")
        self.assertIn("base64", image["placeholder"])

    def test_oversized_image_is_flagged_not_silently_dropped(self) -> None:
        huge = "A" * ((capture.MAX_IMAGE_BYTES // 3 + 1) * 4)
        captured = capture.parse_events([HEADER, user_with_image("看图", huge)])
        image = captured.records[0]["images"][0]
        self.assertEqual(image["data"], "")
        self.assertIn("MB", image["placeholder"])

    def test_messages_without_images_have_no_images_key(self) -> None:
        captured = capture.parse_events([HEADER, user("只有文字")])
        self.assertNotIn("images", captured.records[0])

    def test_tool_error_signal(self) -> None:
        captured = capture.parse_events(
            [HEADER, user("跑一下"), tool_call("pwsh", "{}"), tool_result("boom", error=True)]
        )
        self.assertEqual(captured.signals["tool_errors"], 1)

    def test_header_only_rejected(self) -> None:
        with self.assertRaises(model.EngramError):
            capture.parse_events([HEADER])


class SafeQuoteTest(unittest.TestCase):
    def test_uses_escape_free_run(self) -> None:
        text = '他说"你好"\n然后把插件配置文档更新为最新版本'
        quote = capture.safe_quote(text)
        self.assertEqual(quote, "然后把插件配置文档更新为最新版本")

    def test_short_runs_are_dropped(self) -> None:
        self.assertEqual(capture.safe_quote('a"b'), "")


class CaptureSessionTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = Store(resolve_paths(self._tmp.name))
        self.addCleanup(self.store.close)

    def captured(self, extra: str = "") -> capture.CapturedSession:
        events = [
            HEADER,
            user("把插件配置改成新的"),
            assistant("先改 cordis.yml"),
            tool_call("pwsh", "{}"),
            tool_result("Ran 2 tests in 0.1s\nOK"),
            turn_end("completed"),
        ]
        if extra:
            events.append(user(extra, turn=2))
        return capture.parse_events(events)

    def test_created_has_session_evidence_and_outcome(self) -> None:
        result = capture.capture_session(self.store, self.captured())
        self.assertEqual(result["status"], "created")
        node = self.store.get_node(result["experience"])
        self.assertEqual(node["type"], "experience")
        self.assertEqual(node["status"], "draft")
        self.assertEqual(node["body"]["session_id"], "session-test-0001")
        self.assertEqual(node["body"]["outcome"], "success")
        evidence = self.store.list_evidence(result["experience"])
        self.assertEqual(len(evidence), 1)
        self.assertIn(evidence[0]["quote"], self.store.episodes.text(result["episode"]))

    def test_same_content_is_idempotent(self) -> None:
        first = capture.capture_session(self.store, self.captured())
        second = capture.capture_session(self.store, self.captured())
        self.assertEqual(second["status"], "unchanged")
        self.assertEqual(first["experience"], second["experience"])
        self.assertEqual(len(self.store.list_nodes(node_type="experience")), 1)

    def test_appended_session_updates_same_card(self) -> None:
        first = capture.capture_session(self.store, self.captured())
        second = capture.capture_session(self.store, self.captured(extra="再补一条"))
        self.assertEqual(second["status"], "updated")
        self.assertEqual(first["experience"], second["experience"])
        self.assertNotEqual(first["episode"], second["episode"])
        self.assertEqual(len(self.store.list_nodes(node_type="experience")), 1)
        self.assertEqual(len(self.store.list_evidence(first["experience"])), 2)

    def test_body_keeps_p3_signals(self) -> None:
        result = capture.capture_session(self.store, self.captured())
        body = self.store.get_node(result["experience"])["body"]
        for key in ("signals", "actions", "evidence_episodes", "cwd"):
            self.assertIn(key, body)
        self.assertEqual(body["signals"]["tool_calls"], 1)
        self.assertEqual(body["signals"]["turn_outcomes"], ["success"])

    def test_evidence_episodes_accumulate(self) -> None:
        first = capture.capture_session(self.store, self.captured())
        second = capture.capture_session(self.store, self.captured(extra="再补一条"))
        body = self.store.get_node(first["experience"])["body"]
        self.assertEqual(body["evidence_episodes"], [first["episode"], second["episode"]])

    def test_session_without_text_user_is_rejected_before_writing(self) -> None:
        captured = capture.parse_events(
            [
                HEADER,
                event("tool/call", {"turn": 1, "step": 1, "name": "pwsh", "arguments": "{}"}),
                turn_end("completed"),
            ]
        )
        self.assertEqual(captured.first_user_text, "")
        with self.assertRaises(model.EngramError):
            capture.capture_session(self.store, captured)
        self.assertEqual(self.store.list_nodes(node_type="experience"), [])

    def test_session_id_is_unique_at_database_level(self) -> None:
        import sqlite3

        result = capture.capture_session(self.store, self.captured())
        body = {
            "intent": "另一个进程",
            "outcome": "unknown",
            "session_id": "session-test-0001",
        }
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.add_node("experience", body, host="dsh", status="draft")
        self.assertEqual(len(self.store.list_nodes(node_type="experience")), 1)
        self.assertEqual(result["experience"], self.store.list_nodes(node_type="experience")[0]["id"])


class LoadSessionTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_plain_jsonl_file(self) -> None:
        path = Path(self._tmp.name) / "session.jsonl"
        lines = [HEADER, user("普通 JSONL 输入"), turn_end("completed")]
        path.write_text(
            "\n".join(json.dumps(item, ensure_ascii=False) for item in lines) + "\n",
            encoding="utf-8",
        )
        captured, source = capture.load_session(file=path)
        self.assertEqual(captured.session_id, "session-test-0001")
        self.assertEqual(source, path)

    def test_read_header_from_plain_jsonl(self) -> None:
        path = Path(self._tmp.name) / "session.jsonl"
        path.write_text(
            json.dumps(HEADER, ensure_ascii=False) + "\n" + json.dumps(user("做点事")) + "\n",
            encoding="utf-8",
        )
        header = capture.read_session_header(path)
        self.assertEqual(header["id"], "session-test-0001")
        self.assertEqual(header["version"], 4)

    def test_read_header_failure_is_an_empty_dict(self) -> None:
        missing = Path(self._tmp.name) / "missing.jsonl"
        self.assertEqual(capture.read_session_header(missing), {})
        bad = Path(self._tmp.name) / "bad.jsonl"
        bad.write_text("not json\n", encoding="utf-8")
        self.assertEqual(capture.read_session_header(bad), {})
        bad_zstd = Path(self._tmp.name) / "bad.zstd"
        bad_zstd.write_bytes(b"not a zstd frame")
        self.assertEqual(capture.read_session_header(bad_zstd), {})

    def test_read_header_decodes_only_the_first_zstd_frame(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("no node")
        # Two frames: the header lives in the first, later events must not be
        # needed (and a full decompress of a big log would be wasteful).
        path = Path(self._tmp.name) / "session.v4.jsonl.zstd"
        header = {**HEADER, "id": "session-zstd-0001"}
        body = user("第二帧里的事件")
        code = (
            "const fs=require('node:fs'),z=require('node:zlib');"
            "const [out,head,body]=process.argv.slice(1);"
            "fs.writeFileSync(out,Buffer.concat(["
            "z.zstdCompressSync(Buffer.from(head)),"
            "z.zstdCompressSync(Buffer.from(body))]));"
        )
        proc = subprocess.run(
            [
                node,
                "-e",
                code,
                str(path),
                json.dumps(header, ensure_ascii=False) + "\n",
                json.dumps(body, ensure_ascii=False) + "\n",
            ],
            capture_output=True,
        )
        if proc.returncode != 0:
            self.skipTest("node build has no zstd support")
        decoded = capture.read_session_header(path)
        self.assertEqual(decoded["id"], "session-zstd-0001")
        self.assertEqual(decoded["version"], 4)

    def test_missing_node_reports_actionable_error(self) -> None:
        path = Path(self._tmp.name) / "session.v4.jsonl.zstd"
        path.write_bytes(b"\x28\xb5\x2f\xfd")
        with mock.patch.object(capture.shutil, "which", return_value=None):
            with self.assertRaises(model.EngramError) as caught:
                capture.decompress_zstd(path)
        self.assertIn("Node", str(caught.exception))

    def test_short_prefix_resolution(self) -> None:
        sessions = [
            {"session_id": "session-abcd-0001", "path": "a", "mtime": 2, "bytes": 10},
            {"session_id": "session-abcd-0002", "path": "b", "mtime": 1, "bytes": 10},
        ]
        with self.assertRaises(model.EngramError):
            capture.resolve_session(sessions, session="session-abcd")
        self.assertEqual(
            capture.resolve_session(sessions, session="session-abcd-0002")["path"], "b"
        )
        self.assertEqual(capture.resolve_session(sessions, latest=True)["path"], "a")


class SubagentHeaderTest(unittest.TestCase):
    """A spawned worker is marked explicitly; fork lineage alone is not."""

    def captured(self, header: dict):
        return capture.parse_events(
            [header, user("做点事"), assistant("好"), turn_end("completed")]
        )

    def test_origin_subagent_is_a_subagent(self) -> None:
        captured = self.captured({**HEADER, "origin": "subagent"})
        self.assertTrue(captured.subagent)
        self.assertTrue(capture.is_subagent_header({**HEADER, "origin": "subagent"}))

    def test_positive_delegation_depth_is_a_subagent(self) -> None:
        captured = self.captured({**HEADER, "delegationDepth": 1})
        self.assertTrue(captured.subagent)
        self.assertTrue(capture.is_subagent_header({**HEADER, "delegationDepth": "2"}))

    def test_parent_session_alone_is_not_a_subagent(self) -> None:
        # A fork keeps the parent link but is still the user's own conversation.
        captured = self.captured({**HEADER, "parentSession": "session-parent"})
        self.assertFalse(captured.subagent)
        self.assertFalse(
            capture.is_subagent_header(
                {**HEADER, "parentSession": "session-parent", "delegationDepth": 0}
            )
        )


class SessionDiscoveryTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name) / "home"
        self.root = self.home / "sessions"

    def write_session(
        self, session_id: str, filename: str = "session.v4.jsonl.zstd", *, mtime: int = 100
    ) -> Path:
        folder = self.root / "bucket" / session_id
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / filename
        path.write_bytes(b"\x28\xb5\x2f\xfd")
        os.utime(path, (mtime, mtime))
        return path

    def test_multiple_versions_in_one_directory_list_only_the_highest(self) -> None:
        self.write_session("session-old-format", "session.v3.jsonl.zstd")
        self.write_session("session-new-format", "session.v4.jsonl.zstd")
        self.write_session("session-new-format", "session.v3.jsonl.zstd")

        listed = capture.list_dsh_sessions(self.home)
        self.assertEqual(len(listed), 2)
        by_id = {item["session_id"]: item for item in listed}
        self.assertEqual(by_id["session-new-format"]["version"], 4)
        self.assertTrue(by_id["session-new-format"]["path"].endswith("session.v4.jsonl.zstd"))
        self.assertEqual(by_id["session-old-format"]["version"], 3)

    def test_plain_name_is_version_one(self) -> None:
        self.write_session("session-plain", "session.jsonl.zstd")
        self.assertEqual(capture.list_dsh_sessions(self.home)[0]["version"], 1)

    def test_v3_only_directory_is_still_listed(self) -> None:
        self.write_session("session-v3-only", "session.v3.jsonl.zstd")
        listed = capture.list_dsh_sessions(self.home)
        self.assertEqual([item["session_id"] for item in listed], ["session-v3-only"])
        self.assertEqual(listed[0]["version"], 3)

    def test_latest_is_sorted_by_mtime_descending(self) -> None:
        self.write_session("session-a", mtime=100)
        self.write_session("session-b", mtime=200)
        self.assertEqual(
            [item["session_id"] for item in capture.list_dsh_sessions(self.home)],
            ["session-b", "session-a"],
        )


class LatestSessionTest(unittest.TestCase):
    """`--latest` means the conversation the user just had, not a late worker."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name) / "home"
        self.main = self._session("session-main", mtime=100)
        self.sub = self._session("session-sub", origin="subagent", mtime=300)

    def _session(
        self, session_id: str, *, origin: str | None = None, mtime: int = 100
    ) -> Path:
        folder = self.home / "sessions" / "bucket" / session_id
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "session.v4.jsonl.zstd"
        path.write_bytes(b"\x28\xb5\x2f\xfd")
        os.utime(path, (mtime, mtime))
        return path

    def _header(self, path: Path) -> dict:
        sid = Path(path).parent.name
        header = dict(HEADER, id=sid)
        if sid.startswith("session-sub"):
            header["origin"] = "subagent"
        return header

    def _text(self, path: Path) -> str:
        sid = Path(path).parent.name
        header = dict(HEADER, id=sid)
        if sid.startswith("session-sub"):
            header["origin"] = "subagent"
        lines = [header, user(f"来自 {sid} 的需求")]
        return "\n".join(json.dumps(item, ensure_ascii=False) for item in lines)

    def _patched(self):
        header = mock.patch.object(
            capture, "read_session_header", side_effect=lambda path: self._header(path)
        )
        text = mock.patch.object(
            capture, "read_session_text", side_effect=lambda path: self._text(path)
        )
        return header, text

    def test_latest_skips_a_newer_subagent(self) -> None:
        header, text = self._patched()
        with header, text:
            captured, source = capture.load_session(dsh_home=self.home, latest=True)
        self.assertEqual(captured.session_id, "session-main")
        self.assertFalse(captured.subagent)
        self.assertEqual(Path(source), self.main)

    def test_include_subagents_accepts_the_newest(self) -> None:
        header, text = self._patched()
        with header, text:
            captured, source = capture.load_session(
                dsh_home=self.home, latest=True, include_subagents=True
            )
        self.assertEqual(captured.session_id, "session-sub")
        self.assertTrue(captured.subagent)
        self.assertEqual(Path(source), self.sub)

    def test_only_subagents_asks_for_the_flag(self) -> None:
        self.main.unlink()  # leave only subagent sessions in this DSH home
        self._session("session-sub2", origin="subagent", mtime=400)
        header, text = self._patched()
        with header, text:
            with self.assertRaises(model.EngramError) as caught:
                capture.load_session(dsh_home=self.home, latest=True)
            self.assertIn("--include-subagents", str(caught.exception))
            captured, _ = capture.load_session(
                dsh_home=self.home, latest=True, include_subagents=True
            )
        self.assertEqual(captured.session_id, "session-sub2")
        self.assertTrue(captured.subagent)

    def test_explicit_session_still_loads_a_subagent(self) -> None:
        header, text = self._patched()
        with header, text:
            captured, source = capture.load_session(
                dsh_home=self.home, session="session-sub"
            )
        self.assertTrue(captured.subagent)
        self.assertEqual(Path(source), self.sub)


class HeaderVersionTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = Store(resolve_paths(self._tmp.name))
        self.addCleanup(self.store.close)

    def test_version_reaches_the_card_body(self) -> None:
        captured = capture.parse_events([HEADER, user("把插件配置改成新的")])
        self.assertEqual(captured.header_version, 4)
        result = capture.capture_session(self.store, captured)
        self.assertEqual(result["header_version"], 4)
        self.assertFalse(result["subagent"])
        body = self.store.get_node(result["experience"])["body"]
        self.assertEqual(body["header_version"], 4)
        self.assertFalse(body["subagent"])

    def test_subagent_flag_survives_capture(self) -> None:
        header = {**HEADER, "origin": "subagent"}
        captured = capture.parse_events([header, user("被派来的任务")])
        self.assertTrue(captured.subagent)
        result = capture.capture_session(self.store, captured)
        self.assertTrue(result["subagent"])
        self.assertTrue(self.store.get_node(result["experience"])["body"]["subagent"])


class CorrectionsSignalTest(unittest.TestCase):
    """`corrections` is a conservative hint; real turn counts stay visible."""

    def _session(self, correction_at: int | None = None):
        events = [HEADER]
        for turn in range(14):
            text = "不对，应该先改 cordis.yml" if turn == correction_at else f"第 {turn + 1} 轮需求"
            events.append(user(text, turn=turn + 1))
        return capture.parse_events(events)

    def test_normal_fourteen_turns_have_no_corrections(self) -> None:
        signals = self._session().signals
        self.assertEqual(signals["corrections"], 0)
        self.assertEqual(signals["user_turns_after_first"], 13)

    def test_a_conservative_phrase_in_a_later_turn_is_one_correction(self) -> None:
        signals = self._session(correction_at=5).signals
        self.assertEqual(signals["corrections"], 1)
        self.assertEqual(signals["user_turns_after_first"], 13)

    def test_first_turn_never_counts_as_a_correction(self) -> None:
        captured = capture.parse_events(
            [HEADER, user("不对，重来"), user("其实是另一件事", turn=2)]
        )
        self.assertEqual(captured.signals["corrections"], 0)
        self.assertEqual(captured.signals["user_turns_after_first"], 1)

    def test_english_phrases_are_case_insensitive(self) -> None:
        captured = capture.parse_events(
            [HEADER, user("do the thing"), user("Actually, use X instead", turn=2)]
        )
        self.assertEqual(captured.signals["corrections"], 1)


class SlashCommandTitleTest(unittest.TestCase):
    def test_slash_command_is_stripped_from_the_intent(self) -> None:
        captured = capture.parse_events(
            [HEADER, user("/writing-plans 把插件配置改成新的"), assistant("好")]
        )
        self.assertEqual(captured.first_user_text, "把插件配置改成新的")
        # The stored transcript keeps the raw text; only derived text is cleaned.
        self.assertEqual(captured.records[0]["text"], "/writing-plans 把插件配置改成新的")

    def test_command_only_first_turn_falls_through_to_the_next(self) -> None:
        captured = capture.parse_events(
            [HEADER, user("/writing-plans"), user("真的需求", turn=2)]
        )
        self.assertEqual(captured.first_user_text, "真的需求")

    def test_leading_path_is_not_a_command(self) -> None:
        captured = capture.parse_events([HEADER, user("/etc/hosts 改一下")])
        self.assertEqual(captured.first_user_text, "/etc/hosts 改一下")

    def test_intent_uses_the_cleaned_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with Store(resolve_paths(tmp)) as store:
                captured = capture.parse_events(
                    [HEADER, user("/writing-plans 把插件配置改成新的")]
                )
                result = capture.capture_session(store, captured)
                body = store.get_node(result["experience"])["body"]
                self.assertEqual(body["intent"], "把插件配置改成新的")


class RealSessionTest(unittest.TestCase):
    """Capture one real DSH session when this machine has one."""

    def _candidate(self):
        if shutil.which("node") is None:
            return None
        home = capture.dsh_home_path()
        for item in capture.list_dsh_sessions(home):
            if 50_000 <= item["bytes"] <= 800_000:
                return Path(item["path"])
        return None

    def test_real_session_captures(self) -> None:
        path = self._candidate()
        if path is None:
            self.skipTest("no suitable DSH session log / node")
        captured, source = capture.load_session(file=path)
        self.assertGreater(len(captured.records), 0)
        with tempfile.TemporaryDirectory() as tmp:
            with Store(resolve_paths(tmp)) as store:
                result = capture.capture_session(store, captured)
                self.assertIn(result["status"], ("created", "updated"))
                self.assertTrue(store.episodes.exists(result["episode"]))


if __name__ == "__main__":
    unittest.main()
