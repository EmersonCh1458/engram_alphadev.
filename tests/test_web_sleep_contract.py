"""Pins the sleep workbench's decision state machine (§6 睡眠, §7 状态语义).

The bar has exactly five modes and one rule that matters most: pressing `a`/`d`
while anything is checked must open the batch confirmation instead of deciding a
single focused proposal. Both are invisible in unit tests (there is no DOM
harness), so they are pinned at the source level.
"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "engram" / "web"


def read_web(*parts: str) -> str:
    return WEB.joinpath(*parts).read_text(encoding="utf-8")


def function_body(text: str, name: str) -> str:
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


class SleepBarModeTest(unittest.TestCase):
    """single / batch / confirm / history / empty, in that precedence order."""

    def setUp(self) -> None:
        self.text = read_web("views", "sleep.js")
        self.mode = function_body(self.text, "modeOf")

    def test_all_five_modes_exist(self) -> None:
        for mode in ("confirm", "batch", "single", "history", "empty"):
            self.assertIn(f'"{mode}"', self.mode, f"mode {mode} is missing")

    def test_confirm_outranks_batch_and_single(self) -> None:
        confirm = self.mode.index('"confirm"')
        batch = self.mode.index('"batch"')
        single = self.mode.index('"single"')
        history = self.mode.index('"history"')
        empty = self.mode.index('"empty"')
        self.assertLess(confirm, batch, "a pending confirm must win over a selection")
        self.assertLess(batch, single, "a selection must win over single-item mode")
        # No focused proposal short-circuits to empty before the accept/history
        # split, which stays the last decision in the function.
        self.assertLess(empty, single)
        self.assertLess(single, history)

    def test_only_accepted_proposals_are_decidable(self) -> None:
        self.assertIn('proposal.status === "accepted" ? "single" : "history"', self.mode)

    def test_bar_is_frozen_while_deciding(self) -> None:
        paint_bar = function_body(self.text, "paintBar")
        self.assertIn("bar.dataset.mode = mode;", paint_bar)
        self.assertIn("确认前零写", paint_bar)
        self.assertIn("执行中", self.text)


class SleepDecisionGateTest(unittest.TestCase):
    """`a`/`d` open a confirmation; only 确认执行 writes, one id at a time."""

    def setUp(self) -> None:
        self.text = read_web("views", "sleep.js")

    def test_selection_wins_over_the_focused_row(self) -> None:
        self.assertIn(
            "const ids = state.selected.size ? [...state.selected] : (byId(state.focusId) ? [state.focusId] : []);",
            self.text,
        )
        self.assertIn("// With a selection, a/d must never slip a single decision past the batch:", self.text)

    def test_open_confirm_writes_nothing(self) -> None:
        body = function_body(self.text, "openConfirm")
        self.assertNotIn("api.post", body, "openConfirm must only record intent")
        self.assertIn("state.pending", body)

    def test_every_write_path_goes_through_the_bar(self) -> None:
        # The single-row buttons and the batch buttons share openConfirm.
        self.assertIn("onDecide: (approve) => openConfirm(state.selected.size ? [...state.selected] : [row.id], approve)", self.text)
        self.assertIn("approve.addEventListener(\"click\", () => openConfirm([...state.selected], true));", self.text)
        self.assertIn("approve.addEventListener(\"click\", () => openConfirm([proposal.id], true));", self.text)

    def test_confirmation_is_snapshotted_before_the_loop(self) -> None:
        body = function_body(self.text, "executePending")
        self.assertIn("const snapshot = pending.ids.slice();", body)
        self.assertIn("state.pending = null;", body)
        self.assertIn("for (const id of snapshot)", body)
        # One proposal, one POST: a batch endpoint could not report per-id.
        self.assertIn("await api.post(`/api/proposal/${id}/decide`", body)

    def test_partial_failure_is_reported_per_row(self) -> None:
        body = function_body(self.text, "executePending")
        self.assertIn("state.errors.set(id, error.message)", body)
        self.assertIn("state.selected = new Set(snapshot.filter((id) => state.errors.has(id)));", body)
        # Row-level banner, not a toast (§7: toasts report that an action ran).
        self.assertIn('class: "prop-error"', self.text)
        self.assertIn("已逐条标在行内", body)
        self.assertNotIn("toast(", body, "a per-item failure must not collapse into one toast")

    def test_history_rows_show_who_decided_and_when(self) -> None:
        # Decided rows are the audit trail; the fields must be in the row, not
        # only in the detail pane a collapsed list never opens.
        body = function_body(self.text, "paintList")
        self.assertIn("proposal.decided_by", body)
        self.assertIn("proposal.decided_at", body)
        self.assertIn("历史 · 只读", self.text)


if __name__ == "__main__":
    unittest.main()
