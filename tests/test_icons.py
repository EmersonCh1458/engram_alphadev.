"""The icon set has one source and two products.

`design/icons/lucide/*.svg` is the source (upstream Lucide, unmodified).
`tools/gen_icons.py` renders `engram/web/icons/sprite.svg` (symbols for `<use>`)
and `app/Styles/Icons.axaml` (StreamGeometry for Path). This test pins:

- the generated regions are in sync with the sources (so a hand edit fails);
- both products expose exactly the same icon names;
- the desktop geometry is well-formed, absolute SVG subset that Avalonia reads,
  and every coordinate still fits the 24x24 Lucide canvas;
- the licence stays attached (ISC requires the notice to travel with copies).

Why the geometry check matters: `gen_icons` converts relative SVG shorthand
into absolute commands. A sign slip there is invisible in the build — Avalonia
parses path data at render time, not at compile time — so the coordinate-range
assertion is the cheap guard that catches a flipped `+`/`-`.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "design" / "icons" / "lucide"
SOURCES_NOTE = SOURCES / "SOURCES.md"
SPRITE = ROOT / "engram" / "web" / "icons" / "sprite.svg"
AXAML = ROOT / "app" / "Styles" / "Icons.axaml"

SYMBOL = re.compile(r'<symbol id="i-([a-z-]+)" viewBox="([^"]+)"')
GEOMETRY = re.compile(r'<StreamGeometry x:Key="Icon\.([A-Za-z]+)">([^<]+)</StreamGeometry>')
TOKEN = re.compile(r"[A-Za-z]|-?(?:\d+\.?\d*|\.\d+)")

# Absolute commands only, with the argument count gen_icons emits.
ARITY = {"M": 2, "L": 2, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
CANVAS = 24.0
SLACK = 1.5  # Lucide lets a couple of strokes sit just outside the viewBox


def pascal_to_kebab(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "-", name).lower()


class IconSetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sprite = SPRITE.read_text(encoding="utf-8")
        cls.axaml = AXAML.read_text(encoding="utf-8")
        cls.source_names = sorted(path.stem for path in SOURCES.glob("*.svg"))
        cls.symbols = {name: box for name, box in SYMBOL.findall(cls.sprite)}
        cls.geometries = {name: data for name, data in GEOMETRY.findall(cls.axaml)}

    def test_sources_are_present(self) -> None:
        self.assertGreaterEqual(len(self.source_names), 14, "the Lucide subset shrank unexpectedly")
        for path in SOURCES.glob("*.svg"):
            text = path.read_text(encoding="utf-8")
            self.assertIn('viewBox="0 0 24 24"', text, f"{path.name} left the 24x24 grid")
            self.assertIn("ISC", text, f"{path.name} lost its licence banner")

    def test_both_products_expose_the_same_icons(self) -> None:
        self.assertEqual(sorted(self.symbols), self.source_names, "sprite is out of step")
        kebab = sorted(pascal_to_kebab(name) for name in self.geometries)
        self.assertEqual(kebab, self.source_names, "Icons.axaml is out of step")

    def test_symbols_share_the_lucide_grid_and_stroke(self) -> None:
        for name, box in self.symbols.items():
            self.assertEqual(box, "0 0 24 24", f"i-{name} viewBox")
        self.assertIn('stroke="currentColor"', self.sprite)
        self.assertIn('stroke-width="2"', self.sprite)
        for name in ("i-search", "i-command", "i-refresh"):
            self.assertIn(f'id="{name}"', self.sprite)

    def test_desktop_geometry_is_absolute_and_on_canvas(self) -> None:
        for name, data in self.geometries.items():
            tokens = TOKEN.findall(data)
            index = 0
            seen = 0
            while index < len(tokens):
                command = tokens[index]
                self.assertIn(command, ARITY, f"Icon.{name}: {command!r} is not an emitted command")
                index += 1
                arity = ARITY[command]
                self.assertLessEqual(index + arity, len(tokens), f"Icon.{name}: {command} truncated")
                numbers = [float(value) for value in tokens[index : index + arity]]
                index += arity
                seen += 1
                if arity and arity % 2 == 0:
                    for value in numbers:
                        self.assertLessEqual(
                            abs(value), CANVAS + SLACK, f"Icon.{name}: {value} left the 24x24 canvas"
                        )
                elif command == "A":
                    for value in (numbers[5], numbers[6]):
                        self.assertLessEqual(
                            abs(value), CANVAS + SLACK, f"Icon.{name}: {value} left the 24x24 canvas"
                        )
            self.assertGreater(seen, 0, f"Icon.{name} has no geometry")
            self.assertTrue(data.startswith("M "), f"Icon.{name} must start with an absolute move")

    def test_generated_regions_are_up_to_date(self) -> None:
        tools = str(ROOT / "tools")
        sys.path.insert(0, tools)
        try:
            import gen_icons
        finally:
            sys.path.remove(tools)
        self.assertEqual(
            gen_icons.check(),
            [],
            "generated icon regions drifted from design/icons/lucide — run "
            "`python tools/gen_icons.py --write`",
        )

    def test_licence_notice_travels_with_the_copies(self) -> None:
        note = SOURCES_NOTE.read_text(encoding="utf-8")
        self.assertIn("ISC License", note)
        self.assertIn("Copyright (c) 2026 Lucide Icons and Contributors", note)
        self.assertIn("cdn.jsdelivr.net/npm/lucide-static", note)
        self.assertIn("ISC", self.sprite)
        self.assertIn("ISC", self.axaml)


if __name__ == "__main__":
    unittest.main()
