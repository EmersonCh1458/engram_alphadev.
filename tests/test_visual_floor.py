"""Information text never drops below 12px.

The README's readability rule ("min 26 chars per line, min 12px text") is easy
to state and easy to break with a stray `font-size: 11px`. This test scans the
three front ends at the source level, because none of them is rendered in CI.

It also pins the desktop faint-text rule: `TextFaint` is for decoration and
disabled states only, so functional copy may not use it — hence no view or
control may reference the brush at all.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
WEB = ROOT / "engram" / "web"
CANVAS = ROOT / "p3b" / "canvas" / "index.html"
TOKENS = APP / "Styles" / "Tokens.axaml"

MIN_PX = 12.0
SIZE_ATTR = re.compile(r'FontSize="([0-9]+(?:\.[0-9]+)?)"')
CSS_SIZE = re.compile(r"font-size\s*:\s*([0-9]+(?:\.[0-9]+)?)px", re.IGNORECASE)
CSS_SHORTHAND = re.compile(r"(?<!-)font\s*:\s*([0-9]+(?:\.[0-9]+)?)px", re.IGNORECASE)


def small(match: re.Match[str]) -> bool:
    return float(match.group(1)) < MIN_PX


class VisualFloorTest(unittest.TestCase):
    def test_desktop_declared_font_sizes(self) -> None:
        for path in sorted(APP.rglob("*.axaml")):
            text = path.read_text(encoding="utf-8")
            for match in SIZE_ATTR.finditer(text):
                self.assertFalse(
                    small(match), f"{path.relative_to(ROOT)}: FontSize={match.group(1)}"
                )

    def test_web_declared_font_sizes(self) -> None:
        for path in sorted(WEB.rglob("*.css")) + sorted(WEB.rglob("*.js")):
            text = path.read_text(encoding="utf-8")
            for match in CSS_SIZE.finditer(text):
                self.assertFalse(
                    small(match), f"{path.relative_to(ROOT)}: font-size {match.group(1)}px"
                )
            for match in CSS_SHORTHAND.finditer(text):
                self.assertFalse(
                    small(match), f"{path.relative_to(ROOT)}: font shorthand {match.group(1)}px"
                )

    def test_canvas_declared_font_sizes(self) -> None:
        text = CANVAS.read_text(encoding="utf-8")
        for match in CSS_SIZE.finditer(text):
            self.assertFalse(small(match), f"p3b/canvas: font-size {match.group(1)}px")

    def test_faint_is_decoration_only(self) -> None:
        offenders = []
        for path in sorted(APP.rglob("*.axaml")):
            if path == TOKENS:
                continue
            if "TextFaint" in path.read_text(encoding="utf-8"):
                offenders.append(str(path.relative_to(ROOT)))
        for path in sorted((APP / "Controls").rglob("*.cs")):
            if "TextFaint" in path.read_text(encoding="utf-8"):
                offenders.append(str(path.relative_to(ROOT)))
        self.assertEqual(offenders, [], "functional text must use TextDim, not TextFaint")


if __name__ == "__main__":
    unittest.main()
