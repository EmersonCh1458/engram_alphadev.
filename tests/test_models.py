"""Local model paths: template merge, path overrides, rebase and migration."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import models, settings  # noqa: E402
from engram.model import EngramError  # noqa: E402


def write_bytes(path: Path, size: int = 8) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"g" * size)
    return path


class ModelsCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.models_dir = base / "models"
        self.summarizer = write_bytes(self.models_dir / "summarizer.gguf")
        self.mmproj = write_bytes(self.models_dir / "mmproj.gguf")
        self.reflector = write_bytes(self.models_dir / "reflector.gguf")
        self.tagger = write_bytes(self.models_dir / "tagger.gguf")
        self.server = write_bytes(self.models_dir / "llama-server.exe")
        self.config = base / "p3b" / "config.json"
        self.template = {
            "server": {"exe": str(self.server)},
            "models": {
                "summarizer": {
                    "path": str(self.summarizer),
                    "mmproj": str(self.mmproj),
                },
                "reflector": {"path": str(self.reflector)},
                "tagger": {"path": str(self.tagger)},
            },
        }
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(json.dumps(self.template), encoding="utf-8")
        self._env = mock.patch.dict(
            os.environ, {"ENGRAM_P3B_CONFIG": str(self.config)}, clear=False
        )
        self._env.start()
        self.addCleanup(self._env.stop)

    def state(self, home: Path | None = None):
        return models.effective(home or self.home)

    # -- template merge ----------------------------------------------------
    def test_template_roles_are_effective_and_available(self) -> None:
        state = self.state()
        self.assertTrue(state.available, state.problems)
        self.assertEqual(state.role_names(), ["summarizer", "reflector", "tagger"])
        roles = {role.name: role for role in state.roles}
        self.assertEqual(roles["summarizer"].path, str(self.summarizer))
        self.assertEqual(roles["summarizer"].mmproj, str(self.mmproj))
        self.assertEqual(roles["summarizer"].source, "template")
        self.assertTrue(roles["summarizer"].exists)
        self.assertEqual(roles["summarizer"].size_bytes, 8)
        self.assertTrue(state.server_exists)
        self.assertEqual(state.common_root, str(self.models_dir))

    def test_settings_override_and_relative_paths(self) -> None:
        root = Path(self.tmp.name) / "big"
        write_bytes(root / "a" / "sub.gguf")
        state, changes = models.apply(
            self.home,
            root=str(root),
            role_paths={"summarizer": {"path": "a/sub.gguf"}},
        )
        self.assertTrue(state.available, state.problems)
        roles = {role.name: role for role in state.roles}
        self.assertEqual(roles["summarizer"].path, str(root / "a" / "sub.gguf"))
        self.assertEqual(roles["summarizer"].source, "settings")
        self.assertTrue(changes)
        document = json.loads((self.home / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(document["models"]["root"], str(root))
        self.assertEqual(document["models"]["paths"]["summarizer"]["path"], "a/sub.gguf")

    def test_null_inherits_and_empty_mmproj_clears(self) -> None:
        models.apply(self.home, role_paths={"summarizer": {"mmproj": ""}})
        state = self.state()
        roles = {role.name: role for role in state.roles}
        self.assertIsNone(roles["summarizer"].mmproj)
        # path was not sent: the template value survives
        self.assertEqual(roles["summarizer"].path, str(self.summarizer))

    def test_redundant_override_is_not_stored(self) -> None:
        models.apply(
            self.home,
            role_paths={"summarizer": {"path": str(self.summarizer)}},
        )
        document = json.loads((self.home / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(document["models"]["paths"], {})

    def test_apply_rejects_relative_path_without_root(self) -> None:
        with self.assertRaises(EngramError):
            models.apply(self.home, role_paths={"tagger": {"path": "x.gguf"}})

    def test_apply_rejects_empty_path(self) -> None:
        with self.assertRaises(EngramError):
            models.apply(self.home, role_paths={"tagger": {"path": ""}})

    def test_apply_rejects_relative_root(self) -> None:
        with self.assertRaises(EngramError):
            models.apply(self.home, root="relative/models")

    def test_missing_template_is_reported_not_raised(self) -> None:
        with mock.patch.dict(
            os.environ, {"ENGRAM_P3B_CONFIG": str(Path(self.tmp.name) / "nope.json")}
        ):
            state = models.effective(self.home)
        self.assertFalse(state.available)
        self.assertIn("未安装", state.reason)

    def test_missing_model_file_is_an_error_problem(self) -> None:
        self.summarizer.unlink()
        state = self.state()
        self.assertFalse(state.available)
        self.assertIn("summarizer", state.reason)

    def test_missing_root_is_a_warning_not_an_error(self) -> None:
        models.apply(self.home, root=str(Path(self.tmp.name) / "gone"))
        state = self.state()
        levels = {item["id"]: item["level"] for item in state.problems}
        self.assertEqual(levels["models.root"], "warning")
        self.assertTrue(state.available, state.problems)

    # -- rebase ------------------------------------------------------------
    def test_rebase_rewrites_relative_paths_for_the_new_root(self) -> None:
        old = Path(self.tmp.name) / "old"
        write_bytes(old / "x" / "summarizer.gguf")
        models.apply(self.home, root=str(old), role_paths={"summarizer": {"path": "x/summarizer.gguf"}})
        new = Path(self.tmp.name) / "new"
        state, changes = models.rebase(self.home, str(new))
        self.assertTrue(changes)
        document = json.loads((self.home / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(document["models"]["root"], str(new))
        self.assertEqual(document["models"]["paths"]["summarizer"]["path"], "x/summarizer.gguf")
        self.assertEqual(state.root, str(new))

    def test_rebase_uses_common_root_when_no_root_is_configured(self) -> None:
        state, _ = models.rebase(self.home, str(Path(self.tmp.name) / "elsewhere"))
        self.assertEqual(
            json.loads((self.home / "settings.json").read_text(encoding="utf-8"))["models"]["root"],
            str(Path(self.tmp.name) / "elsewhere"),
        )
        self.assertEqual(state.root, str(Path(self.tmp.name) / "elsewhere"))

    # -- migration ---------------------------------------------------------
    def _plan(self, dest: Path, **kwargs):
        return models.plan_migration(self.state(), str(dest), **kwargs)

    def test_plan_lists_every_file_once(self) -> None:
        plan = self._plan(Path(self.tmp.name) / "dest")
        self.assertTrue(plan.ok, plan.errors)
        sources = [item.source for item in plan.files]
        self.assertIn(str(self.summarizer), sources)
        self.assertIn(str(self.mmproj), sources)
        self.assertEqual(len(sources), len(set(sources)))
        self.assertEqual(plan.total_bytes, 4 * 8)
        self.assertTrue(all(item.action == "copy" for item in plan.files))

    def test_plan_skips_identical_targets_and_flags_conflicts(self) -> None:
        dest = Path(self.tmp.name) / "dest"
        write_bytes(dest / "summarizer.gguf", 8)  # same size: skipped
        write_bytes(dest / "reflector.gguf", 3)  # different size: conflict
        plan = self._plan(dest)
        actions = {Path(item.target).name: item.action for item in plan.files}
        self.assertEqual(actions["summarizer.gguf"], "skip")
        self.assertEqual(actions["reflector.gguf"], "conflict")
        self.assertFalse(plan.ok)
        self.assertTrue(any("reflector.gguf" in error for error in plan.errors))

    def test_plan_overwrite_turns_conflict_into_copy(self) -> None:
        dest = Path(self.tmp.name) / "dest"
        write_bytes(dest / "reflector.gguf", 3)
        plan = self._plan(dest, overwrite=True)
        actions = {Path(item.target).name: item.action for item in plan.files}
        self.assertEqual(actions["reflector.gguf"], "copy")
        self.assertTrue(plan.ok, plan.errors)

    def test_plan_same_directory_is_an_error(self) -> None:
        plan = models.plan_migration(self.state(), str(self.models_dir))
        self.assertFalse(plan.ok)
        self.assertTrue(plan.errors)

    def test_migrate_copies_and_repoints_settings(self) -> None:
        dest = Path(self.tmp.name) / "dest"
        plan = self._plan(dest)
        progress: list[tuple[int, int, str]] = []
        report = models.migrate(plan, self.home, progress=lambda *args: progress.append(args))
        self.assertEqual(report["status"], "done", report["error"])
        self.assertEqual(report["files_done"], len(plan.files))
        self.assertTrue((dest / "summarizer.gguf").exists())
        self.assertEqual((dest / "summarizer.gguf").read_bytes(), b"g" * 8)
        self.assertTrue(progress)
        document = json.loads((self.home / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(document["models"]["root"], str(dest))
        self.assertEqual(document["models"]["paths"]["summarizer"]["path"], "summarizer.gguf")
        self.assertEqual(
            document["models"]["paths"]["summarizer"]["mmproj"], "mmproj.gguf"
        )
        # Migration never touches the template file itself.
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), self.template)

    def test_migrate_move_deletes_verified_sources(self) -> None:
        dest = Path(self.tmp.name) / "dest"
        plan = self._plan(dest)
        report = models.migrate(plan, self.home, move=True)
        self.assertEqual(report["status"], "done", report["error"])
        self.assertFalse(self.summarizer.exists())
        self.assertFalse(self.mmproj.exists())
        self.assertTrue((dest / "summarizer.gguf").exists())
        self.assertEqual(len(report["deleted"]), len(plan.files))

    def test_migrate_failure_keeps_settings_untouched(self) -> None:
        dest = Path(self.tmp.name) / "dest"
        plan = self._plan(dest)

        def boom(*args, **kwargs):
            raise EngramError("磁盘炸了")

        with mock.patch("engram.models._copy_with_progress", side_effect=boom):
            report = models.migrate(plan, self.home)
        self.assertEqual(report["status"], "failed")
        self.assertIn("磁盘炸了", report["error"])
        # Nothing was saved: the failure happens before settings are rewritten.
        self.assertIsNone(settings.load(self.home)["models"]["root"])

    def test_migrate_refuses_plan_with_errors(self) -> None:
        plan = models.plan_migration(self.state(), str(self.models_dir))
        report = models.migrate(plan, self.home)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(report["error"])

    def test_human_bytes(self) -> None:
        self.assertEqual(models.human_bytes(0), "0 B")
        self.assertEqual(models.human_bytes(1536), "1.5 KB")
        self.assertEqual(models.human_bytes(2 * 1024 ** 3), "2.0 GB")


class ScanCase(unittest.TestCase):
    """`models.scan_root` feeds the model dropdowns."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "root"
        write_bytes(self.root / "loose.gguf", 3)
        write_bytes(self.root / "lmstudio-community" / "Qwen" / "Qwen-Q4_K_M.gguf", 10)
        write_bytes(self.root / "lmstudio-community" / "Qwen" / "mmproj-Qwen.gguf", 4)
        write_bytes(self.root / "nested" / "deep" / "a.gguf")
        write_bytes(self.root / "notes.txt")
        write_bytes(self.root / ".cache" / "hidden.gguf")
        deep = self.root
        for index in range(6):
            deep = deep / f"d{index}"
        write_bytes(deep / "too-deep.gguf")

    def test_lists_gguf_relative_paths_and_flags_projectors(self) -> None:
        result = models.scan_root(self.root)
        self.assertEqual(result["root"], str(self.root))
        self.assertFalse(result["truncated"])
        self.assertEqual(
            [item["rel_path"] for item in result["files"]],
            [
                "lmstudio-community/Qwen/mmproj-Qwen.gguf",
                "lmstudio-community/Qwen/Qwen-Q4_K_M.gguf",
                "loose.gguf",
                "nested/deep/a.gguf",
            ],
        )
        self.assertEqual(
            [item["is_mmproj"] for item in result["files"]],
            [True, False, False, False],
        )
        self.assertEqual(result["files"][2]["size_bytes"], 3)
        self.assertTrue(Path(result["files"][0]["path"]).is_absolute())

    def test_max_depth_and_limit(self) -> None:
        shallow = models.scan_root(self.root, max_depth=1)
        self.assertEqual([item["rel_path"] for item in shallow["files"]], ["loose.gguf"])
        middle = models.scan_root(self.root, max_depth=2)
        self.assertEqual([item["rel_path"] for item in middle["files"]], ["loose.gguf"])
        limited = models.scan_root(self.root, limit=1)
        self.assertTrue(limited["truncated"])
        self.assertEqual(len(limited["files"]), 1)

    def test_rejects_bad_roots(self) -> None:
        with self.assertRaises(EngramError):
            models.scan_root("relative/path")
        with self.assertRaises(EngramError):
            models.scan_root(self.root / "missing")
        with self.assertRaises(EngramError):
            models.scan_root(self.root / "notes.txt")
        with self.assertRaises(EngramError):
            models.scan_root(self.root, max_depth=-1)
        with self.assertRaises(EngramError):
            models.scan_root(self.root, limit=0)


if __name__ == "__main__":
    unittest.main()
