# ADR 0003 — One token source, two surfaces

- **Status**: Accepted (2026-11-10)
- **Supersedes**: the "三份副本 + parity 测试" arrangement described in ADR 0002 §6 and ROADMAP V2.2; the token *values* are unchanged.
- **Context**: The 33 colour tokens, the geometry scale and the font stacks existed as four hand-maintained copies — `engram/web/css/tokens.css`, `app/Styles/Tokens.axaml`, the `<style>` block of `p3b/canvas/index.html`, and the table in `DESIGN.md` §2. `tests/test_theme_parity.py` only proved the copies *agreed*; it did not stop anyone from editing one of them, and ADR 0001 already listed "token 单一源生成与漂移测试" as owed work. Four copies also meant four places to edit for one colour change, and the canvas copy had already drifted to 24 of the 33 colours.

## Decision

1. **`design/tokens.dtcg.json` is the source.** It is plain W3C Design Tokens (DTCG) JSON: `$type`/`$value`/`$description` per token, one `themes.dark`/`themes.light` pair per colour, and groups for `radius`, `space`, `fontSize`, `lineHeight`, `zIndex`, `fontFamily`, `motion`. Each token carries a `$extensions.engram` block naming its CSS variable, its AXAML brush key and its canvas variable, so the mapping is data, not code.
2. **`tools/gen_tokens.py` renders the products and nothing else edits them.** Pure Python standard library — no Node, no Style Dictionary, no build step. Regions are delimited by `BEGIN/END GENERATED TOKENS:<region>` markers; the tool rewrites only the text *between* markers and refuses to run if a marker is missing, so it can never silently reformat a file. `--write` updates, `--check` reports drift with a `path` and exits non-zero.
3. **The region boundaries preserve what a generator would otherwise destroy.** Variable order and blank-line grouping per file are recorded in `$extensions.engram.orders`, because `DESIGN.md` and `tokens.css` legitimately list the state colours in different orders. Keeping each file's own order is what makes the first `--write` a byte-for-byte no-op outside the markers.
4. **Per-surface whitelists are preserved, not "fixed".** The canvas only ever needed 24 colours and 8 geometry tokens; the CSS omits what the desktop needs and defines 16 geometry tokens the canvas never reads. The generator emits exactly what each product declared — it does not add tokens to a surface that never consumed them.
5. **Font stacks stay per-surface strings.** CSS needs quoted families and generic fallbacks; Avalonia takes an unquoted family list; the canvas needs neither. `fontFamily` tokens therefore store a structured `$value` *plus* `cssValue`/`axamlValue` overrides, and the generator prefers the override.
6. **`DESIGN.md` §2 is generated too.** Otherwise the document is simply the fourth copy. The markers sit outside the code fence so the HTML comments do not pollute the table.
7. **`tests/test_theme_parity.py` keeps every existing assertion and adds `test_generated_regions_are_up_to_date`.** The old tests still verify the *shape* of the products (33 keys, Daylight values, brush map, no retired palette); the new test calls `gen_tokens.check()` so drift fails the suite. `tools/gen_icons.py` follows the same marker + `check()` pattern for the icon set.

## Consequences

- Changing a colour is one edit in `design/tokens.dtcg.json` plus `python tools/gen_tokens.py --write`. The four products and the design document cannot disagree, because a disagreement is a failing test.
- The repository now needs Python to be present to regenerate design assets. It already did (the whole test suite is Python), and `--check` runs in the same suite, so CI needs no extra step.
- Anything that cannot be expressed in DTCG — the per-file ordering, the per-surface whitelists, the font override strings — lives in `$extensions.engram` rather than in tool constants. A future surface adds a key there and one branch in `gen_tokens`.
- Hand-editing a generated region is now a mistake that the test suite reports immediately. The markers make the region self-explanatory.
- `motion.duration.*` and `motion.easing.standard` are described but **not** emitted: motion stays owned by `app/Services/MotionPlan.cs` and `engram/web/css/motion.css` (DESIGN.md §8 keeps one source per surface). The JSON records the contract so a future change has a single place to state the numbers.

## Verification

- `python -m unittest tests.test_theme_parity tests.test_theme_contrast -v` → 22 tests OK.
- First `python tools/gen_tokens.py --write` on the untouched tree reported **no drift**; `git diff --stat` on the four products showed `DESIGN.md 2`, `Tokens.axaml 6`, `tokens.css 4`, `canvas 4` — 16 inserted marker lines and zero value changes.
- Negative control: changing `--bg` to `#0a0cff` made `--check` fail with `engram/web/css/tokens.css: generated token region is out of date`; `--write` restored it.
- `python -m unittest tests.test_icons -v` → 6 tests OK; `dotnet build app/Engram.App.csproj -c Debug` → 0 warnings, 0 errors.
