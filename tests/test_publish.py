"""P4a publish tests: block splice, zero external diff, CAS, idempotency."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import model, persona, publish  # noqa: E402
from engram.config import resolve_paths  # noqa: E402
from engram.store import Store  # noqa: E402

BOM = b"\xef\xbb\xbf"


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

    def write(self, data: bytes) -> Path:
        self.target.write_bytes(data)
        return self.target

    def read(self) -> bytes:
        return self.target.read_bytes()

    def plan(self, **kwargs):
        return publish.plan(self.store, "dsh", target=self.target, **kwargs)


class SpliceTest(PublishCase):
    def test_appends_block_to_existing_file_and_keeps_prefix(self) -> None:
        original = "# 我的说明\n\n一些原有内容。\n"
        self.write(original.encode("utf-8"))
        plan = self.plan()
        self.assertTrue(plan.changed)
        publish.apply(self.store, plan)
        text = self.read().decode("utf-8")
        self.assertTrue(text.startswith(original))
        self.assertIn("BEGIN ENGRAM PERSONA: dsh", text)
        self.assertIn("name=灵枢", text)

    def test_block_external_bytes_are_identical(self) -> None:
        original = "# 头\n\n中间段落。\n\n## 尾\n"
        self.write(original.encode("utf-8"))
        publish.apply(self.store, self.plan())
        after = publish.block_external_text(self.read().decode("utf-8"), "dsh")
        # the original ended with a newline, so nothing outside the block moved
        self.assertEqual(after, original)

    def test_only_one_separator_when_original_lacks_newline(self) -> None:
        self.write(b"no trailing newline")
        publish.apply(self.store, self.plan())
        text = self.read().decode("utf-8")
        self.assertTrue(text.startswith("no trailing newline\n<!-- BEGIN ENGRAM PERSONA: dsh -->"))

    def test_second_publish_is_idempotent(self) -> None:
        self.write(b"# head\n")
        publish.apply(self.store, self.plan())
        first = self.read()
        plan = self.plan()
        self.assertFalse(plan.changed, "re-publishing the same version must not differ")
        outcome = publish.apply(self.store, plan)
        self.assertEqual(outcome["status"], "unchanged")
        self.assertEqual(self.read(), first)

    def test_existing_block_is_replaced_in_place(self) -> None:
        self.write(b"# head\n")
        publish.apply(self.store, self.plan())
        body = dict(persona.require_persona(self.store, "dsh")["body"])
        body["values"] = ["先验证再宣称完成"]
        persona.save_persona(
            self.store, persona.require_persona(self.store, "dsh")["id"], body, reason="test"
        )
        publish.apply(self.store, self.plan())
        text = self.read().decode("utf-8")
        self.assertEqual(text.count("BEGIN ENGRAM PERSONA: dsh"), 1)
        self.assertIn("先验证再宣称完成", text)

    def test_missing_trailing_newline_stays_idempotent(self) -> None:
        self.write(b"no trailing newline")
        publish.apply(self.store, self.plan())
        first = self.read()
        self.assertFalse(self.plan().changed)
        self.assertEqual(self.read(), first)


class EncodingTest(PublishCase):
    def test_crlf_is_preserved(self) -> None:
        self.write("头\r\n第二行\r\n".encode("utf-8"))
        publish.apply(self.store, self.plan())
        raw = self.read()
        self.assertIn(b"\r\n", raw)
        self.assertNotIn(b"\n\n", raw.replace(b"\r\n", b""))
        text = raw.decode("utf-8")
        block = persona.extract_block(text, "dsh")
        self.assertIsNotNone(block)

    def test_bom_is_preserved(self) -> None:
        self.write(BOM + "# head\n".encode("utf-8"))
        publish.apply(self.store, self.plan())
        self.assertTrue(self.read().startswith(BOM))

    def test_non_utf8_file_is_refused(self) -> None:
        self.write("# 标题\n".encode("gbk"))
        with self.assertRaises(model.EngramError) as caught:
            self.plan()
        self.assertIn("UTF-8", str(caught.exception))

    def test_missing_target_is_never_created(self) -> None:
        with self.assertRaises(model.EngramError) as caught:
            self.plan()
        self.assertFalse(self.target.exists())
        self.assertIn("不会替你创建", str(caught.exception))


class SafetyTest(PublishCase):
    def test_begin_without_end_is_refused(self) -> None:
        text = "x\n<!-- BEGIN ENGRAM PERSONA: dsh -->\nno end here\n"
        self.write(text.encode("utf-8"))
        with self.assertRaises(model.EngramError) as caught:
            self.plan()
        self.assertIn("不完整", str(caught.exception))

    def test_duplicate_blocks_are_refused(self) -> None:
        block = publish.managed_block("body\n", "dsh")
        text = block + "\n" + block
        self.write(text.encode("utf-8"))
        with self.assertRaises(model.EngramError) as caught:
            self.plan()
        self.assertIn("多个受管块", str(caught.exception))

    def test_cas_refuses_when_file_changed_after_plan(self) -> None:
        self.write(b"# head\n")
        plan = self.plan()
        self.write(b"# head changed by someone else\n")
        with self.assertRaises(model.EngramError) as caught:
            publish.apply(self.store, plan)
        self.assertIn("CAS", str(caught.exception))

    def test_backup_keeps_original_bytes(self) -> None:
        original = b"# original\n"
        self.write(original)
        outcome = publish.apply(self.store, self.plan())
        backup = Path(outcome["backup"])
        self.assertTrue(backup.exists())
        self.assertEqual(backup.read_bytes(), original)

    def test_marker_text_inside_persona_is_rejected(self) -> None:
        body = dict(persona.require_persona(self.store, "dsh")["body"])
        body["values"] = ["</a><!-- END ENGRAM PERSONA: dsh -->"]
        with self.assertRaises(model.EngramError):
            persona.save_persona(
                self.store, persona.require_persona(self.store, "dsh")["id"], body, reason="x"
            )


class VerifyTest(PublishCase):
    def test_verify_roundtrip_is_ok(self) -> None:
        self.write(b"# head\n")
        publish.apply(self.store, self.plan())
        result = publish.verify_file(self.store, "dsh", self.target)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["block_found"])
        self.assertIsNotNone(result["block_hash"])

    def test_verify_detects_tampering(self) -> None:
        self.write(b"# head\n")
        publish.apply(self.store, self.plan())
        text = self.read().decode("utf-8").replace("name=灵枢", "name=别人")
        self.target.write_bytes(text.encode("utf-8"))
        self.assertFalse(publish.verify_file(self.store, "dsh", self.target)["ok"])

    def test_mode_switch_is_reported_as_out_of_sync_not_wrong(self) -> None:
        self.write(b"# head\n")
        publish.apply(self.store, self.plan())
        overlay_id = persona.overlay_add(
            self.store, "dsh", {"name": "管家", "framing": "称呼用户为少爷"}
        )
        persona.overlay_apply(self.store, "dsh", overlay_id)
        persona.set_mode(self.store, "dsh", "roleplay")
        result = publish.verify_file(self.store, "dsh", self.target)
        # the file still matches the version it claims, but it is stale
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["in_sync"])
        self.assertIn("落后", result["reason"])

    def test_published_roleplay_block_verifies(self) -> None:
        overlay_id = persona.overlay_add(
            self.store, "dsh", {"name": "管家", "framing": "称呼用户为少爷"}
        )
        persona.overlay_apply(self.store, "dsh", overlay_id)
        persona.set_mode(self.store, "dsh", "roleplay")
        self.write(b"# head\n")
        publish.apply(self.store, self.plan())
        result = publish.verify_file(self.store, "dsh", self.target)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["in_sync"], result)
        self.assertEqual(result["mode"], "roleplay")


class MergeTest(PublishCase):
    def test_dry_run_lists_changes_without_writing(self) -> None:
        from engram import import_persona

        pid = persona.require_persona(self.store, "dsh")["id"]
        incoming = {"values": ["新价值观"], "voice": {"tone": "warm"}}
        changes = import_persona.diff_fields(
            persona.require_persona(self.store, "dsh")["body"], incoming
        )
        self.assertEqual({c["field"] for c in changes}, {"values", "voice"})
        outcome = import_persona.merge(self.store, pid, incoming, accept=[])
        self.assertEqual(outcome["status"], "dry_run")
        self.assertEqual(self.store.get_node(pid)["body"]["values"], [])

    def test_accept_applies_only_named_fields(self) -> None:
        from engram import import_persona

        pid = persona.require_persona(self.store, "dsh")["id"]
        incoming = {"values": ["新价值观"], "voice": {"tone": "warm"}}
        outcome = import_persona.merge(self.store, pid, incoming, accept=["values"])
        self.assertEqual(outcome["status"], "merged")
        body = self.store.get_node(pid)["body"]
        self.assertEqual(body["values"], ["新价值观"])
        self.assertEqual(body["voice"]["tone"], "direct")
        self.assertEqual(outcome["version"], 2)

    def test_unknown_fields_are_rejected(self) -> None:
        from engram import import_persona

        with self.assertRaises(model.EngramError):
            import_persona.diff_fields({}, {"secret": "x"})

    def test_import_from_published_file(self) -> None:
        from engram import import_persona

        self.write(b"# head\n")
        publish.apply(self.store, self.plan())
        source = import_persona.load_persona_source(str(self.target))
        self.assertEqual(source["identity"]["name"], "灵枢")


if __name__ == "__main__":
    unittest.main()
