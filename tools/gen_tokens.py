"""Generate the three design-token copies and the DESIGN.md table.

Single source of truth: `design/tokens.dtcg.json` (W3C Design Tokens format,
colors in two themes plus geometry/motion registration). This tool renders:

    engram/web/css/tokens.css     the web console
    app/Styles/Tokens.axaml       the desktop app
    p3b/canvas/index.html         the flow canvas
    DESIGN.md                     section 2 reference table

Every product keeps hand-written prose and structure; only the body between the
`BEGIN GENERATED TOKENS:<region>` / `END GENERATED TOKENS:<region>` markers is
owned by this tool. Missing markers are an error, never a silent insert: the
marker lines are placed by hand once, and reviewers can see exactly which lines
are generated.

Usage:
    python tools/gen_tokens.py --write    rewrite every region
    python tools/gen_tokens.py --check    exit 1 and list drift (CI + tests)

`check()` is importable: `tests/test_theme_parity.py` calls it so an out-of-date
copy fails the suite instead of drifting quietly.

Standard library only, no third-party dependencies, no network.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "design" / "tokens.dtcg.json"

BEGIN = "BEGIN GENERATED TOKENS:"
END = "END GENERATED TOKENS:"
REGION = re.compile(r"(?:BEGIN|END) GENERATED TOKENS:([A-Za-z0-9:_-]+)")

# region -> (product path, extra indent applied to every emitted line)
REGIONS: dict[str, tuple[str, str]] = {
    "css-dark": ("engram/web/css/tokens.css", ""),
    "css-light": ("engram/web/css/tokens.css", ""),
    "axaml-dark": ("app/Styles/Tokens.axaml", ""),
    "axaml-light": ("app/Styles/Tokens.axaml", ""),
    "axaml-fonts": ("app/Styles/Tokens.axaml", ""),
    "canvas-dark": ("p3b/canvas/index.html", ""),
    "canvas-light": ("p3b/canvas/index.html", ""),
    "design": ("DESIGN.md", ""),
}

FONT_TOKENS = ("font-ui", "font-serif", "font-mono")
DESIGN_GAP = 24  # column where the DESIGN.md description starts
DESIGN_KEY_WIDTH = 13  # key column before the single separating space


def load() -> dict:
    return json.loads(SOURCE.read_text(encoding="utf-8"))


class Tokens:
    """Flattened view over the DTCG document."""

    def __init__(self, doc: dict) -> None:
        self.doc = doc
        self.colors: dict[str, dict] = {}
        self.by_axaml: dict[str, str] = {}
        themes = doc["color"]["themes"]
        for name, token in themes["dark"].items():
            if name.startswith("$"):
                continue
            self.colors[name] = {
                "dark": token["$value"],
                "light": themes["light"][name]["$value"],
                "axaml": token["$extensions"]["engram"]["axamlKey"],
                "description": token.get("$description", ""),
            }
            self.by_axaml[self.colors[name]["axaml"]] = name
        self.geometry: dict[str, dict] = {}
        for group in ("radius", "space", "fontFamily", "fontSize", "lineHeight", "zIndex"):
            for name, token in doc[group].items():
                if name.startswith("$"):
                    continue
                self.geometry[name] = token
        self.orders: dict[str, list[list[str]]] = doc["$extensions"]["engram"]["orders"]

    def color_or_geometry(self, name: str, theme: str, target: str) -> str:
        if name in self.colors:
            value = self.colors[name][theme]
            return value.upper() if target == "axaml" else value
        token = self.geometry[name]
        extension = token["$extensions"]["engram"]
        if "cssValue" in extension:
            if target == "axaml":
                return extension["axamlValue"]
            return extension["cssValue"]
        return str(token["$value"])

    def axaml_brush(self, axaml_key: str, theme: str) -> str:
        name = self.by_axaml[axaml_key]
        return self.colors[name][theme]

    def design_row(self, axaml_key: str) -> str:
        name = self.by_axaml[axaml_key]
        colour = self.colors[name]
        head = f"{axaml_key:<{DESIGN_KEY_WIDTH}} {colour['dark'].upper()}"
        return (head.ljust(DESIGN_GAP) + colour["description"]).rstrip()


def css_body(tokens: Tokens, theme: str) -> list[str]:
    lines: list[str] = []
    for index, group in enumerate(tokens.orders[f"css-{theme}"]):
        if index:
            lines.append("")
        for name in group:
            lines.append(f"--{name}: {tokens.color_or_geometry(name, theme, 'css')};")
    return lines


def canvas_body(tokens: Tokens, theme: str) -> list[str]:
    return [
        f"--{name}: {tokens.color_or_geometry(name, theme, 'canvas')};"
        for group in tokens.orders[f"canvas-{theme}"]
        for name in group
    ]


def axaml_body(tokens: Tokens, theme: str) -> list[str]:
    return [
        f'<SolidColorBrush x:Key="{key}" Color="{tokens.axaml_brush(key, theme).upper()}" />'
        for group in tokens.orders[f"axaml-{theme}"]
        for key in group
    ]


def axaml_fonts_body(tokens: Tokens) -> list[str]:
    lines = []
    for name in FONT_TOKENS:
        extension = tokens.geometry[name]["$extensions"]["engram"]
        lines.append(f'<FontFamily x:Key="{extension["axamlKey"]}">{extension["axamlValue"]}</FontFamily>')
    return lines


def design_body(tokens: Tokens) -> list[str]:
    rows = [tokens.design_row(key) for group in tokens.orders["design"] for key in group]
    return ["```", *rows, "```"]


BUILDERS = {
    "css-dark": lambda tokens: css_body(tokens, "dark"),
    "css-light": lambda tokens: css_body(tokens, "light"),
    "canvas-dark": lambda tokens: canvas_body(tokens, "dark"),
    "canvas-light": lambda tokens: canvas_body(tokens, "light"),
    "axaml-dark": lambda tokens: axaml_body(tokens, "dark"),
    "axaml-light": lambda tokens: axaml_body(tokens, "light"),
    "axaml-fonts": axaml_fonts_body,
    "design": design_body,
}


def splice(text: str, region: str, body: list[str], extra_indent: str) -> str:
    """Replace the lines strictly between this region's markers."""
    lines = text.split("\n")
    begin = end = -1
    for index, line in enumerate(lines):
        match = REGION.search(line)
        if not match or match.group(1) != region:
            continue
        if BEGIN in line:
            begin = index
        else:
            end = index
            break
    if begin < 0 or end < 0:
        raise SystemExit(
            f"gen_tokens: missing markers for region {region!r} — add "
            f"{BEGIN}{region} / {END}{region} by hand around the generated lines"
        )
    marker_indent = lines[begin][: len(lines[begin]) - len(lines[begin].lstrip())]
    indent = marker_indent + extra_indent
    generated = [indent + line if line else "" for line in body]
    return "\n".join([*lines[: begin + 1], *generated, *lines[end:]])


