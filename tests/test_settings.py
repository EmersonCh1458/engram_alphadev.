"""Settings: one schema, defaults fill-in, strict validation on write."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import model, settings  # noqa: E402


class SettingsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_missing_file_returns_defaults(self) -> None:
        data = settings.load(self.home)
        self.assertEqual(data["recall"]["budget"], 800)
        self.assertEqual(data["appearance"]["theme"], "dark")
        self.assertFalse((self.home / "settings.json").exists())

    def test_roundtrip(self) -> None:
        saved = settings.save(self.home, {"recall": {"budget": 1200, "limit": 4}})
        self.assertEqual(saved["recall"]["budget"], 1200)
        raw = json.loads((self.home / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["recall"]["limit"], 4)
        self.assertEqual(raw["capture"]["enabled"], True)  # defaults preserved

    def test_partial_file_is_filled(self) -> None:
        (self.home / "settings.json").write_text('{"appearance": {"theme": "light"}}', encoding="utf-8")
        data = settings.load(self.home)
        self.assertEqual(data["appearance"]["theme"], "light")
        self.assertEqual(data["appearance"]["density"], "compact")
        self.assertEqual(data["recall"]["budget"], 800)

    def test_validate_rejects_bad_values(self) -> None:
        cases = [
            {"recall": {"budget": 10}},
            {"recall": {"limit": 99}},
            {"appearance": {"theme": "neon"}},
            {"capture": {"enabled": "yes"}},
            {"bogus": 1},
            {"recall": {"nope": 1}},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                self.assertTrue(settings.validate(payload))

    def test_save_refuses_invalid(self) -> None:
        with self.assertRaises(model.EngramError):
            settings.save(self.home, {"recall": {"budget": 9999}})
        self.assertFalse((self.home / "settings.json").exists())

    def test_corrupt_file_is_reported(self) -> None:
        (self.home / "settings.json").write_text("{broken", encoding="utf-8")
        with self.assertRaises(model.EngramError):
            settings.load(self.home)

    def test_unknown_theme_is_coerced_to_dark(self) -> None:
        (self.home / "settings.json").write_text(
            '{"appearance": {"theme": "sepia"}}', encoding="utf-8"
        )
        data = settings.load(self.home)
        self.assertEqual(data["appearance"]["theme"], "dark")
        # The next save must not fail on the value normalize already repaired.
        saved = settings.save(self.home, {"appearance": {"motion": "reduced"}})
        self.assertEqual(saved["appearance"]["theme"], "dark")
        self.assertEqual(saved["appearance"]["motion"], "reduced")

    def test_diff_is_flat_and_only_changes(self) -> None:
        before = settings.defaults()
        after = settings.normalize({"recall": {"budget": 1000}, "appearance": {"motion": "reduced"}})
        changed = {item["key"]: (item["before"], item["after"]) for item in settings.diff(before, after)}
        self.assertEqual(changed["recall.budget"], (800, 1000))
        self.assertEqual(changed["appearance.motion"], ("full", "reduced"))
        self.assertNotIn("capture.enabled", changed)

    def test_deep_merge_preserves_omitted_keys(self) -> None:
        settings.save(
            self.home,
            {
                "recall": {"limit": 4},
                "advanced": {"read_only": True},
                "publish": {"default_target": "dsh"},
            },
        )
        saved = settings.save(self.home, {"appearance": {"motion": "reduced"}})
        self.assertEqual(saved["appearance"]["motion"], "reduced")
        self.assertEqual(saved["recall"]["limit"], 4)
        self.assertEqual(saved["recall"]["budget"], 800)
        self.assertTrue(saved["advanced"]["read_only"])
        self.assertEqual(saved["publish"]["default_target"], "dsh")

    def test_deep_merge_replaces_lists_and_scalars(self) -> None:
        merged = settings.deep_merge({"a": {"list": [1, 2]}, "b": 1}, {"a": {"list": [3]}, "b": 2})
        self.assertEqual(merged, {"a": {"list": [3]}, "b": 2})

    def test_version_is_written(self) -> None:
        settings.save(self.home, {})
        raw = json.loads((self.home / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], settings.SETTINGS_VERSION)

    # -- models section ----------------------------------------------------
    def test_models_defaults_without_file(self) -> None:
        data = settings.load(self.home)
        self.assertEqual(
            data["models"], {"root": None, "server_exe": None, "paths": {}}
        )

    def test_models_accepts_absolute_and_relative_paths(self) -> None:
        absolute = str(Path(self.tmp.name) / "m" / "a.gguf")
        payload = {
            "models": {
                "root": str(Path(self.tmp.name) / "m"),
                "server_exe": str(Path(self.tmp.name) / "llama-server.exe"),
                "paths": {"summarizer": {"path": "a.gguf", "mmproj": None}},
            }
        }
        self.assertEqual(settings.validate(payload), [])
        saved = settings.save(self.home, payload)
        self.assertEqual(saved["models"]["paths"]["summarizer"]["path"], "a.gguf")
        self.assertEqual(
            settings.load(self.home)["models"]["server_exe"],
            str(Path(self.tmp.name) / "llama-server.exe"),
        )
        self.assertTrue(absolute)
        self.assertEqual(settings.validate({"models": {"paths": {"summarizer": {"path": absolute}}}}), [])

    def test_models_rejects_bad_shapes(self) -> None:
        cases = [
            {"models": {"paths": {"summarizer": {"path": "rel.gguf"}}}},
            {"models": {"root": "rel"}},
            {"models": {"root": 5}},
            {"models": {"paths": {"bad role": {"path": None}}}},
            {"models": {"paths": {"summarizer": {"path": ""}}}},
            {"models": {"paths": {"summarizer": {"nope": 1}}}},
            {"models": {"paths": {"summarizer": "nope"}}},
            {"models": {"extra": 1}},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                self.assertTrue(settings.validate(payload))

    def test_models_normalize_drops_junk_but_keeps_paths(self) -> None:
        data = settings.normalize(
            {
                "models": {
                    "root": 5,
                    "paths": {
                        "summarizer": {"path": "E:/m/a.gguf", "junk": 1},
                        "bad": "nope",
                    },
                }
            }
        )
        self.assertIsNone(data["models"]["root"])
        self.assertEqual(data["models"]["paths"], {"summarizer": {"path": "E:/m/a.gguf"}})

    def test_models_survive_a_console_partial_save(self) -> None:
        settings.save(
            self.home,
            {
                "models": {
                    "root": str(Path(self.tmp.name) / "m"),
                    "paths": {"summarizer": {"path": "a.gguf"}},
                }
            },
        )
        settings.save(self.home, {"appearance": {"theme": "light"}})  # merge=True
        saved = settings.load(self.home)
        self.assertEqual(saved["appearance"]["theme"], "light")
        self.assertEqual(saved["models"]["paths"]["summarizer"]["path"], "a.gguf")


if __name__ == "__main__":
    unittest.main()
