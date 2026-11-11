"""One palette, three copies, two themes.

The palette is duplicated on purpose: the desktop app (Avalonia), the web
console (zero-build, offline) and the flow canvas iframe all have to load with
no shared asset pipeline. Since V2.4 the copies are *generated*: the single
source is `design/tokens.dtcg.json` and `tools/gen_tokens.py` renders all three
plus the DESIGN.md table. This test is the enforcement point that keeps them
from drifting — it pins the values it always pinned, and additionally fails when
a generated region no longer matches the DTCG source.

Dark (Nocturne) is pinned byte-for-byte: it is the V2.2 design and the default.
Light (Daylight) is the second theme, same keys, pinned values. Every brush now
lives in a Dark/Light ThemeDictionary on the desktop side.

It also pins the shape rules that regressions love to break (control radius 4,
overlay radius 8) and rejects the retired blue-grey palette anywhere.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKENS_CSS = ROOT / "engram" / "web" / "css" / "tokens.css"
AXAML = ROOT / "app" / "Styles" / "Tokens.axaml"
CANVAS = ROOT / "p3b" / "canvas" / "index.html"

CSS_VAR = re.compile(r"--([a-z0-9-]+)\s*:\s*([^;]+);")
CSS_BLOCK = re.compile(r"(:root(?:\[data-theme=\"light\"\])?)\s*\{(.*?)\}", re.S)
AXAML_BRUSH = re.compile(r'x:Key="(\w+)"\s+Color="(#[0-9A-Fa-f]{6})"')
AXAML_FONT = re.compile(r'x:Key="(\w+)"\s*>([^<]+)</FontFamily>')
THEME_DICT = re.compile(r'<ResourceDictionary x:Key="(Dark|Light)">(.*?)</ResourceDictionary>', re.S)

# Avalonia brush key -> CSS custom property.
BRUSH_MAP = {
    "Bg": "bg",
    "Panel": "panel",
    "Panel2": "panel-2",
    "Panel3": "panel-3",
    "Hover": "hover",
    "Selected": "selected",
    "SelectedStrong": "selected-strong",
    "Line": "line",
    "Line2": "line-2",
    "LineStrong": "line-strong",
    "Text": "text",
    "TextDim": "dim",
    "TextFaint": "faint",
    "Accent": "accent",
    "AccentHover": "accent-hover",
    "AccentSoft": "accent-soft",
    "AccentBorder": "accent-border",
    "AccentText": "accent-text",
    "OnAccent": "on-accent",
    "Ok": "ok",
    "OkSoft": "ok-soft",
    "OkBorder": "ok-border",
    "OkText": "ok-text",
    "Warn": "warn",
    "WarnSoft": "warn-soft",
    "WarnBorder": "warn-border",
    "WarnText": "warn-text",
    "Bad": "bad",
    "BadSoft": "bad-soft",
    "BadBorder": "bad-border",
    "BadText": "bad-text",
    "Info": "info",
    "Highlight": "highlight",
}

# V2.2 Nocturne 快照；V3.0 修订：表面阶梯加宽（bg→panel→panel-2→panel-3 相邻级差 ≥1.09），
# faint 提亮一档以保住「Panel2 上 ≥4.5:1」契约。语义色与 bg/text/dim 不动。
DARK_EXPECTED = {
    "bg": "#0a0c0f",
    "panel": "#141a1e",
    "panel-2": "#1b2228",
    "panel-3": "#222b31",
    "hover": "#1e252b",
    "selected": "#26303a",
    "selected-strong": "#2c3740",
    "line": "#2c353b",
    "line-2": "#3d4757",
    "line-strong": "#606e68",
    "text": "#e9e3d7",
    "dim": "#a39d91",
    "faint": "#918b80",
    "accent": "#c98a5e",
    "accent-hover": "#d8a06f",
    "accent-soft": "#2b2118",
    "accent-border": "#6b4a35",
    "accent-text": "#f0d3b6",
    "on-accent": "#1a120b",
    "ok": "#7fa88f",
    "ok-soft": "#17231d",
    "ok-border": "#355345",
    "ok-text": "#bfdccb",
    "warn": "#d9b26a",
    "warn-soft": "#2a2417",
    "warn-border": "#5d4a24",
    "warn-text": "#f0d29a",
    "bad": "#d96c5f",
    "bad-soft": "#2e1b19",
    "bad-border": "#5a2f2c",
    "bad-text": "#f2b7b1",
    "info": "#8fb6b2",
    "highlight": "#2a241c",
}

# Daylight: warm paper, same roles. Panel3 flips role: raised -> recessed.
LIGHT_EXPECTED = {
    "bg": "#f2ede3",
    "panel": "#faf7f0",
    "panel-2": "#ffffff",
    "panel-3": "#e7e0d0",
    "hover": "#eae2d0",
    "selected": "#d8ccb5",
    "selected-strong": "#cbbda2",
    "line": "#c9bda7",
    "line-2": "#bfb39b",
    "line-strong": "#857966",
    "text": "#221e18",
    "dim": "#524a3c",
    "faint": "#6f6757",
    "accent": "#955226",
    "accent-hover": "#7b3f1b",
    "accent-soft": "#f6e8da",
    "accent-border": "#c8a283",
    "accent-text": "#7a4118",
    "on-accent": "#fff9f2",
    "ok": "#2e6a4c",
    "ok-soft": "#e4efe7",
    "ok-border": "#9cc0ab",
    "ok-text": "#1d573b",
    "warn": "#8a6212",
    "warn-soft": "#f7edd6",
    "warn-border": "#d8bc80",
    "warn-text": "#6a4a0b",
    "bad": "#a6392d",
    "bad-soft": "#f9e4e1",
    "bad-border": "#e0a79f",
    "bad-text": "#8b2a20",
    "info": "#2f6067",
    "highlight": "#f3e4b6",
}

# Retired blue-grey palette; a value from here means a page was not migrated.
LEGACY = {
    "#12151c",
    "#1a1f2a",
    "#171c25",
    "#202736",
    "#2b3342",
    "#d6dbe5",
    "#8b95a6",
    "#6b7484",
    "#5b9cf8",
    "#2f5c9e",
    "#37b26c",
    "#d8a13a",
    "#d8574f",
    "#5bc0de",
}


def css_blocks(text: str) -> dict[str, dict[str, str]]:
    blocks: dict[str, dict[str, str]] = {}
    for selector, body in CSS_BLOCK.findall(text):
        values = {f"--{name.strip()}": value.strip() for name, value in CSS_VAR.findall(body)}
        blocks["light" if "data-theme" in selector else "dark"] = values
    return blocks


def normalise(value: str) -> str:
    return value.strip().lower().lstrip("#")


def theme_dictionaries(text: str) -> dict[str, dict[str, str]]:
    return {
        name: {key: value for key, value in AXAML_BRUSH.findall(body)}
        for name, body in THEME_DICT.findall(text)
    }


class ThemeParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.web_blocks = css_blocks(TOKENS_CSS.read_text(encoding="utf-8"))
        cls.web = cls.web_blocks["dark"]
        cls.web_light = cls.web_blocks["light"]
        style = CANVAS.read_text(encoding="utf-8")
        start = style.index("<style>")
        end = style.index("</style>", start)
        cls.canvas_blocks = css_blocks(style[start:end])
        cls.axaml = AXAML.read_text(encoding="utf-8")

    # -- dark stays exactly where V2.2 left it -------------------------------

    def test_dark_palette_is_unchanged(self) -> None:
        for name, value in DARK_EXPECTED.items():
            self.assertIn(f"--{name}", self.web, f"--{name} disappeared from tokens.css")
            self.assertEqual(normalise(self.web[f"--{name}"]), normalise(value), f"--{name}")

    def test_light_palette_is_the_daylight_values(self) -> None:
        for name, value in LIGHT_EXPECTED.items():
            self.assertIn(f"--{name}", self.web_light, f"--{name} missing from the light block")
            self.assertEqual(
                normalise(self.web_light[f"--{name}"]), normalise(value), f"light --{name}"
            )

    def test_both_blocks_declare_the_same_color_keys(self) -> None:
        colour = {f"--{name}" for name in BRUSH_MAP.values()}
        self.assertEqual(
            {name for name in self.web if name in colour},
            {name for name in self.web_light if name in colour},
            "light block must mirror every dark colour",
        )
        self.assertEqual(len([name for name in self.web_light if name in colour]), len(BRUSH_MAP))

    # -- all three copies agree ---------------------------------------------

    def test_desktop_dictionaries_match_both_web_palettes(self) -> None:
        dictionaries = theme_dictionaries(self.axaml)
        self.assertEqual({"Dark", "Light"}, set(dictionaries), "both ThemeDictionaries are required")
        for variant, css in (("Dark", self.web), ("Light", self.web_light)):
            brushes = dictionaries[variant]
            self.assertEqual(len(brushes), len(BRUSH_MAP), f"{variant} brush set changed")
            for key, css_name in BRUSH_MAP.items():
                self.assertIn(key, brushes, f"{variant}: {key} brush is missing")
                self.assertIn(f"--{css_name}", css, f"--{css_name} is missing")
                self.assertEqual(
                    normalise(brushes[key]), normalise(css[f"--{css_name}"]),
                    f"{variant}: {key} != --{css_name}",
                )

    def test_desktop_dark_dictionary_did_not_move(self) -> None:
        dark = theme_dictionaries(self.axaml)["Dark"]
        for key, css_name in BRUSH_MAP.items():
            self.assertEqual(
                normalise(dark[key]), normalise(DARK_EXPECTED[css_name]), f"Dark {key} changed"
            )

    def test_canvas_copies_both_palettes(self) -> None:
        self.assertIn("light", self.canvas_blocks, "the canvas needs a light block")
        canvas = self.canvas_blocks["dark"]
        canvas_light = self.canvas_blocks["light"]
        colour_names = {f"--{name}" for name in BRUSH_MAP.values()}

        canvas_colours = {name: value for name, value in canvas.items() if name in colour_names}
        canvas_light_colours = {
            name: value for name, value in canvas_light.items() if name in colour_names
        }
        self.assertGreaterEqual(len(canvas_colours), 24)
        self.assertEqual(set(canvas_colours), set(canvas_light_colours))

        for name, value in canvas_colours.items():
            self.assertIn(name, self.web, f"canvas token --{name} is not in tokens.css")
            self.assertEqual(normalise(value), normalise(self.web[name]), f"--{name}")
        for name, value in canvas_light_colours.items():
            self.assertIn(name, self.web_light, f"canvas light token --{name} is not in tokens.css")
            self.assertEqual(normalise(value), normalise(self.web_light[name]), f"canvas light --{name}")

    # -- shared shape rules --------------------------------------------------

    def test_family_stacks_share_their_first_usable_face(self) -> None:
        fonts = dict(AXAML_FONT.findall(self.axaml))
        self.assertNotIn("UiFont", theme_dictionaries(self.axaml)["Dark"], "fonts stay outside dictionaries")
        pairs = {
            "UiFont": ("--font-ui", "Microsoft YaHei UI"),
            "DisplayFont": ("--font-serif", "Noto Serif SC"),
            "MonoFont": ("--font-mono", "Cascadia Mono"),
        }
        for axaml_key, (css_name, face) in pairs.items():
            self.assertIn(face, fonts[axaml_key])
            self.assertIn(face, self.web[css_name])

    def test_body_type_is_13px_on_both_surfaces(self) -> None:
        self.assertEqual(self.web["--fs-body"], "13px")
        self.assertIn('<Style Selector="Window">', self.axaml)
        window = re.search(r'<Style Selector="Window">(.*?)</Style>', self.axaml, re.S)
        self.assertIn('Property="FontSize" Value="13"', window.group(1))

    def test_radius_contract(self) -> None:
        panel = re.search(r'<Style Selector="Border\.panel">(.*?)</Style>', self.axaml, re.S)
        self.assertIn('Property="CornerRadius" Value="4"', panel.group(1))
        tooltip = re.search(r'<Style Selector="ToolTip">(.*?)</Style>', self.axaml, re.S)
        self.assertIn('Property="CornerRadius" Value="8"', tooltip.group(1))
        self.assertEqual(self.web["--radius"], "4px")
        self.assertEqual(self.web["--radius-lg"], "8px")
        self.assertNotIn("--radius", self.web_light, "geometry is theme-independent")

    def test_no_retired_palette_remains(self) -> None:
        for path in (TOKENS_CSS, AXAML, CANVAS):
            text = path.read_text(encoding="utf-8").lower()
            for legacy in sorted(LEGACY):
                self.assertNotIn(legacy, text, f"{path.name} still carries {legacy}")

    # -- the three copies are generated from one source ----------------------

    def test_generated_regions_are_up_to_date(self) -> None:
        """`design/tokens.dtcg.json` is the source; the copies are its output."""
        tools = str(ROOT / "tools")
        sys.path.insert(0, tools)
        try:
            import gen_tokens
        finally:
            sys.path.remove(tools)
        problems = gen_tokens.check()
        self.assertEqual(
            problems,
            [],
            "generated token regions drifted from design/tokens.dtcg.json — run "
            "`python tools/gen_tokens.py --write`",
        )


if __name__ == "__main__":
    unittest.main()
