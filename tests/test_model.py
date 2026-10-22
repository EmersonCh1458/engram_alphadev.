"""S0 contract tests: model vocabulary, config resolution, schema bootstrap."""

from __future__ import annotations

import ast
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import config, db, model  # noqa: E402

PACKAGE_DIR = Path(__file__).resolve().parents[1] / "engram"


class ModelVocabularyTest(unittest.TestCase):
    def test_every_type_has_a_status_subset(self) -> None:
        self.assertEqual(set(model.STATUS_BY_TYPE), set(model.NODE_TYPES))
        for node_type, statuses in model.STATUS_BY_TYPE.items():
            for status in statuses:
                self.assertIn(status, model.STATUSES, node_type)

    def test_lesson_lifecycle_comes_from_the_plan(self) -> None:
        self.assertEqual(
            set(model.LIFECYCLE_BY_TYPE["lesson"]),
            {"proposed", "experimental", "validated", "deprecated"},
        )
        model.validate_status("validated", "lesson")
        model.validate_status("draft", "lesson")
        with self.assertRaises(model.EngramError):
            model.validate_status("active", "lesson")

    def test_claim_lifecycle(self) -> None:
        model.validate_status("current", "claim")
        with self.assertRaises(model.EngramError):
            model.validate_status("validated", "claim")

    def test_unknown_status_rejected(self) -> None:
        with self.assertRaises(model.EngramError):
            model.validate_status("whatever")

    def test_evidence_gate(self) -> None:
        self.assertTrue(model.requires_evidence("active", "lesson"))
        self.assertTrue(model.requires_evidence("validated", "lesson"))
        self.assertTrue(model.requires_evidence("proposed", "lesson"))
        self.assertTrue(model.requires_evidence("experimental", "lesson"))
        self.assertTrue(model.requires_evidence("deprecated", "skill"))
        self.assertFalse(model.requires_evidence("draft", "lesson"))
        self.assertFalse(model.requires_evidence("active", "persona"))
        self.assertFalse(model.requires_evidence("active", "persona_overlay"))

    def test_body_required_fields(self) -> None:
        with self.assertRaises(model.EngramError):
            model.validate_body("lesson", {"when": "x", "do": "y"})
        model.validate_body(
            "lesson",
            {"when": "改插件配置", "do": "先改 cordis.yml", "because": "否则不生效"},
        )
        with self.assertRaises(model.EngramError):
            model.validate_body("experience", {"intent": "做点事", "outcome": "done"})
        model.validate_body("experience", {"intent": "做点事", "outcome": "partial"})

    def test_lesson_enums(self) -> None:
        with self.assertRaises(model.EngramError):
            model.validate_body(
                "lesson",
                {"when": "a", "do": "b", "because": "c", "applies_to": "everywhere"},
            )
        model.validate_body(
            "lesson",
            {"when": "a", "do": "b", "because": "c", "applies_to": "host",
             "mode_scope": "roleplay"},
        )

    def test_confidence_range(self) -> None:
        with self.assertRaises(model.EngramError):
            model.validate_body("insight", {"pattern": "p", "confidence": 1.5})
        model.validate_body("insight", {"pattern": "p", "confidence": 0.5})

    def test_overlay_forbidden_fields(self) -> None:
        for field in ("values", "boundaries", "working_style", "identity"):
            with self.assertRaises(model.EngramError):
                model.validate_overlay({"name": "a", field: []})
        with self.assertRaises(model.EngramError):
            model.validate_overlay({"name": "a", "unknown": 1})
        overlay = model.validate_overlay(
            {"name": "管家", "framing": "称呼用户为少爷", "voice_delta": {"tone": "恭敬"}}
        )
        self.assertEqual(overlay["display_name"], "管家")
        self.assertEqual(overlay["voice_delta"]["tone"], "恭敬")

    def test_overlay_display_name_defaults_to_name(self) -> None:
        for value in (None, "", "   "):
            overlay = model.validate_overlay({"name": "管家", "display_name": value})
            self.assertEqual(overlay["display_name"], "管家")
        with self.assertRaises(model.EngramError):
            model.validate_overlay({"name": "x" * 81})

    def test_edge_relations(self) -> None:
        model.validate_relation("applies_to")
        with self.assertRaises(model.EngramError):
            model.validate_relation("likes")

    def test_host_validation(self) -> None:
        model.validate_host("dsh")
        with self.assertRaises(model.EngramError):
            model.validate_host("unknown-host")
        with self.assertRaises(model.EngramError):
            model.validate_host(None, required=True)


