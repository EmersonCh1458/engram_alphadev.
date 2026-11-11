"""Pins the per-page §6 contracts of the console's plain-ESM views.

Nothing here is rendered in CI, so a dropped Night Report column, an un-capped
pending list, or a spine that quietly lost its virtualisation would only show
up on a human's screen. These are structural source assertions on purpose: they
pin the shape of the page, not the styling of it.
"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "engram" / "web"


def read_web(*parts: str) -> str:
    return WEB.joinpath(*parts).read_text(encoding="utf-8")


def function_body(text: str, name: str) -> str:
    """Return the source of one function, from `function name(` to its `}`."""
    marker = f"function {name}("
    start = text.find(marker)
    if start < 0:
        raise AssertionError(f"{name}() is not defined")
    opening = text.find("{", text.find(")", start))
    depth = 0
    for position in range(opening, len(text)):
        char = text[position]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[opening : position + 1]
    raise AssertionError(f"{name}() is not closed")


class OverviewContractTest(unittest.TestCase):
    """§6 总览: left column is 待裁决(≤3) + 最近编年, right column is the report."""

    def test_pending_list_is_capped_at_three(self) -> None:
        text = read_web("views", "overview.js")
        self.assertIn("const PENDING_LIMIT = 3;", text)
        self.assertIn("pending.slice(0, PENDING_LIMIT)", function_body(text, "paint"))
        # The old cap of eight was the defect.
        self.assertNotIn("pending.slice(0, 8)", text)
        self.assertNotIn("PENDING_LIMIT = 8", text)

    def test_composition_bars_and_last_job_table_are_gone(self) -> None:
        text = read_web("views", "overview.js")
        self.assertNotIn("bars(", text, "构成条 was removed from the overview (§6)")
        self.assertNotIn("jobRows(", text, "上次睡眠 job 表 was removed from the overview (§6)")

    def test_right_column_shows_night_report_columns(self) -> None:
        night = function_body(read_web("views", "overview.js"), "nightSection")
        for column in ("连上了什么", "注意到了什么", "还没解决"):
            self.assertIn(column, night)
        # "0 edges written" is a product fact, printed once and not derived.
        self.assertIn("0 edges written", night)

    def test_right_column_shows_library_counts(self) -> None:
        library = function_body(read_web("views", "overview.js"), "librarySection")
        self.assertIn("按类型", library)
        self.assertIn("按状态", library)

    def test_rows_use_the_two_line_template(self) -> None:
        text = read_web("views", "overview.js")
        row = function_body(text, "twoLineRow")
        for literal in ("row-item--two", "row-head", "row-meta", 'role: "button"', 'tabindex: "0"'):
            self.assertIn(literal, row)
        self.assertIn('event.key !== "Enter"', row)


class MemoryContractTest(unittest.TestCase):
    """§6 记忆: 38px virtual list, Trace Map, raw JSON, Enter on first evidence."""

    def test_spine_is_virtualised_at_38px(self) -> None:
        text = read_web("views", "memory.js")
        self.assertIn("const ROW_H = 38;", text)
        self.assertIn("const PAGE = 40;", text, "PAGE stays the fetch unit")
        self.assertIn("const pageCache = new Map();", text)
        self.assertIn("spine-spacer", text)
        self.assertIn("translateY(${index * ROW_H}px)", text)
        # A fixed pool: the DOM node count does not grow with the dataset.
        self.assertIn("const POOL = 60;", text)
        self.assertIn("const OVERSCAN = 8;", text)

    def test_spacer_height_is_derived_from_the_total(self) -> None:
        # The spacer is what makes the scrollbar honest: it must be
        # `total * ROW_H`, not the number of nodes actually mounted.
        text = read_web("views", "memory.js")
        self.assertIn("if (spacer) spacer.style.height = `${total * ROW_H}px`;", text)
        self.assertIn("spacer.style.height = `${total * ROW_H}px`;", text)

    def test_spine_uses_grid_semantics(self) -> None:
        spine = function_body(read_web("views", "memory.js"), "buildSpine")
        self.assertIn('role: "grid"', spine)
        self.assertIn("aria-rowcount", spine)
        self.assertIn("aria-rowindex", read_web("views", "memory.js"))
        # Per-row index, not only the container count.
        self.assertIn('slot.row.setAttribute("aria-rowindex", String(index + 1));', read_web("views", "memory.js"))
        # Roving tabindex: exactly one mounted row is tabbable at a time.
        self.assertIn("slot.row.tabIndex = index === cursor ? 0 : -1;", read_web("views", "memory.js"))

    def test_trace_map_rings_and_empty_copy(self) -> None:
        trace = function_body(read_web("views", "memory.js"), "traceSection")
        self.assertIn("Trace Map", trace)
        self.assertIn("const height = 218;", trace)
        self.assertIn("0.30", trace, "evidence ring radius")
        self.assertIn("0.44", trace, "peer ring radius")
        self.assertIn("trace-edge--evidence", trace)
        self.assertIn("trace-edge--peer", trace)
        self.assertIn("0 stored connections", trace)

    def test_inspector_offers_raw_json_and_enter(self) -> None:
        text = read_web("views", "memory.js")
        self.assertIn('"advanced raw-json"', text)
        self.assertIn("原始 JSON", text)
        self.assertIn("Enter 打开首条", text)
        # The hint is backed by a real handler: Enter in the inspector opens
        # the first evidence, not just prints a promise.
        self.assertIn('detailPane.addEventListener("keydown"', text)
        self.assertIn("const first = (detailCache?.detail?.evidence || [])[0];", text)


class SleepContractTest(unittest.TestCase):
    """§6 睡眠: filters, multi-select, one bottom bar, frozen confirm, per-item POST."""

    def test_filters_cover_kind_draft_and_risk(self) -> None:
        text = read_web("views", "sleep.js")
        for literal in (
            '"按类型筛选"',
            '"按风险筛选"',
            '"按来源 run 筛选"',
            '"仅 DRAFT"',
            '"排除 DRAFT"',
            '"证据哈希变更"',
            '"复核未过"',
            '"低置信"',
            '"无证据"',
            "默认风险降序",
        ):
            self.assertIn(literal, text)

    def test_rows_are_multi_selectable(self) -> None:
        text = read_web("views", "sleep.js")
        self.assertIn('class: "prop-checkbox"', text)
        self.assertIn('"prop-check"', text)
        self.assertIn("toggleAt(", text)
        self.assertIn("selectAllFiltered()", text)
        self.assertIn("含未加载的", text)

    def test_one_bottom_bar_spans_both_columns(self) -> None:
        text = read_web("views", "sleep.js")
        self.assertIn('class: "sleep-bar"', text)
        self.assertIn('"data-mode": "empty"', text)
        css = read_web("css", "app.css")
        # Grid row placement, not position:fixed: a fixed bar would cover focus.
        self.assertIn(".sleep-bar", css)
        self.assertNotIn(".sleep-bar { position: fixed", css)
        self.assertIn(".sleep-work", css)
        # The bar is the third row of the work grid, after the report and main.
        self.assertIn("grid-template-rows: auto minmax(0, 1fr) auto;", css)
        self.assertLess(text.index("work.appendChild(main)"), text.index("work.appendChild(bar)"))

    def test_night_report_is_a_three_column_band(self) -> None:
        text = read_web("views", "sleep.js")
        band = function_body(text, "nightBand")
        for literal in (
            '"night-band"',
            '"night-col"',
            '"Night Report"',
            "连上了什么",
            "注意到了什么",
            "还没解决",
        ):
            self.assertIn(literal, band)
        css = read_web("css", "app.css")
        # V3.0 修订（计划 §8 已声明）：三列不再是常量，而是按所在列的宽度决定。
        # 总览里这个 band 落在约 500px 的侧栏列中，三列会把每句压成两三个字。
        self.assertIn(".night { display: grid; grid-template-columns: 1fr;", css)
        self.assertIn("@container (min-width: 560px)", css)
        self.assertIn(".night { grid-template-columns: repeat(3, minmax(0, 1fr)); }", css)

    def test_confirm_freezes_selection_and_filters(self) -> None:
        text = read_web("views", "sleep.js")
        self.assertIn("function openConfirm(", text)
        self.assertIn("确认前零写", text)
        # Filter changes are ignored while a confirmation or batch is in flight.
        self.assertIn("if (deciding()) return;", text)

    def test_decisions_post_one_proposal_at_a_time(self) -> None:
        text = read_web("views", "sleep.js")
        self.assertIn("const decidingIds = new Set();", text)
        self.assertNotIn("let deciding = false;", text)
        body = function_body(text, "executePending")
        self.assertIn("for (const id of snapshot)", body)
        self.assertIn("await api.post(`/api/proposal/${id}/decide`", body)
        self.assertIn("state.errors.set(id, error.message)", body)


class PersonaContractTest(unittest.TestCase):
    """§6 人格: 保存 is the only copper primary action on the screen.

    Copper is the interaction colour, and one filled copper button per screen is
    the budget; a second primary turns every choice into a coin flip. 启用/写入
    must stay secondary so save remains the single unambiguous commitment.
    """

    def test_save_is_the_only_primary_action(self) -> None:
        text = read_web("views", "persona.js")
        primaries = [line for line in text.splitlines() if "btn--primary" in line]
        self.assertEqual(len(primaries), 1, f"expected one primary action, got {primaries}")
        self.assertIn("保存", primaries[0], "the sole primary must be 保存")

    def test_primary_button_is_the_copper_accent(self) -> None:
        css = read_web("css", "app.css")
        start = css.index(".btn--primary {")
        body = css[start : css.index("}", start)]
        self.assertIn("var(--accent)", body)
        self.assertIn("var(--on-accent)", body)


if __name__ == "__main__":
    unittest.main()
