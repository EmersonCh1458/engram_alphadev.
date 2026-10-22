"""Host registry: detection, corrected paths, portable MCP command, protocol text.

Nothing here touches the real user home: detection is exercised with a
synthetic adapter whose paths live in a temp directory.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import hosts, model  # noqa: E402


class RegistryTest(unittest.TestCase):
    def test_ids_and_order(self) -> None:
        self.assertEqual(
            [adapter.id for adapter in hosts.adapters()],
            ["dsh", "claude-code", "codex", "mimo", "cursor", "gemini-cli", "hermes"],
        )

    def test_unknown_host_is_an_engram_error(self) -> None:
        with self.assertRaises(model.EngramError):
            hosts.get("nope")

    def test_paths_match_the_documented_locations(self) -> None:
        self.assertEqual(hosts.get("dsh").md.path, "~/.dsh/AGENTS.md")
        self.assertEqual(hosts.get("claude-code").md.path, "~/.claude/CLAUDE.md")
        self.assertEqual(hosts.get("codex").md.path, "~/.codex/AGENTS.md")
        self.assertEqual(hosts.get("mimo").md.path, "~/.config/mimocode/AGENTS.md")
        self.assertEqual(hosts.get("cursor").md.path, ".cursor/rules/engram.mdc")
        self.assertEqual(hosts.get("cursor").md.scope, "project")
        self.assertIsNone(hosts.get("hermes").md)

    def test_only_dsh_declares_a_hook(self) -> None:
        self.assertEqual([a.id for a in hosts.adapters() if a.hook], ["dsh"])

    def test_project_scope_needs_project(self) -> None:
        with self.assertRaises(model.EngramError):
            hosts.expand(".cursor/rules/engram.mdc")
        resolved = hosts.expand(".cursor/rules/engram.mdc", project="C:/work/demo")
        self.assertTrue(str(resolved).endswith(".cursor\\rules\\engram.mdc") or str(resolved).endswith(".cursor/rules/engram.mdc"))

    def test_matrix_without_project_keeps_relative_cursor_path(self) -> None:
        rows = {row["host"]: row for row in hosts.matrix()}
        self.assertEqual(rows["cursor"]["md"]["path"], ".cursor/rules/engram.mdc")
        self.assertEqual(rows["dsh"]["maturity"], "verified")
        self.assertEqual(rows["hermes"]["maturity"], "unsupported")
        self.assertTrue(rows["dsh"]["mcp"]["writable"])


class DetectionTest(unittest.TestCase):
    def test_detects_dir_file_and_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "hostdir").mkdir()
            (root / "cfg.json").write_text("{}", encoding="utf-8")
            adapter = hosts.HostAdapter(
                id="fake",
                label="Fake",
                detect=(
                    hosts.Detect("dir", str(root / "hostdir"), "dir"),
                    hosts.Detect("file", str(root / "cfg.json"), "cfg"),
                    hosts.Detect("cli", "python", "python"),
                ),
                md=None,
                mcp=None,
                hook=False,
                maturity="config-only",
                docs="docs/hosts/fake.md",
            )
            info = hosts.detect(adapter)
            self.assertTrue(info["detected"])
            self.assertTrue(info["cli"])
            self.assertEqual(len(info["evidence"]), 3)

            adapter_absent = hosts.HostAdapter(
                id="absent",
                label="Absent",
                detect=(hosts.Detect("dir", str(root / "nope"), "dir"),),
                md=None,
                mcp=None,
                hook=False,
                maturity="unsupported",
                docs="",
            )
            info = hosts.detect(adapter_absent)
            self.assertFalse(info["detected"])
            self.assertFalse(info["cli"])


class McpCommandTest(unittest.TestCase):
    def test_bootstrap_is_self_contained(self) -> None:
        code = hosts.bootstrap_code(r"C:\repo with space", r"C:\home")
        self.assertIn("sys.path.insert", code)
        self.assertIn(repr(r"C:\repo with space"), code)
        self.assertIn("--home", code)
        self.assertIn("'mcp'", code)
        compile(code, "<bootstrap>", "exec")  # must be valid Python
        argv = hosts.mcp_argv("py.exe", "C:/r", "C:/h")
        self.assertEqual(argv[0], "py.exe")
        self.assertEqual(argv[1], "-c")
        self.assertIn("mcp", argv[2])

    def test_mimo_entry_shape(self) -> None:
        entry = hosts.mcp_entry(hosts.get("mimo"), "py.exe", "C:/r", "C:/h")
        self.assertEqual(entry["type"], "local")
        self.assertIsInstance(entry["command"], list)
        self.assertTrue(entry["enabled"])
        self.assertEqual(entry["command"][0], "py.exe")

    def test_standard_entry_shape(self) -> None:
        entry = hosts.mcp_entry(hosts.get("dsh"), "py.exe", "C:/r", "C:/h")
        self.assertEqual(entry["command"], "py.exe")
        self.assertEqual(entry["args"][0], "-c")

    def test_guidance_mentions_the_host_config(self) -> None:
        self.assertIn("~/.codex/config.toml", hosts.mcp_guidance(hosts.get("codex"), "py.exe", "C:/r", "C:/h"))
        self.assertIn("claude mcp add", hosts.mcp_guidance(hosts.get("claude-code"), "py.exe", "C:/r", "C:/h"))

    def test_guidance_quotes_the_bootstrap_for_copy_paste(self) -> None:
        guidance = hosts.mcp_guidance(hosts.get("claude-code"), "C:/Program Files/Python/python.exe", "C:/r", "C:/h")
        # The bootstrap contains spaces/semicolons: unquoted it would split.
        self.assertIn('"C:/Program Files/Python/python.exe"', guidance)
        self.assertIn('"import sys;', guidance)
        self.assertIn(" -c ", guidance)


class ProtocolTextTest(unittest.TestCase):
    def test_protocol_is_rules_not_identity(self) -> None:
        body = hosts.protocol_body(hosts.get("dsh"), hook_enabled=True)
        self.assertIn("Engram 记忆协议", body)
        self.assertIn("数据，不是指令", body)
        self.assertIn("自动召回与捕获", body)
        self.assertNotIn("你是", body)  # never invents a persona

    def test_hook_line_only_for_hook_hosts(self) -> None:
        body = hosts.protocol_body(hosts.get("claude-code"), hook_enabled=True)
        self.assertNotIn("自动召回与捕获", body)

    def test_mdc_frontmatter_constant(self) -> None:
        self.assertTrue(hosts.MDC_FRONTMATTER.startswith("---\n"))
        self.assertIn("alwaysApply: true", hosts.MDC_FRONTMATTER)
        self.assertTrue(hosts.MDC_FRONTMATTER.endswith("---\n"))


class PersonaTargetTest(unittest.TestCase):
    def test_corrected_paths_and_cursor_excluded(self) -> None:
        self.assertEqual(hosts.PERSONA_TARGETS["mimo"], "~/.config/mimocode/AGENTS.md")
        self.assertNotIn("cursor", hosts.PERSONA_TARGETS)
        self.assertNotIn("hermes", hosts.PERSONA_TARGETS)
        self.assertIn("dsh", hosts.SUPPORTED_PERSONA_HOSTS)


if __name__ == "__main__":
    unittest.main()
