"""Keeps `--faint` decorative.

DESIGN §2 allows TextFaint for rules, dots, separators and placeholders only —
never for copy a reader has to parse, because it sits below the contrast floor
on Panel and Panel3. The desktop app is covered by `test_visual_floor`; this
test covers the web console, where the brush is a CSS custom property and a
`color: var(--faint)` is the actual defect to catch.

Whitelisted selectors are decoration: separators, dots, the search hint glyph,
placeholder text and the disclosure arrow. Adding a name here is a design
decision, not a test fix. A failure names the offending `path:line`, because the
defect is always one declaration, not a whole file.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "engram" / "web"

# Purely decorative uses, confirmed by reading each rule.
DECORATION = {
    ".crumbs .sep",
    ".statusline .dot",
    ".input::placeholder",
    ".toolbar .search::before",
    "details.advanced > summary::before",
}

# Any declaration that paints text or a glyph with the faint brush.
TEXT_PAINT = re.compile(r"(?:^|;)\s*(?:color|fill|stroke)\s*:\s*var\(--faint\)")
RULE = re.compile(r"\{([^{}]*)\}")
COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)


def css_files() -> list[Path]:
    return sorted(WEB.rglob("*.css"))


def strip_comments(text: str) -> str:
    """Blank comments without moving a single line, so reports point at source."""
    return COMMENT.sub(lambda match: "\n" * match.group(0).count("\n"), text)


def selector_before(text: str, position: int) -> str:
    """Selector of the rule whose body starts at `position` (innermost first)."""
    cursor = position - 1
    while cursor >= 0 and text[cursor] not in "{}":
        cursor -= 1
    return text[cursor + 1 : position].strip()


def offenders_in(path: Path) -> list[tuple[str, int]]:
    raw = strip_comments(path.read_text(encoding="utf-8"))
    found: list[tuple[str, int]] = []
    for match in RULE.finditer(raw):
        body = match.group(1)
        if not TEXT_PAINT.search(body):
            continue
        selector = selector_before(raw, match.start())
        if selector in DECORATION:
            continue
        line = raw.count("\n", 0, match.start()) + 1
        found.append((f"{path.relative_to(ROOT)}:{line}", selector or "<no selector>"))
    return found


class FaintUsageTest(unittest.TestCase):
    def test_faint_is_defined_as_a_token(self) -> None:
        tokens = (WEB / "css" / "tokens.css").read_text(encoding="utf-8")
        self.assertIn("--faint:", tokens)

    def test_faint_never_paints_text(self) -> None:
        offenders = [f"{where} ({selector})" for path in css_files() for where, selector in offenders_in(path)]
        self.assertEqual(
            offenders,
            [],
            "functional text must use --dim, not --faint; offending rules:\n" + "\n".join(offenders),
        )

    def test_whitelist_stays_small(self) -> None:
        # A growing list is how a guard rots into a rubber stamp.
        self.assertLessEqual(len(DECORATION), 6, f"decoration allow-list grew: {sorted(DECORATION)}")

    def test_whitelist_entries_are_still_used(self) -> None:
        # A stale entry would silently license the next functional use.
        used: set[str] = set()
        for path in css_files():
            raw = strip_comments(path.read_text(encoding="utf-8"))
            for match in RULE.finditer(raw):
                if TEXT_PAINT.search(match.group(1)):
                    used.add(selector_before(raw, match.start()))
        self.assertEqual(DECORATION - used, set(), "whitelisted decoration no longer uses --faint")

    def test_faint_class_aliases_the_dim_brush(self) -> None:
        # Views may write class "faint"; the class must resolve to --dim so the
        # name never smuggles sub-floor copy past this guard.
        css = strip_comments((WEB / "css" / "app.css").read_text(encoding="utf-8"))
        start = css.index(".faint {")
        body = css[start : css.index("}", start)]
        self.assertIn("var(--dim)", body)
        self.assertNotIn("var(--faint)", body)

    def test_views_do_not_inline_the_brush(self) -> None:
        for path in sorted(WEB.rglob("*.js")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn(
                "var(--faint)",
                text,
                f"{path.relative_to(ROOT)}: paint through a class, not an inline token",
            )


if __name__ == "__main__":
    unittest.main()