class ConfigTest(unittest.TestCase):
    def test_env_override(self) -> None:
        with mock.patch.dict(os.environ, {"ENGRAM_HOME": r"C:\tmp\engram-home"}):
            paths = config.resolve_paths()
        self.assertEqual(paths.home, Path(r"C:\tmp\engram-home"))
        self.assertEqual(paths.db.name, "engram.db")

    def test_resolve_paths_creates_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "not-created"
            paths = config.resolve_paths(target)
            self.assertFalse(target.exists())
            self.assertEqual(paths.config_file, target.absolute() / "config.json")

    def test_detect_host_from_env_only(self) -> None:
        cleaned = {name: "" for _, names in config.HOST_SIGNALS for name in names}
        with mock.patch.dict(os.environ, cleaned, clear=False):
            for name in [n for _, names in config.HOST_SIGNALS for n in names]:
                os.environ.pop(name, None)
            self.assertIsNone(config.detect_host())
        with mock.patch.dict(os.environ, {"DSH_SESSION_ID": "s-1"}):
            self.assertEqual(config.detect_host(), "dsh")

    def test_detect_project_falls_back_to_directory_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "my-project"
            (root / "sub").mkdir(parents=True)
            self.assertEqual(config.detect_project(root / "sub"), "sub")
            (root / ".git").mkdir()
            self.assertEqual(config.detect_project(root / "sub"), "my-project")

    def test_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = config.resolve_paths(tmp)
            config.save_config(paths, {"host": "dsh", "project": "engram"})
            self.assertEqual(config.load_config(paths)["host"], "dsh")
            with self.assertRaises(model.EngramError):
                config.host_for_command(paths, "not-a-host")
            self.assertEqual(config.host_for_command(paths, None), "dsh")
            config.save_config(paths, {"host": "not-a-host"})
            with self.assertRaises(model.EngramError):
                config.host_for_command(paths, None)


class SchemaTest(unittest.TestCase):
    def test_schema_is_created_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(Path(tmp) / "engram.db")
            try:
                db.ensure_schema(conn)
                db.ensure_schema(conn)
                names = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type IN ('table','view')"
                    )
                }
                for expected in (
                    "node",
                    "edge",
                    "node_evidence",
                    "persona_version",
                    "access_log",
                    "node_fts",
                    "sleep_run",
                    "proposal",
                ):
                    self.assertIn(expected, names)
                for deferred in ("publication", "policy"):
                    self.assertNotIn(deferred, names)
                self.assertEqual(
                    conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION
                )
                self.assertEqual(
                    conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal"
                )
            finally:
                db.close_quietly(conn)

    def test_foreign_keys_are_on(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(Path(tmp) / "engram.db")
            try:
                db.ensure_schema(conn)
                self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            finally:
                db.close_quietly(conn)


class NoNetworkTest(unittest.TestCase):
    NETWORK_MODULES = {
        "socket",
        "ssl",
        "urllib",
        "http",
        "requests",
        "aiohttp",
        "ftplib",
        "smtplib",
        "telnetlib",
        "xmlrpc",
        "asyncio",
    }
    # The console is the one deliberate exception: a loopback-only UI server.
    # It may use the stdlib HTTP server and the URL *parser*; it may never use
    # an outbound client (urllib.request, http.client) or a raw socket API.
    LOCAL_SERVER_ALLOWED = {
        "serve.py": {"http.server", "urllib.parse"},
    }
    OUTBOUND_FORBIDDEN = {"urllib.request", "http.client", "socket", "ssl"}

    def test_package_imports_no_network_modules(self) -> None:
        offenders: list[str] = []
        outbound: list[str] = []
        for path in sorted(PACKAGE_DIR.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            allowed = self.LOCAL_SERVER_ALLOWED.get(path.name, set())
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    modules = [node.module or ""]
                else:
                    continue
                for module in modules:
                    top = module.split(".")[0]
                    if module in self.OUTBOUND_FORBIDDEN or top in self.OUTBOUND_FORBIDDEN:
                        outbound.append(f"{path.name}:{node.lineno} -> {module}")
                        continue
                    if top in self.NETWORK_MODULES and module not in allowed:
                        offenders.append(f"{path.name}:{node.lineno} -> {top}")
        self.assertEqual(offenders, [], "包内不允许网络依赖")
        self.assertEqual(outbound, [], "包内不允许出站网络客户端")

    def test_console_binds_loopback_only(self) -> None:
        source = (PACKAGE_DIR / "serve.py").read_text(encoding="utf-8")
        self.assertIn('("127.0.0.1", int(port))', source)
        self.assertNotIn("0.0.0.0", source)


if __name__ == "__main__":
    unittest.main()
