# Changelog

All notable changes to Engram are recorded here. The format loosely follows
[Keep a Changelog](https://keepachangelog.com/), and versions follow SemVer.

## [Unreleased] - 2026-11-10

### Changed

- **Design tokens now have one source.** `design/tokens.dtcg.json` (W3C DTCG) is
  rendered into `engram/web/css/tokens.css`, `app/Styles/Tokens.axaml`, the canvas
  `<style>` block and the `DESIGN.md` §2 table by `tools/gen_tokens.py`
  (`--write` / `--check`, standard library only). The first `--write` on the
  untouched tree was byte-for-byte identical outside the generated markers, and
  the per-surface differences that already existed (the canvas only ever needed
  24 of the 33 colours) are preserved as explicit whitelists rather than
  "fixed". See [ADR 0003](docs/adr/0003-token-single-source.md).
- **Icons have one source too.** The 14 Lucide icons live in
  `design/icons/lucide/` (ISC, notice included) and `tools/gen_icons.py` renders
  both the web sprite and the Avalonia `StreamGeometry` resources, so the two
  surfaces cannot drift.

### Fixed

- **Desktop colours no longer freeze at the dark palette.** View models never
  subscribed to `ThemeService.Changed`, so switching to Daylight left host
  status dots, sleep banners and highlighted quotes at their dark values. They
  now resolve tokens on read and replay the last payload on theme change;
  `HighlightTextBlock` rebuilds its inlines instead of capturing brushes once.
- **Nested busy guards no longer swallow reloads.** Persona's commands awaited a
  `RefreshAsync` that was itself a busy site, so the outer guard silently skipped
  the refresh after a save/activate/retire. The fetch-and-apply step is now a
  non-busy `LoadCoreAsync()`.
- Web console: the memory spine no longer caps the visible list at 40 rows (it is
  a 38px window virtualizer over a paged fetch cache), Trace Map and raw JSON are
  in the inspector, the sleep proposal page is a batch workbench with a
  cross-column action bar, and page errors use inline banners with retry instead
  of a bare toast.

### Added

- Guard tests: `tests/test_web_views_contract.py` (page contracts, 18),
  `tests/test_web_sleep_contract.py` (batch decision state machine, 10),
  `tests/test_web_faint_usage.py` (the faint token stays decoration-only, 6),
  `tests/test_icons.py` (both icon products and their geometry, 6), plus a
  `test_theme_parity` assertion that the generated regions are up to date.
- `DESIGN.md` §6 now has page contracts for 检索 and 模型, and §14 records this
  round of changes.

## [Unreleased] - 2026-10-27

### Added

- **Local model paths can be chosen and moved without editing `p3b/config.json`.**
  The config file is now treated as a template: a new `models` section in
  `settings.json` (`root`, `server_exe`, per-role `path`/`mmproj`) overlays it,
  with relative paths resolved under `models.root`, `null` meaning "inherit the
  template" and `mmproj: ""` meaning "explicitly no projector". New
  `engram/models.py` owns resolution, applying and migrating, so
  `p3b_available()`, `flow validate` and the sleep emergence job all read the
  same effective state. `ENGRAM_P3B_CONFIG` can point at another template.
- **`engram models` CLI**: `show` / `scan [--root]` / `validate` / `set --root|
  --server-exe|--path 角色=路径|--mmproj|--clear` / `rebase --root` / `migrate
  --to [--move] [--overwrite] [--dry-run] [--yes]`. Runs without an initialized
  database. `scan` lists the `.gguf` files under a directory as root-relative
  paths (depth-limited, hidden dirs skipped) so a GUI can offer them as a picker.
- **Pick models from a dropdown instead of typing relative paths.** Point the
  console or desktop app at the model root and both scan it automatically
  (`GET /api/models/scan`, depth ≤ 4, `.gguf` only, `mmproj` flagged); each role
  gains a model/projector dropdown that writes the relative path. Manual
  absolute paths still work, and the migration panel is now an advanced,
  collapsed section rather than the main flow.
- **Model-path GUI, in both front ends.** Console: `GET/POST /api/models`,
  `GET /api/models/browse` (token, absolute directories + `*.gguf` only) and an
  asynchronous `POST /api/models/migrate` + `GET /api/models/migrate/{job}`
  pair that streams progress over the existing SSE channel; new "模型" view.
  Desktop: new "系统 → 模型" page with native file/folder pickers, explicit
  save, dirty tracking, dry-run preview, polling and a settings-surface style
  revert on leave. `SettingsDto` is untouched, so an ordinary settings save
  cannot wipe the new section.
- **`p3b_available()` and the worker now consume the effective paths**, so a
  migration repoints the pipeline in one step instead of six hand edits.

### Changed

- **A lost episode makes its evidence stronger, not invalid.** An evidence row
  is only written after the episode file existed and the stored quote was a
  literal substring of it; if the session log is later lost by accident, the
  row is the only surviving copy of what that session established. New
  `engram/provenance.py` classifies every row on read (`live` 1.0 / `lost` 1.5 /
  `unknown` 0.0, derived from the filesystem, no schema change) and the
  deterministic review now records `episodes.provenance` instead of rejecting
  on `episodes.exist`. Proposals that cite lost episodes are reviewed normally
  (the human still decides), `quote.literal` only checks live rows, recall
  cards mark the source as `src=ep_…(lost)` with `evidence_provenance` /
  `evidence_lost`, and `engram doctor` reports the count as "counted at lost
  weight" rather than "rejected forever". Rank order is unchanged: fetching
  evidence for every candidate would break the one-query contract of
  `recall._attach_evidence`. Against a copy of the live store the same three
  nightly proposals that used to be rejected (`ep_975965c5ff20d1ff` and
  friends) now pass review with `lost` counts 2 / 56 / 58.

### Fixed

- **Controls no longer disappear after minimizing and restoring the window.**
  Windows expires the compositor surfaces of a hidden window; on restore only
  the region under the pointer was being dirtied, which is why moving the mouse
  brought the rest back (Avalonia #20308 / #2994). The shell containers now set
  `ClipToBounds`, and `MainWindow` settles any in-flight page/palette fade and
  invalidates the whole visual tree once when the window leaves `Minimized`,
  whichever arrives first (state change or activation).
- **`app/Views/ModelsView.axaml` kept the 12px readability floor.** Two
  `FontSize` declarations were below the floor enforced by
  `tests/test_visual_floor.py`.
- **`tests/test_evidence_health.py` could not construct a dangling row.** The
  WIP helper called `store.add_evidence` with an episode that never existed,
  which the evidence gate has rejected since it was added; the four tests now
  write a real episode, delete its file, and assert the provenance warning.
- **`review_proposal` shadowed the `provenance` module.** The emergence branch
  bound a local `provenance = body["source"]`, so the new import raised
  `UnboundLocalError`; the local is now `source_kind`.

## [Unreleased] - 2026-10-25

### Fixed

- **Capture: a session whose first capturable record is `turn/end` crashed the
  whole capture.** `capture.parse_events` read `truncated` in a branch that
  never bound it, so `engram capture` raised `UnboundLocalError` and that
  session was lost (1 of 78 real sessions). The flag is now reset per event.
- **`sleep run --dry-run` left a resumable run behind.** The preview wrote a
  `paused` `sleep_run` row, so a later `sleep run --run <id>` could turn a
  preview into real mutations. All three run-state writes are skipped when
  `dry_run` is set.
- **Structure insights were silently dropped by sleep.** `p3b.worker.RunLog.state()`
  only counted `insight_written`, while the structure stage logs `fact_written`;
  `engram sleep run` therefore reported `insights=0` and queued no emergence
  proposal even though the insight node was in the database. Both event names
  now count as a written insight.
- **Long sessions were dropped from summaries.** `max_tokens=400` made real
  50k–70k-character sessions end in `finish_reason=length` and disappear; the
  cap is now 900 tokens (still fits the 4096 context next to the 8000-character
  transcript).
- **Every nightly emergence was rejected by its own review gate.** The
  `emergence.support` rule demanded two distinct supporting sources, but the
  structure stage writes one insight per session with a single
  `supported_by` entry, so `sleep run` could never produce an accepted
  emergence. The rule is now provenance-aware: an insight whose node body says
  `source: p3b-fact` (a single-session fact, backed by a literal quote) needs one
  source, while a reflect-path cross-session abstraction still needs two.
  Provenance is read from the node body only, so a proposal cannot lower its own
  bar by declaring it in the payload.

### Added

- `docs/evidence/scenario-2026-10-25/REPORT.md`: one full-scenario acceptance
  run — plugin injection, capture of 78 host sessions, filtering, two sleep
  runs (rule pass + 12B emergence), proposal review, persona publish, CLI
  lifecycle and desktop screenshots — every number traceable to a file.

## [0.2.1] - 2026-10-24

### Added

- **Daylight light theme** alongside Nocturne dark: 33-token parity across the
  Avalonia `ThemeDictionaries`, the web console (`:root[data-theme="light"]`) and
  the flow canvas; light-theme contrast is verified mathematically in
  `tests/test_theme_contrast.py`. Switching lives in **设置 → 外观 → 主题**
  (preview, save, revert on leave) with the DWM caption following the theme; the
  web console gets a topbar toggle plus `深色 / 浅色 / 跟随系统` palette commands
  remembered per browser.
- Web motion: palette enter/exit (160/180/120ms), dialog exit (120ms), toast
  pause/close/3-item cap, 120ms list transitions, non-fading rail/topbar, and
  View Transition failures no longer tear down the page.
- Desktop motion: page fade waits for `IPage.PageReady` (not the skeleton), a
  mid-flight reduced-motion switch terminates in-flight fades, and TraceMap
  replays its 180ms fade on in-place collection changes.

### Fixed

- The `/flow/` canvas iframe was refused by `X-Frame-Options: DENY`; the console
  now sends `DENY` while the canvas page uses `SAMEORIGIN` + `frame-ancestors 'self'`.
- An unknown `appearance.theme` in `settings.json` is coerced to `dark` instead of
  failing the save.

### Changed

- Version aligned to 0.2.1 across `pyproject.toml`, `engram.__version__`, and the
  desktop assembly.

## [0.2.0] - 2026-10-22

### Added

- **Windows portable bundle**: self-contained `Engram.exe` + embedded CPython
  3.12 + the `engram` package, zipped for double-click use. `tools/package-win.ps1`
  builds it (pinned CPython SHA-256), `tools/smoke-package.ps1` verifies the
  whole path (exe → handshake → console HTTP 200) from a throwaway home.
- `engram-web.cmd` inside the bundle: browser console without the desktop shell.
- Desktop menu item **在浏览器打开 Web 控制台**, opening the running Core's loopback
  URL in the default browser.
- `.github/workflows/release.yml`: tag-triggered tests → bundle → smoke → GitHub
  release with `SHA256SUMS.txt`.
- `docs/portable-windows.md` describing layout, build, smoke, and limits.

### Changed

- `CoreProcess` prefers the bundled `runtime/python/python.exe` over PATH, so a
  portable copy can never pick up an unrelated interpreter; `ENGRAM_PYTHON`
  remains an explicit override.
- Version aligned to 0.2.0 across `pyproject.toml`, `engram.__version__`, and the
  desktop assembly.
- **Audit follow-up (WP2)**: failed requests now log path-only lines with the
  query string redacted and the real status code; the sidecar handshake token is
  masked in the app log; a second desktop launch is refused instead of spawning a
  competing sidecar; reduced motion also clears FluentAvalonia control
  transitions; hover and selected list states use distinct tokens; `engram bench`
  reports publish/capture p50/p95 alongside recall.

## [0.1.0] - 2026-10-22

### Added

- Initial public release: node-native memory graph (node/edge/evidence/episode),
  per-host personas with draft → activate → publish lifecycle, DSH hook and MCP
  adapter, sleep consolidation with proposals, `engram serve` local console with
  seven views, and the Avalonia desktop app.
- MIT license, CI (Python 3.10/3.12, Node 22 hook tests, .NET 10 desktop tests),
  `SECURITY.md`, and `CONTRIBUTING.md`.
