# ADR 0004 — V3 design system: surface ladder, type ladder, motion budget

- **Status**: Accepted (2026-11-10)
- **Supersedes**: the V2.2 Nocturne surface values and the "every transition is 120–200ms, one cubic curve" rule from ADR 0002 / DESIGN §8. Colour *semantics* (which token means what) and every non-surface value are unchanged.
- **Context**: V2.4 shipped the engineering refactor — single token source (ADR 0003), Lucide subset, component extraction, view-model splits — but the visual language was untouched, and an honest review found the failure modes that come from six decisions made a few pixels too early: five surfaces between `#0a0c0f` and `#1a2024` whose steps were invisible in use, a type ladder that jumped from a 28px serif page title straight to 12/13px body, one copper accent doing navigation, primary action, selection, focus and status-chip work at once, and a motion table with no signature moment because everything sat in the same 120–200ms band. The V2.4 screenshots made two of these measurable rather than arguable: in the desktop overview the 资料库 block printed `4 / 4 / 2 / 1` and `9 / 2` with no group labels, so the numbers could not be read; and the same page's 最近编年 rows sized themselves to content, so the host and status columns were ragged.

## Decision

1. **Depth comes from a measured surface ladder, not from shadows.** Eight dark values move, and only those eight: `panel #141a1e`, `panel-2 #1b2228`, `panel-3 #222b31`, `hover #1e252b`, `selected #26303a`, `selected-strong #2c3740`, `line #2c353b`, `faint #918b80`. `bg`, `text`, `dim`, `accent`, every semantic colour and every light-theme value stay exactly as V2.2 shipped them. Adjacent steps are now 1.09–1.31:1 (they were 1.02–1.05:1), which is the point where a panel edge reads on a 96-DPI screen without a border doing the work. Shadows remain banned except the palette.

2. **`faint` moves because the ladder moved.** `#8a8479` measured 4.33:1 on the new `panel-2`, below the §10 floor. `#918b80` measures 5.79 on `bg`, 5.19 on `panel`, 4.75 on `panel-2` — the token keeps its "decoration and disabled only" job, and DESIGN §2 now states that ceiling honestly (4.8–5.8:1; 4.3:1 on `panel-3`, which is why it may not be used there).

3. **The type ladder gets a step instead of a cliff.** `fs-section` 14.5 → 14, and one token is added: `fs-title` 20px / `lh-title` 26px, serif, for panel-level headings. The ladder is now 28 serif page title → 20 serif panel title → 14/600 section → 13 body → 12 meta. **`micro` at 11px was considered and rejected**: DESIGN §3 already sets 12px as the floor for information text and `test_visual_floor` enforces it, so adding an 11px step would have meant weakening a contract to make room for a prettier number.

4. **Motion gets a budget in three classes, not one band.** 80–240ms total: feedback (press 80, hover/selected 120), entrance (enter 140 with a 24ms stagger capped at three beats, palette 160/180, trace 180, page fade and ViewTransition 120), and signature (≤240, exactly two moments — the trace map's rings drawing in at 220ms with 30ms node stagger, and the decision row translating 8px out over 180ms with a 200ms count roll). Five tokens are added (`--dur-press`, `--dur-enter`, `--dur-stagger`, `--dur-signature`, `--dur-theme`); theme switching cross-fades surfaces only, over 200ms.

5. **One overshoot curve, allowed in exactly two places, implemented as the same function on both surfaces.** `cubic-bezier(0.34, 1.3, 0.64, 1)` is `--ease-signature` on the web and `MotionPlan.SignatureEasing` on the desktop. Avalonia ships named easings but no Bézier constructor, so the desktop class is a real `CubicBezierEasing : Easing` that solves `x(t)=p` by Newton–Raphson and reads `y(t)`. **A spring was the tempting shortcut and was rejected**: two surfaces running a spring and a Bézier would drift apart on every timing change, and the contract says the two fronts share one motion table. DESIGN §8's blanket "no spring curves" sentence is therefore rewritten to "overshoot only on this one curve, no physical springs, no gesture-velocity tracking".

6. **Reduced motion zeroes twelve durations, not seven.** Every new token joins the `prefers-reduced-motion` block at `0ms`; the easings are not zeroed, because a zero-duration transition never samples them and zeroing them would make the reduced path a different code path rather than the same path at zero length.

7. **Every contract change is named in the commit, not silently absorbed.** `tests/test_theme_parity.py`'s `DARK_EXPECTED` is a byte-for-byte snapshot of the palette, so eight of its values are revised with a comment saying this is a V3.0 revision and what it preserved. `tests/test_web_motion.py` gains thirteen assertions (five durations, eight `TimeSpan` call sites, both curves, the twelve-token reduced list, and the "80–240ms" string in DESIGN §8) and keeps every existing one.

## Consequences

- Changing the palette is still one edit in `design/tokens.dtcg.json` plus `gen_tokens --write`; the ladder is now wide enough that `faint` and `line` cannot be used interchangeably, which is what DESIGN §2's usage rules already implied.
- The contrast contract is tighter, not looser: `dim` on `selected-strong` sits at 4.51:1 and copper on `selected-strong` at 4.21:1 — both above 4.5 and 3.0 respectively, but with little headroom, so any future lightening of `selected-strong` has to re-run `tests/test_theme_contrast.py` rather than eyeball it.
- The two signature moments are now the only places a reviewer needs to look for overshoot; everything else must stay on `CubicEaseOut` or the standard Bézier, which is what makes the signature read as intentional instead of as decoration.
- P1–P4 consume these tokens; no page work needs to invent a value. If a page seems to need a new surface or a new duration, that is a signal the ladder or the budget is wrong, not that the page is special.
- `CubicBezierEasing` is now a small piece of rendering maths in the app assembly. It is exercised by the motion tests only through the token assertions, so its own numerics (monotonicity, endpoints) are worth a direct test if the curve is ever retuned.

## Verification

- `python tools/gen_tokens.py --check` → `tokens in sync`; `python tools/gen_icons.py --check` → `icons in sync`.
- `python -m unittest discover -s tests` → **694 tests OK** (65.6s), including the revised `DARK_EXPECTED`, the extended motion assertions and every pre-existing contract.
- `dotnet build app/Engram.App.csproj -c Debug` → **0 warnings, 0 errors**; `pwsh -NoProfile -File tools/test-app.ps1` → **105 total, 0 errors, 0 failed**.
- Contrast values quoted above are computed by the WCAG relative-luminance formula in the same script that produced the palette, and are re-asserted by `tests/test_theme_contrast.py` for the light theme (which is unchanged) plus `test_theme_parity.py`'s dark snapshot.