def build() -> dict[str, str]:
    tokens = Tokens(load())
    by_path: dict[str, list[tuple[str, list[str], str]]] = {}
    for region, (path, extra_indent) in REGIONS.items():
        by_path.setdefault(path, []).append((region, BUILDERS[region](tokens), extra_indent))
    products: dict[str, str] = {}
    for path, regions in by_path.items():
        original = (ROOT / path).read_text(encoding="utf-8")
        text = original
        for region, body, extra_indent in regions:
            text = splice(text, region, body, extra_indent)
        products[path] = text
    return products


def check() -> list[str]:
    """Return one message per drifting product (empty list means clean)."""
    try:
        products = build()
    except SystemExit as error:  # missing markers: drift by definition
        return [str(error)]
    problems = []
    for path, rendered in products.items():
        current = (ROOT / path).read_text(encoding="utf-8")
        if current == rendered:
            continue
        problems.append(f"{path}: generated token region is out of date")
    return problems


def write() -> list[str]:
    touched = []
    for path, rendered in build().items():
        target = ROOT / path
        current = target.read_text(encoding="utf-8")
        if current == rendered:
            continue
        target.write_text(rendered, encoding="utf-8", newline="")
        touched.append(path)
    return touched


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true", help="rewrite every generated region")
    group.add_argument("--check", action="store_true", help="report drift, exit 1 if any")
    args = parser.parse_args(argv)

    if args.write:
        touched = write()
        if touched:
            for path in touched:
                print(f"wrote {path}")
        else:
            print("no drift")
        return 0

    problems = check()
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print("run `python tools/gen_tokens.py --write`", file=sys.stderr)
        return 1
    print("tokens in sync")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
