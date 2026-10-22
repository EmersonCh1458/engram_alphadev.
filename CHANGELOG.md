# Changelog

All notable changes to Engram are recorded here. The format loosely follows
[Keep a Changelog](https://keepachangelog.com/), and versions follow SemVer.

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
