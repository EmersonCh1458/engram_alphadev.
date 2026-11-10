"""Daylight contrast floor.

The dark palette already encodes its ratios in DESIGN.md §2. The light theme is
a second surface and could quietly drift below WCAG AA, so the same rules are
checked by math here instead of by eye:

- body text >= 4.5:1 on every surface it is painted on (here >= 7 for Text)
- dim >= 4.5 on raised surfaces; faint is decorative/disabled only and must
  still clear 4.5 on the three surfaces DESIGN allows it on
- accent is a boundary/ring colour: >= 3:1 as a non-text element
- accent-text / on-accent / status text are text colours: >= 4.5
- line-strong (interactive boundary) >= 3:1 on raised surfaces
- the light palette must actually be light (and the dark palette dark), so a
  mis-pasted block cannot pass by carrying the dark numbers

Deliberately not asserted: accent text on selected/selected-strong (DESIGN §2
forbids using copper text there in both themes).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKENS_CSS = ROOT / "engram" / "web" / "css" / "tokens.css"

CSS_VAR = re.compile(r"--([a-z0-9-]+)\s*:\s*([^;]+);")
LIGHT_BLOCK = re.compile(r':root\[data-theme="light"\]\s*\{(.*?)\}', re.S)
DARK_BLOCK = re.compile(r"(?<!\]):root\s*\{(.*?)\}", re.S)


def block(pattern: re.Pattern[str], text: str) -> dict[str, str]:
    match = pattern.search(text)
    if not match:
        raise AssertionError("theme block missing")
    return {name.strip(): value.strip() for name, value in CSS_VAR.findall(match.group(1))}


def channel(value: float) -> float:
    value /= 255.0
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def luminance(hex_color: str) -> float:
    raw = hex_color.strip().lstrip("#")
    r, g, b = (int(raw[i : i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    first, second = sorted((luminance(a), luminance(b)), reverse=True)
    return (first + 0.05) / (second + 0.05)


class ThemeContrastTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        text = TOKENS_CSS.read_text(encoding="utf-8")
        cls.dark = block(DARK_BLOCK, text)
        cls.light = block(LIGHT_BLOCK, text)

    def assert_ratio(self, fg: str, bg: str, floor: float, label: str) -> None:
        ratio = contrast(self.light[fg], self.light[bg])
        self.assertGreaterEqual(ratio, floor, f"light {label}: {fg} on {bg} = {ratio:.2f} < {floor}")

    def test_text_clears_the_body_floor_everywhere(self) -> None:
        for surface in ("bg", "panel", "panel-2", "panel-3", "hover"):
            self.assert_ratio("text", surface, 7.0, "body text")

    def test_dim_clears_aa_on_raised_surfaces(self) -> None:
        for surface in ("bg", "panel", "panel-2", "panel-3", "hover"):
            self.assert_ratio("dim", surface, 4.5, "dim text")

    def test_faint_is_only_painted_where_it_clears_aa(self) -> None:
        # DESIGN §2 allows faint on bg/panel/panel-2 only.
        for surface in ("bg", "panel", "panel-2"):
            self.assert_ratio("faint", surface, 4.5, "faint meta")

    def test_accent_is_a_boundary_not_body_text(self) -> None:
        for surface in ("bg", "panel", "panel-2", "panel-3", "hover"):
            self.assert_ratio("accent", surface, 3.0, "accent ring")

    def test_copper_text_is_readable(self) -> None:
        for surface in ("bg", "panel", "panel-2", "accent-soft"):
            self.assert_ratio("accent-text", surface, 4.5, "copper text")
        self.assert_ratio("on-accent", "accent", 4.5, "text on accent fill")

    def test_status_text_is_readable(self) -> None:
        self.assert_ratio("ok-text", "ok-soft", 4.5, "ok text")
        self.assert_ratio("warn-text", "warn-soft", 4.5, "warn text")
        self.assert_ratio("bad-text", "bad-soft", 4.5, "bad text")
        for surface in ("bg", "panel", "panel-2"):
            self.assert_ratio("ok-text", surface, 4.5, "ok text")
            self.assert_ratio("warn-text", surface, 4.5, "warn text")
            self.assert_ratio("bad-text", surface, 4.5, "bad text")
            self.assert_ratio("info", surface, 4.5, "info text")

    def test_status_icons_clear_the_non_text_floor(self) -> None:
        for name in ("ok", "warn", "bad"):
            for surface in ("bg", "panel", "panel-2"):
                self.assert_ratio(name, surface, 3.0, f"{name} icon")

    def test_interactive_boundaries_clear_three_to_one(self) -> None:
        for surface in ("bg", "panel", "panel-2"):
            self.assert_ratio("line-strong", surface, 3.0, "control border")

    def test_separators_are_visible_but_quiet(self) -> None:
        self.assertGreaterEqual(contrast(self.light["line"], self.light["panel"]), 1.3)
        self.assertGreaterEqual(contrast(self.light["line-2"], self.light["panel"]), 1.5)

    def test_light_is_actually_light_and_dark_is_dark(self) -> None:
        self.assertGreater(luminance(self.light["bg"]), 0.7)
        self.assertLess(luminance(self.dark["bg"]), 0.05)
        self.assertGreater(luminance(self.light["panel"]), luminance(self.light["bg"]))
        self.assertGreater(luminance(self.light["panel-2"]), luminance(self.light["panel"]))
        self.assertLess(luminance(self.light["panel-3"]), luminance(self.light["bg"]))
        for name, value in self.light.items():
            if name in self.dark:
                self.assertNotEqual(
                    value.lower(), self.dark[name].lower(), f"--{name} is identical in both themes"
                )

    def test_dark_ratios_are_unchanged(self) -> None:
        # The V2.2 palette had Text 15.3:1 and dim 7.3:1 on Bg; keep them.
        self.assertLess(contrast(self.dark["text"], self.dark["bg"]), 16.0)
        self.assertGreaterEqual(contrast(self.dark["text"], self.dark["bg"]), 15.0)
        self.assertGreaterEqual(contrast(self.dark["dim"], self.dark["bg"]), 7.0)


if __name__ == "__main__":
    unittest.main()
