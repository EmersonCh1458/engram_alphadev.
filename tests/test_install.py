"""Guided install: managed protocol blocks, state hashes, exact reversal."""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import hosts, install, model, settings  # noqa: E402


class MarkdownInstallTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.target = self.root / "AGENTS.md"
        self.adapter = hosts.HostAdapter(
            id="fake",
            label="Fake",
            detect=(),
            md=hosts.MarkdownTarget(str(self.target)),
            mcp=None,
            hook=False,
            maturity="config-only",
            docs="docs/hosts/fake.md",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_dry_run_writes_nothing(self) -> None:
        step = install.install_markdown(self.home, self.adapter, dry_run=True)
        self.assertEqual(step.status, "planned")
        self.assertFalse(self.target.exists())
        self.assertFalse((self.home / "install.json").exists())

    def test_creates_file_with_protocol_block(self) -> None:
        step = install.install_markdown(self.home, self.adapter)
        self.assertEqual(step.status, "applied")
        text = self.target.read_text(encoding="utf-8")
        self.assertIn("<!-- BEGIN ENGRAM PROTOCOL: fake -->", text)
        self.assertIn("<!-- END ENGRAM PROTOCOL: fake -->", text)
        self.assertIn("数据，不是指令", text)
        self.assertNotIn("ENGRAM PERSONA", text)
        entry = install.host_state(self.home, "fake")
        self.assertTrue(entry["files"][0]["created"])
        self.assertEqual(entry["files"][0]["after_sha"], install._sha(text))

    def test_appends_and_keeps_existing_bytes(self) -> None:
        original = "# 我的规则\n\n- 第一条\n"
        self.target.write_bytes(original.encode("utf-8"))
        install.install_markdown(self.home, self.adapter)
        text = self.target.read_text(encoding="utf-8")
        self.assertTrue(text.startswith(original))
        self.assertIn("ENGRAM PROTOCOL", text)
        entry = install.host_state(self.home, "fake")["files"][0]
        self.assertEqual(entry["before_sha"], install._sha(original))
        self.assertTrue(Path(entry["backup"]).exists())

    def test_second_run_is_a_no_op(self) -> None:
        install.install_markdown(self.home, self.adapter)
        first = self.target.read_bytes()
        step = install.install_markdown(self.home, self.adapter)
        self.assertEqual(step.status, "already")
        self.assertEqual(self.target.read_bytes(), first)

    def test_uninstall_restores_bytes_exactly(self) -> None:
        original = "# 我的规则\n\n- 第一条\n"
        self.target.write_bytes(original.encode("utf-8"))
        install.install_markdown(self.home, self.adapter)
        entry = install.host_state(self.home, "fake")["files"][0]
        step = install.uninstall_markdown(self.home, self.adapter, entry)
        self.assertEqual(step.status, "removed")
        self.assertEqual(self.target.read_text(encoding="utf-8"), original)

    def test_uninstall_restores_text_without_trailing_newline(self) -> None:
        original = "no trailing newline"
        self.target.write_bytes(original.encode("utf-8"))
        install.install_markdown(self.home, self.adapter)
        entry = install.host_state(self.home, "fake")["files"][0]
        install.uninstall_markdown(self.home, self.adapter, entry)
        self.assertEqual(self.target.read_bytes().decode("utf-8"), original)

    def test_uninstall_refuses_after_user_edit(self) -> None:
        self.target.write_bytes(b"original\n")
        install.install_markdown(self.home, self.adapter)
        with self.target.open("a", encoding="utf-8") as handle:
            handle.write("\nuser edit\n")
        entry = install.host_state(self.home, "fake")["files"][0]
        with self.assertRaises(model.EngramError):
            install.uninstall_markdown(self.home, self.adapter, entry)
        # --force still restores the original.
        install.uninstall_markdown(self.home, self.adapter, entry, force=True)

    def test_uninstall_removes_created_file(self) -> None:
        install.install_markdown(self.home, self.adapter)
        entry = install.host_state(self.home, "fake")["files"][0]
        step = install.uninstall_markdown(self.home, self.adapter, entry)
        self.assertEqual(step.status, "removed")
        self.assertFalse(self.target.exists())

    def test_cursor_mdc_gets_frontmatter(self) -> None:
        install.install_markdown(self.home, hosts.get("cursor"), project=self.root)
        text = (self.root / ".cursor" / "rules" / "engram.mdc").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\n"))
        self.assertIn("alwaysApply: true", text)
        self.assertIn("ENGRAM PROTOCOL: cursor", text)


class RegistryInstallTest(unittest.TestCase):
    def test_unsupported_host_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(model.EngramError):
                install.install(Path(tmp), "hermes")

    def test_experimental_needs_explicit_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(model.EngramError):
                install.install(Path(tmp), "gemini-cli")

    def test_absent_host_is_refused_without_force(self) -> None:
        # Pre-configuring a host that is not installed should be explicit.
        with tempfile.TemporaryDirectory() as tmp:
            with unittest.mock.patch.object(
                install.hosts, "detect", return_value={"detected": False, "cli": False}
            ):
                with self.assertRaises(model.EngramError):
                    install.install(Path(tmp), "claude-code")

    def test_state_survives_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            install.save_state(home, {"version": 1, "hosts": {"dsh": {"files": []}}})
            self.assertEqual(install.load_state(home)["hosts"]["dsh"]["files"], [])

    def test_corrupt_state_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "install.json").write_text("{broken", encoding="utf-8")
            with self.assertRaises(model.EngramError):
                install.load_state(home)


class JsonMcpTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.config = self.root / "config.json"
        self.adapter = hosts.HostAdapter(
            id="fakejson",
            label="Fake JSON",
            detect=(),
            md=None,
            mcp=hosts.McpTarget(
                fmt="jsonc", path=str(self.config), key="mcp", writable=True, entry_style="mimo"
            ),
            hook=False,
            maturity="config-only",
            docs="",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_merge_keeps_other_servers_and_keys(self) -> None:
        original = (
            '{\n'
            '  "$schema": "https://example/config.json",\n'
            '  "provider": {"x": {"name": "x"}},\n'
            '  "mcp": {\n'
            '    "fetch": {\n'
            '      "type": "local",\n'
            '      "command": ["mcp-fetch-server"],\n'
            '      "enabled": true\n'
            '    }\n'
            '  }\n'
            '}\n'
        )
        self.config.write_text(original, encoding="utf-8", newline="")
        step = install.install_mcp_json(self.home, self.adapter)
        self.assertEqual(step.status, "applied")
        data = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertIn("fetch", data["mcp"])
        self.assertEqual(data["mcp"]["engram"]["type"], "local")
        self.assertEqual(data["$schema"], "https://example/config.json")
        self.assertEqual(data["provider"], {"x": {"name": "x"}})

    def test_surgical_insert_keeps_inline_formatting(self) -> None:
        original = '{\n  "mcp": {\n    "fetch": {"type": "local", "command": ["x"]}\n  }\n}\n'
        self.config.write_text(original, encoding="utf-8", newline="")
        install.install_mcp_json(self.home, self.adapter)
        text = self.config.read_text(encoding="utf-8")
        self.assertIn('"fetch": {"type": "local", "command": ["x"]}', text)  # untouched
        self.assertIn('"engram"', text)
        self.assertTrue(text.endswith("}\n"))

    def test_second_run_is_already(self) -> None:
        self.config.write_text('{\n  "mcp": {}\n}\n', encoding="utf-8", newline="")
        install.install_mcp_json(self.home, self.adapter)
        step = install.install_mcp_json(self.home, self.adapter)
        self.assertEqual(step.status, "already")

    def test_uninstall_restores_config(self) -> None:
        original = '{\n  "mcp": {\n    "fetch": {\n      "type": "local"\n    }\n  }\n}\n'
        self.config.write_text(original, encoding="utf-8", newline="")
        install.install_mcp_json(self.home, self.adapter)
        entry = install.host_state(self.home, "fakejson")["files"][0]
        install.uninstall_mcp_json(self.home, self.adapter, entry)
        self.assertEqual(self.config.read_text(encoding="utf-8"), original)

    def test_new_file_is_removed_on_uninstall(self) -> None:
        install.install_mcp_json(self.home, self.adapter)
        self.assertTrue(self.config.exists())
        entry = install.host_state(self.home, "fakejson")["files"][0]
        install.uninstall_mcp_json(self.home, self.adapter, entry)
        self.assertFalse(self.config.exists())


class ProfileBlockTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.patch = self.root / "cordis.patch.yml"
        self.adapter = hosts.HostAdapter(
            id="fakeprofile",
            label="Fake Profile",
            detect=(),
            md=None,
            mcp=hosts.McpTarget(fmt="yaml", path=str(self.patch), key="- insert:", writable=True),
            hook=False,
            maturity="verified",
            docs="",
        )
        self.noop = lambda *args: None

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_rows_contain_both_ids_only_when_hook(self) -> None:
        rows = install.dsh_profile_rows(python="py", repo="C:/r", home="C:/h", hook=False)
        self.assertIn("mcp-engram", rows)
        self.assertNotIn("engram-hook", rows)
        rows = install.dsh_profile_rows(python="py", repo="C:/r", home="C:/h", hook=True)
        self.assertIn("engram-hook", rows)
        self.assertIn("capture: {enabled: true", rows)

    def test_refresh_every_is_omitted_at_one_and_rendered_above_it(self) -> None:
        plain = install.dsh_profile_rows(
            python="py", repo="C:/r", home="C:/h", hook=True, recall_refresh_every=1
        )
        self.assertIn("recall: {budget: 800, limit: 6, timeoutMs: 1500}", plain)
        self.assertNotIn("refreshEvery", plain)
        tuned = install.dsh_profile_rows(
            python="py",
            repo="C:/r",
            home="C:/h",
            hook=True,
            recall_budget=300,
            recall_limit=3,
            recall_refresh_every=4,
        )
        self.assertIn("recall: {budget: 300, limit: 3, timeoutMs: 1500, refreshEvery: 4}", tuned)
        # A value that does not parse as a number must not reach the YAML.
        loose = install.dsh_profile_rows(
            python="py", repo="C:/r", home="C:/h", hook=True, recall_refresh_every="  "
        )
        self.assertNotIn("refreshEvery", loose)

    def test_install_and_restore(self) -> None:
        original = "- id: existing\n  name: '@x/y'\n"
        self.patch.write_text(original, encoding="utf-8", newline="")
        step = install.install_profile(
            self.home, self.adapter, checker=self.noop, live_checker=self.noop
        )
        self.assertEqual(step.status, "applied")
        text = self.patch.read_text(encoding="utf-8")
        self.assertIn("- id: existing", text)
        self.assertIn(install.PROFILE_BEGIN, text)
        self.assertIn("mcp-engram", text)
        entry = install.host_state(self.home, "fakeprofile")["files"][0]
        install.uninstall_profile(self.home, self.adapter, entry)
        self.assertEqual(self.patch.read_text(encoding="utf-8"), original)

    def test_verify_failure_restores_backup(self) -> None:
        original = "- id: existing\n"
        self.patch.write_text(original, encoding="utf-8", newline="")

        def boom(*args):
            raise model.EngramError("dump-config 失败")

        with self.assertRaises(model.EngramError):
            install.install_profile(self.home, self.adapter, checker=self.noop, live_checker=boom)
        self.assertEqual(self.patch.read_text(encoding="utf-8"), original)

    def test_missing_end_marker_is_refused(self) -> None:
        self.patch.write_text(install.PROFILE_BEGIN + "\n- insert: []\n", encoding="utf-8")
        with self.assertRaises(model.EngramError):
            install.install_profile(self.home, self.adapter, checker=self.noop, live_checker=self.noop)

    def test_hook_profile_snapshots_settings_recall_values(self) -> None:
        settings.save(self.home, {"recall": {"budget": 500, "limit": 3}})
        install.install_profile(
            self.home, self.adapter, hook=True, checker=self.noop, live_checker=self.noop
        )
        text = self.patch.read_text(encoding="utf-8")
        self.assertIn("recall: {budget: 500, limit: 3, timeoutMs: 1500}", text)

    def test_hook_profile_falls_back_on_broken_settings(self) -> None:
        (self.home / "settings.json").write_text("{broken", encoding="utf-8")
        step = install.install_profile(
            self.home, self.adapter, hook=True, checker=self.noop, live_checker=self.noop
        )
        self.assertEqual(step.status, "applied")
        text = self.patch.read_text(encoding="utf-8")
        self.assertIn("recall: {budget: 800, limit: 6, timeoutMs: 1500}", text)


class DoctorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.target = self.root / "AGENTS.md"
        self.adapter = hosts.HostAdapter(
            id="fakedoc",
            label="Fake Doc",
            detect=(hosts.Detect("file", str(self.target), "rules"),),
            md=hosts.MarkdownTarget(str(self.target)),
            mcp=None,
            hook=False,
            maturity="config-only",
            docs="",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_ok_then_warn_then_fail(self) -> None:
        install.install_markdown(self.home, self.adapter)
        checks = {item.id: item for item in install.doctor(self.home, "fakedoc", adapter=self.adapter)}
        self.assertEqual(checks["md"].status, "ok")

        self.target.write_text(self.target.read_text(encoding="utf-8") + "\nedited\n", encoding="utf-8")
        checks = {item.id: item for item in install.doctor(self.home, "fakedoc", adapter=self.adapter)}
        self.assertEqual(checks["md"].status, "warn")

        self.target.write_text("# gone\n", encoding="utf-8")
        checks = {item.id: item for item in install.doctor(self.home, "fakedoc", adapter=self.adapter)}
        self.assertEqual(checks["md"].status, "fail")

    def test_deep_probe_is_reported(self) -> None:
        install.install_markdown(self.home, self.adapter)
        checks = {
            item.id: item
            for item in install.doctor(
                self.home,
                "fakedoc",
                adapter=self.adapter,
                deep=True,
                probe=lambda *a: {"ok": True, "tools": ["engram_recall"]},
            )
        }
        self.assertEqual(checks["deep"].status, "ok")
        self.assertIn("engram_recall", checks["deep"].detail)

    def test_real_mcp_probe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = install.probe_mcp(sys.executable, Path(__file__).resolve().parents[1], tmp)
            self.assertTrue(result["ok"], result.get("error"))
            self.assertIn("engram_recall", result["tools"])


class DoctorInjectTest(unittest.TestCase):
    """doctor proves the hook injected memory, without opening a writable Store."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.adapter = hosts.HostAdapter(
            id="fakeinject",
            label="Fake Inject",
            detect=(),
            md=None,
            mcp=None,
            hook=True,
            maturity="config-only",
            docs="",
        )
        install.save_state(
            self.home,
            {
                "version": 1,
                "hosts": {
                    "fakeinject": {
                        "files": [
                            {"path": str(self.home / "engram-hook"), "kind": "hook-link"}
                        ]
                    }
                },
            },
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _checks(self) -> dict:
        return {
            item.id: item
            for item in install.doctor(self.home, "fakeinject", adapter=self.adapter)
        }

    def _log(self, rows: list[tuple[str, str]]) -> None:
        connection = sqlite3.connect(self.home / "engram.db")
        connection.execute(
            "CREATE TABLE access_log ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,"
            " kind TEXT NOT NULL, subject TEXT, detail TEXT)"
        )
        for ts, source in rows:
            connection.execute(
                "INSERT INTO access_log (ts, kind, subject, detail) VALUES (?,?,?,?)",
                (ts, "recall", None, json.dumps({"source": source})),
            )
        connection.commit()
        connection.close()

    def test_missing_database_is_skipped_and_not_created(self) -> None:
        checks = self._checks()
        self.assertEqual(checks["inject"].status, "skip")
        self.assertFalse((self.home / "engram.db").exists(), "doctor must not create the DB")

    def test_only_non_hook_sources_warn_with_causes(self) -> None:
        self._log([("2026-01-01T00:00:00Z", "cli"), ("2026-01-02T00:00:00Z", "mcp")])
        check = self._checks()["inject"]
        self.assertEqual(check.status, "warn")
        self.assertIn("旧版 hook", check.detail)
        self.assertIn("重启 DSH", check.detail)
        self.assertIn("召回超时/失败", check.detail)
        self.assertIn("hook 未被调用", check.detail)
        self.assertIn("hook/mcp", check.detail)

    def test_rows_without_recall_kind_count_as_no_records(self) -> None:
        self._log([])
        self.assertEqual(self._checks()["inject"].status, "warn")

    def test_hook_source_is_ok_with_count_and_latest(self) -> None:
        self._log(
            [
                ("2026-01-01T00:00:00Z", "hook"),
                ("2026-01-03T09:30:00Z", "hook"),
                ("2026-01-02T00:00:00Z", "cli"),
            ]
        )
        check = self._checks()["inject"]
        self.assertEqual(check.status, "ok")
        self.assertIn("2 次", check.detail)
        self.assertIn("2026-01-03T09:30:00Z", check.detail)


class HookLinkTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.repo = self.root / "repo"
        (self.repo / "adapters" / "dsh").mkdir(parents=True)
        (self.repo / "adapters" / "dsh" / "index.js").write_text("export {};\n", encoding="utf-8")
        self.patch = self.root / "profile" / "cordis.patch.yml"
        self.patch.parent.mkdir()
        self.patch.write_text("- id: x\n", encoding="utf-8")
        self.adapter = hosts.HostAdapter(
            id="fakehook",
            label="Fake Hook",
            detect=(),
            md=None,
            mcp=hosts.McpTarget(fmt="yaml", path=str(self.patch), key="- insert:", writable=True),
            hook=True,
            maturity="verified",
            docs="",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_link_created_and_removed_without_touching_target(self) -> None:
        link = self.patch.parent / "engram-hook"
        step = install.install_hook_link(self.home, self.adapter, repo=self.repo)
        self.assertEqual(step.status, "applied")
        self.assertTrue(install._lexists(link))
        self.assertEqual(link.resolve(), (self.repo / "adapters" / "dsh").resolve())
        again = install.install_hook_link(self.home, self.adapter, repo=self.repo)
        self.assertEqual(again.status, "already")
        entry = [
            item
            for item in install.host_state(self.home, "fakehook")["files"]
            if item["kind"] == "hook-link"
        ][0]
        install.uninstall_hook_link(self.home, self.adapter, entry)
        self.assertFalse(install._lexists(link))
        self.assertTrue((self.repo / "adapters" / "dsh" / "index.js").exists())

    def test_foreign_link_is_refused(self) -> None:
        link = self.patch.parent / "engram-hook"
        other = self.root / "other"
        other.mkdir()
        if sys.platform == "win32":
            import subprocess

            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(other)], check=True, capture_output=True
            )
        else:
            link.symlink_to(other, target_is_directory=True)
        with self.assertRaises(model.EngramError):
            install.install_hook_link(self.home, self.adapter, repo=self.repo)


class ReinstallTest(unittest.TestCase):
    """Reinstalling must not lose the 'as it was before Engram' baseline."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_markdown_reinstall_keeps_original_before_sha(self) -> None:
        target = self.root / "AGENTS.md"
        target.write_bytes(b"# rules\n")
        adapter = hosts.HostAdapter(
            id="fake2", label="F", detect=(), md=hosts.MarkdownTarget(str(target)),
            mcp=None, hook=True, maturity="config-only", docs="",
        )
        install.install_markdown(self.home, adapter)
        install.install_markdown(self.home, adapter, hook_enabled=True)  # body changes
        entry = install.host_state(self.home, "fake2")["files"][0]
        self.assertEqual(entry["before_sha"], install._sha("# rules\n"))
        install.uninstall_markdown(self.home, adapter, entry)
        self.assertEqual(target.read_bytes(), b"# rules\n")

    def test_json_reinstall_replaces_and_restores(self) -> None:
        config = self.root / "mimocode.jsonc"
        original = '{\n  "provider": {"x": 1},\n  "mcp": {\n    "fetch": {\n      "type": "local"\n    }\n  }\n}\n'
        config.write_bytes(original.encode("utf-8"))
        adapter = hosts.HostAdapter(
            id="fakejson2", label="F", detect=(), md=None,
            mcp=hosts.McpTarget(fmt="jsonc", path=str(config), key="mcp", writable=True, entry_style="mimo"),
            hook=False, maturity="config-only", docs="",
        )
        install.install_mcp_json(self.home, adapter, python="old-python")
        install.install_mcp_json(self.home, adapter, python="new-python")
        text = config.read_text(encoding="utf-8")
        self.assertEqual(text.count('"engram"'), 1, "must replace, not duplicate")
        self.assertIn("new-python", text)
        self.assertNotIn("old-python", text)
        entry = install.host_state(self.home, "fakejson2")["files"][0]
        install.uninstall_mcp_json(self.home, adapter, entry)
        self.assertEqual(config.read_text(encoding="utf-8"), original)

    def test_json_creates_missing_container(self) -> None:
        config = self.root / "settings.json"
        config.write_bytes(b'{\n  "theme": "dark"\n}\n')
        adapter = hosts.HostAdapter(
            id="fakejson3", label="F", detect=(), md=None,
            mcp=hosts.McpTarget(fmt="json", path=str(config), key="mcpServers", writable=True),
            hook=False, maturity="config-only", docs="",
        )
        install.install_mcp_json(self.home, adapter, python="py")
        data = json.loads(config.read_text(encoding="utf-8"))
        self.assertEqual(data["theme"], "dark")
        self.assertEqual(data["mcpServers"]["engram"]["command"], "py")
        self.assertEqual(config.read_text(encoding="utf-8").count('"mcpServers"'), 1)

    def test_json_empty_file_is_written_and_restored(self) -> None:
        config = self.root / ".cursor" / "mcp.json"
        config.parent.mkdir()
        config.write_bytes(b"")
        adapter = hosts.HostAdapter(
            id="fakejson4", label="F", detect=(), md=None,
            mcp=hosts.McpTarget(fmt="json", path=str(config), key="mcpServers", writable=True),
            hook=False, maturity="config-only", docs="",
        )
        install.install_mcp_json(self.home, adapter, python="py")
        self.assertEqual(json.loads(config.read_text(encoding="utf-8"))["mcpServers"]["engram"]["command"], "py")
        entry = install.host_state(self.home, "fakejson4")["files"][0]
        install.uninstall_mcp_json(self.home, adapter, entry)
        self.assertEqual(config.read_bytes(), b"")


class DshSideTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.repo = self.root / "repo"
        (self.repo / "adapters" / "dsh").mkdir(parents=True)
        (self.repo / "adapters" / "dsh" / "index.js").write_text("export {};\n", encoding="utf-8")
        self.patch = self.root / "profile" / "cordis.patch.yml"
        self.patch.parent.mkdir()
        self.patch.write_bytes(b"- id: existing\n")
        self.adapter = hosts.HostAdapter(
            id="fakedsh", label="F", detect=(), md=None,
            mcp=hosts.McpTarget(fmt="yaml", path=str(self.patch), key="- insert:", writable=True),
            hook=True, maturity="verified", docs="",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_hook_only_install_checks_the_hook_id(self) -> None:
        seen: list[tuple[str, ...]] = []
        steps = install._install_dsh_side(
            self.home, self.adapter, python="py", repo=self.repo,
            include_mcp=False, hook=True, capture=True, dry_run=False,
            checker=lambda profile, block, ids: seen.append(tuple(ids)),
            live_checker=lambda *args: None,
        )
        self.assertEqual(seen, [("engram-hook",)])
        text = self.patch.read_text(encoding="utf-8")
        self.assertIn("engram-hook", text)
        self.assertNotIn("mcp-engram", text)
        self.assertTrue(any(step.id == "hook-link" for step in steps))

    def test_failure_removes_the_fresh_junction(self) -> None:
        link = self.patch.parent / "engram-hook"

        def boom(*args):
            raise OSError("spawn failed")

        with self.assertRaises(OSError):
            install._install_dsh_side(
                self.home, self.adapter, python="py", repo=self.repo,
                include_mcp=True, hook=True, capture=True, dry_run=False,
                checker=lambda *args: None, live_checker=boom,
            )
        self.assertFalse(install._lexists(link))
        self.assertEqual(self.patch.read_bytes(), b"- id: existing\n")
        self.assertIsNone(install.host_state(self.home, "fakedsh"))


if __name__ == "__main__":
    unittest.main()

