"""Motion is one decision, written once.

`MotionPlan.cs` is the desktop source of truth; `motion.css` is its web twin,
and `Design/Motion` has to match both. This test pins the numbers, the shared
easing curve, the reduced-motion zeroing, and the rule that stylesheets and
scripts read the tokens instead of hard-coding a duration of their own.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "engram" / "web"
MOTION = WEB / "css" / "motion.css"
APP_CSS = WEB / "css" / "app.css"
INDEX = WEB / "index.html"
UI_JS = WEB / "js" / "ui.js"
PLAN = ROOT / "app" / "Services" / "MotionPlan.cs"

CSS_PROP = re.compile(r"--([a-z0-9-]+)\s*:\s*([^;]+);")
RAW_MS = re.compile(r"\b(\d+)ms\b")


def block_css(text: str) -> dict[str, str]:
    return {f"--{name.strip()}": value.strip() for name, value in CSS_PROP.findall(text)}


def strip_reduced(text: str) -> str:
    start = text.find("@media (prefers-reduced-motion: reduce)")
    if start < 0:
        return text
    depth = 0
    for index in range(text.index("{", start), len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[:start] + text[index + 1 :]
    return text[:start]


class WebMotionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.motion_text = MOTION.read_text(encoding="utf-8")
        cls.motion = block_css(strip_reduced(cls.motion_text))
        cls.reduced = block_css(
            cls.motion_text[cls.motion_text.index("@media (prefers-reduced-motion") :]
        )

    def test_durations_match_the_desktop_plan(self) -> None:
        self.assertEqual(self.motion["--dur-fast"], "120ms")
        self.assertEqual(self.motion["--dur-base"], "160ms")
        self.assertEqual(self.motion["--dur-slow"], "180ms")
        self.assertEqual(self.motion["--dur-exit"], "120ms")
        self.assertEqual(self.motion["--dur-hold"], "80ms")
        self.assertEqual(self.motion["--view-transition"], "120ms")
        self.assertEqual(self.motion["--dur"], "var(--dur-base)")
        # V3.0 budget 80–240ms: feedback / enter / signature classes (DESIGN §8).
        self.assertEqual(self.motion["--dur-press"], "80ms")
        self.assertEqual(self.motion["--dur-enter"], "140ms")
        self.assertEqual(self.motion["--dur-stagger"], "24ms")
        self.assertEqual(self.motion["--dur-signature"], "220ms")
        self.assertEqual(self.motion["--dur-theme"], "200ms")
        # The decision counter keeps its own name: same 200ms as the theme
        # cross-fade today, different meaning, so it must not borrow the token.
        self.assertEqual(self.motion["--dur-count"], "200ms")

        plan = PLAN.read_text(encoding="utf-8")
        for value in ("120", "160", "180", "80", "140", "24", "220", "200"):
            self.assertIn(f"TimeSpan.FromMilliseconds({value})", plan)

    def test_easing_curve_is_cubic_and_shared(self) -> None:
        self.assertEqual(self.motion["--ease"], "cubic-bezier(0.215, 0.61, 0.355, 1)")
        # Overshoot curve exists for the two signature moments only (DESIGN §8).
        self.assertEqual(self.motion["--ease-signature"], "cubic-bezier(0.34, 1.3, 0.64, 1)")
        plan = PLAN.read_text(encoding="utf-8")
        self.assertIn("SignatureEasing", plan)

    def test_reduced_motion_zeroes_every_duration(self) -> None:
        for name in (
            "--dur-fast",
            "--dur-base",
            "--dur-slow",
            "--dur-exit",
            "--dur-hold",
            "--dur",
            "--view-transition",
            "--dur-press",
            "--dur-enter",
            "--dur-stagger",
            "--dur-signature",
            "--dur-theme",
            "--dur-count",
        ):
            self.assertEqual(self.reduced[name], "0ms", name)

    def test_stylesheet_reads_tokens_instead_of_literals(self) -> None:
        text = APP_CSS.read_text(encoding="utf-8")
        self.assertEqual(RAW_MS.findall(strip_reduced(text)), [], "raw ms in app.css")
        self.assertIn("var(--dur", text)

    def test_scripts_read_tokens_instead_of_literals(self) -> None:
        self.assertEqual(RAW_MS.findall(UI_JS.read_text(encoding="utf-8")), [])

    def test_no_infinite_loop_survives(self) -> None:
        text = strip_reduced(APP_CSS.read_text(encoding="utf-8"))
        self.assertNotIn("infinite", text)

    def test_load_order_tokens_then_motion_then_app(self) -> None:
        html = INDEX.read_text(encoding="utf-8")
        tokens = html.index("css/tokens.css")
        motion = html.index("css/motion.css")
        app = html.index("css/app.css")
        self.assertLess(tokens, motion)
        self.assertLess(motion, app)

    def test_design_motion_section_matches(self) -> None:
        design = (ROOT / "DESIGN.md").read_text(encoding="utf-8")
        section = design[design.index("## 8. 动效") :]
        for value in (
            "80–240ms",
            "120ms",
            "160ms",
            "180ms",
            "cubic-bezier(0.215, 0.61, 0.355, 1)",
            "cubic-bezier(0.34, 1.3, 0.64, 1)",
            "--dur-press",
            "--dur-enter",
            "--dur-stagger",
            "--dur-signature",
            "--dur-theme",
            "--dur-count",
        ):
            self.assertIn(value, section)


if __name__ == "__main__":
    unittest.main()
