"""Generate the web sprite and the Avalonia icon geometries from one source set.

Single source of truth: `design/icons/lucide/*.svg` (the upstream Lucide files,
unmodified, ISC licensed — see `design/icons/lucide/SOURCES.md`). This tool
renders:

    engram/web/icons/sprite.svg    <symbol id="i-name"> for <use href="...#i-name">
    app/Styles/Icons.axaml         <StreamGeometry x:Key="Icon.Name"> for Path

Why a generator instead of two hand-maintained sets: the web needs `<symbol>`
markup, the desktop needs path mini-language. Both encode the same shapes, so
a hand edit in one place is a guaranteed drift. `tests/test_icons.py` fails when
the two products disagree with the sources or with each other.

The desktop geometry is emitted as absolute move/line/curve/arc commands with
explicit separators: Lucide source paths lean on SVG shorthand (`m21 21-4.34-4.34`)
that Avalonia's parser is stricter about, so the conversion is done here once
rather than trusting both parsers to agree.

Usage:
    python tools/gen_icons.py --write    rewrite both products
    python tools/gen_icons.py --check    exit 1 and list drift (CI + tests)

Standard library only, no network: the SVGs are committed.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "design" / "icons" / "lucide"
SPRITE = ROOT / "engram" / "web" / "icons" / "sprite.svg"
AXAML = ROOT / "app" / "Styles" / "Icons.axaml"

BEGIN = "BEGIN GENERATED TOKENS:"
END = "END GENERATED TOKENS:"
REGION = re.compile(r"(?:BEGIN|END) GENERATED TOKENS:([A-Za-z0-9:_-]+)")

REGIONS = {"web-sprite": ("engram/web/icons/sprite.svg", "  "), "axaml-icons": ("app/Styles/Icons.axaml", "  ")}

SVG_ATTR = re.compile(r'([a-z-]+)="([^"]*)"')
TAG = re.compile(r"<([a-z]+)((?:\s+[a-z-]+=\"[^\"]*\")*)\s*/>")
COMMAND = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]")
NUMBER = re.compile(r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")

ARG_COUNT = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def fmt(number: float) -> str:
    text = f"{number:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def absolute_path(data: str) -> list[str]:
    """Rewrite an SVG path as absolute commands with explicit separators.

    Implicit repetition (`M5 12h14`, `l1 1 2 2`) is expanded, relative
    coordinates are resolved against the current point, and `H`/`V` become `L`,
    so only M/L/C/S/Q/T/A/Z survive — the subset Avalonia reads without
    ambiguity.
    """
    tokens = COMMAND.findall(data)
    chunks = COMMAND.split(data)
    out: list[str] = []
    x = y = 0.0
    start_x = start_y = 0.0
    for index, command in enumerate(tokens):
        numbers = [float(value) for value in NUMBER.findall(chunks[index + 1])]
        upper = command.upper()
        relative = command != upper
        step = ARG_COUNT[upper]
        if step == 0:
            out.append("Z")
            x, y = start_x, start_y
            continue
        if len(numbers) % step:
            raise SystemExit(f"gen_icons: malformed path command {command!r} in {data!r}")
        for offset in range(0, len(numbers), step):
            args = numbers[offset : offset + step]
            if upper == "H":
                target_x = x + args[0] if relative else args[0]
                out.append(f"L {fmt(target_x)},{fmt(y)}")
                x = target_x
                continue
            if upper == "V":
                target_y = y + args[0] if relative else args[0]
                out.append(f"L {fmt(x)},{fmt(target_y)}")
                y = target_y
                continue
            if upper == "M":
                # A repeated pair after moveto is an implicit lineto, not another move.
                target_x = x + args[0] if relative else args[0]
                target_y = y + args[1] if relative else args[1]
                out.append(f"{'M' if offset == 0 else 'L'} {fmt(target_x)},{fmt(target_y)}")
                x, y = target_x, target_y
                if offset == 0:
                    start_x, start_y = x, y
                continue
            if upper == "A":
                # Only the endpoint is a coordinate pair; the rest are radii/flags.
                end_x = x + args[5] if relative else args[5]
                end_y = y + args[6] if relative else args[6]
                out.append(
                    f"A {fmt(args[0])},{fmt(args[1])} {fmt(args[2])} "
                    f"{int(args[3])} {int(args[4])} {fmt(end_x)},{fmt(end_y)}"
                )
                x, y = end_x, end_y
                continue
            points = list(args)
            for pair in range(0, len(points), 2):
                if relative:
                    points[pair] += x
                    points[pair + 1] += y
            if upper in ("L", "T"):
                out.append(f"{upper} {fmt(points[0])},{fmt(points[1])}")
                x, y = points[0], points[1]
            elif upper == "C":
                out.append(
                    "C " + " ".join(f"{fmt(points[i])},{fmt(points[i + 1])}" for i in (0, 2, 4))
                )
                x, y = points[4], points[5]
            elif upper == "S":
                out.append("S " + " ".join(f"{fmt(points[i])},{fmt(points[i + 1])}" for i in (0, 2)))
                x, y = points[2], points[3]
            elif upper == "Q":
                out.append("Q " + " ".join(f"{fmt(points[i])},{fmt(points[i + 1])}" for i in (0, 2)))
                x, y = points[2], points[3]
            else:  # pragma: no cover - ARG_COUNT keeps this unreachable
                raise SystemExit(f"gen_icons: unhandled command {command!r}")
    return out


def circle_path(cx: float, cy: float, r: float) -> list[str]:
    left, right = cx - r, cx + r
    arc = f"A {fmt(r)},{fmt(r)} 0 1 0"
    return [
        f"M {fmt(left)},{fmt(cy)}",
        f"{arc} {fmt(right)},{fmt(cy)}",
        f"{arc} {fmt(left)},{fmt(cy)}",
    ]


def rect_path(x: float, y: float, width: float, height: float, rx: float, ry: float) -> list[str]:
    """A `<rect>` as explicit corners.

    Lucide's rounded rects (the dashboard tiles, the CPU body) are the reason
    this exists: the desktop has no `<rect>` primitive, only path data, and the
    radii have to survive as quarter arcs rather than as a smaller square.
    """
    right, bottom = x + width, y + height
    if rx <= 0 or ry <= 0:
        return [
            f"M {fmt(x)},{fmt(y)}",
            f"L {fmt(right)},{fmt(y)}",
            f"L {fmt(right)},{fmt(bottom)}",
            f"L {fmt(x)},{fmt(bottom)}",
            "Z",
        ]
    rx, ry = min(rx, width / 2), min(ry, height / 2)
    arc = f"A {fmt(rx)},{fmt(ry)} 0 0 1"
    return [
        f"M {fmt(x + rx)},{fmt(y)}",
        f"L {fmt(right - rx)},{fmt(y)}",
        f"{arc} {fmt(right)},{fmt(y + ry)}",
        f"L {fmt(right)},{fmt(bottom - ry)}",
        f"{arc} {fmt(right - rx)},{fmt(bottom)}",
        f"L {fmt(x + rx)},{fmt(bottom)}",
        f"{arc} {fmt(x)},{fmt(bottom - ry)}",
        f"L {fmt(x)},{fmt(y + ry)}",
        f"{arc} {fmt(x + rx)},{fmt(y)}",
        "Z",
    ]


def read_icon(path: Path) -> tuple[str, list[str], str]:
    text = path.read_text(encoding="utf-8")
    view_box = SVG_ATTR.search(text)
    if not view_box:
        raise SystemExit(f"gen_icons: {path.name} has no attributes")
    view_box = re.search(r'viewBox="([^"]+)"', text)
    if not view_box:
        raise SystemExit(f"gen_icons: {path.name} has no viewBox")
    children: list[str] = []
    geometry: list[str] = []
    for tag, attributes in TAG.findall(text):
        attrs = dict(SVG_ATTR.findall(attributes))
        if tag == "path":
            children.append(f'<path d="{attrs["d"]}" />')
            geometry.extend(absolute_path(attrs["d"]))
        elif tag == "circle":
            cx, cy, r = (float(attrs["cx"]), float(attrs["cy"]), float(attrs["r"]))
            children.append(
                f'<circle cx="{attrs["cx"]}" cy="{attrs["cy"]}" r="{attrs["r"]}" />'
            )
            geometry.extend(circle_path(cx, cy, r))
        elif tag == "rect":
            x, y = float(attrs["x"]), float(attrs["y"])
            width, height = float(attrs["width"]), float(attrs["height"])
            rx = float(attrs.get("rx", 0))
            ry = float(attrs.get("ry", rx))
            rect_attrs = "".join(
                f' {key}="{attrs[key]}"' for key in ("x", "y", "width", "height", "rx", "ry") if key in attrs
            )
            children.append(f"<rect{rect_attrs} />")
            geometry.extend(rect_path(x, y, width, height, rx, ry))
        elif tag in ("line", "polyline", "polygon", "ellipse"):
            raise SystemExit(
                f"gen_icons: {path.name} uses <{tag}>, which gen_icons does not convert yet"
            )
        elif tag != "svg":
            raise SystemExit(f"gen_icons: {path.name} uses unexpected <{tag}>")
    if not geometry:
        raise SystemExit(f"gen_icons: {path.name} produced no geometry")
    return view_box.group(1), children, " ".join(geometry)


def pascal(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("-"))


def icons() -> list[tuple[str, str, list[str], str]]:
    files = sorted(SOURCE_DIR.glob("*.svg"))
    if not files:
        raise SystemExit(f"gen_icons: no SVGs under {SOURCE_DIR}")
    return [(path.stem, *read_icon(path)) for path in files]


def sprite_body() -> list[str]:
    lines: list[str] = []
    for name, view_box, children, _ in icons():
        lines.append(
            f'<symbol id="i-{name}" viewBox="{view_box}" fill="none" stroke="currentColor" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        )
        lines.extend(f"  {child}" for child in children)
        lines.append("</symbol>")
    return lines


def axaml_body() -> list[str]:
    return [
        f'<StreamGeometry x:Key="Icon.{pascal(name)}">{geometry}</StreamGeometry>'
        for name, _, _, geometry in icons()
    ]


BUILDERS = {"web-sprite": sprite_body, "axaml-icons": axaml_body}


def splice(text: str, region: str, body: list[str], extra_indent: str) -> str:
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
            f"gen_icons: missing markers for region {region!r} in {REGIONS[region][0]} — add "
            f"{BEGIN}{region} / {END}{region} by hand around the generated lines"
        )
    marker_indent = lines[begin][: len(lines[begin]) - len(lines[begin].lstrip())]
    indent = marker_indent + extra_indent
    generated = [indent + line if line else "" for line in body]
    return "\n".join([*lines[: begin + 1], *generated, *lines[end:]])


def build() -> dict[str, str]:
    bodies = {region: BUILDERS[region]() for region in REGIONS}
    products: dict[str, str] = {}
    for region, (path, extra_indent) in REGIONS.items():
        original = products.get(path) or (ROOT / path).read_text(encoding="utf-8")
        products[path] = splice(original, region, bodies[region], extra_indent)
    return products


def check() -> list[str]:
    try:
        products = build()
    except SystemExit as error:
        return [str(error)]
    problems = []
    for path, rendered in products.items():
        if (ROOT / path).read_text(encoding="utf-8") != rendered:
            problems.append(f"{path}: generated icon region is out of date")
    return problems


def write() -> list[str]:
    touched = []
    for path, rendered in build().items():
        target = ROOT / path
        if target.read_text(encoding="utf-8") != rendered:
            target.write_text(rendered, encoding="utf-8", newline="")
            touched.append(path)
    return touched


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true", help="rewrite both products")
    group.add_argument("--check", action="store_true", help="report drift, exit 1 if any")
    args = parser.parse_args(argv)

    if args.write:
        touched = write()
        print("\n".join(f"wrote {path}" for path in touched) if touched else "no drift")
        return 0

    problems = check()
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print("run `python tools/gen_icons.py --write`", file=sys.stderr)
        return 1
    print("icons in sync")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
