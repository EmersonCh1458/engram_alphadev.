# ADR 0002 — Desktop V2: Nocturne Spine, Night Report, Trace Map

- **Status**: Accepted (2026-10-21)
- **Supersedes**: the visual/token and memory-list parts of ADR 0001; P0 decision semantics from H1 carry forward.
- **Context**: The H1 desktop console is a functional review workbench, but it reads as a dark dashboard. A small experiment on the real store found **12 nodes / 0 stored edges**; a full-field graph at 11–12 nodes is a disconnected dot cloud. The experiment's recommended direction was a time spine plus a night report, with the graph deferred until edges exist.

## Decision

1. **No full-field graph in V2.0.** The only graph-like surface is a 218px **Trace Map** in the memory inspector: selected node + evidence episodes + (when present) one-hop semantic neighbours. At zero edges it shows provenance only and says so.
2. **Memory Spine replaces TableView** as the default memory list. It is a virtualized ListBox (time/type/title/host/status), with quiet copper selection. A custom dense table can return in V2.1 if it can be styled without Fluent's system accent; it is not a V2.0 requirement.
3. **Today is a spine + night report**, not a dashboard. Overview shows pending decisions, recent traces, the last night's connected/noticed/open summary, and library counts. The old composition bars and job table leave the home.
4. **Night Report** is a reusable run-level summary backed by `OverviewDto` + proposals. It states `0 edges written` and repeats that approval records a decision, not a merge.
5. **One action surface in Sleep.** Single, batch, confirm, history and empty modes share one bottom footer. Single actions route through the batch guard when any row is checked; confirmation freezes checks/filters/Space and uses ID snapshots.
6. **Nocturne foundation**: warm ink/bone/copper/moss/coral; Noto Serif SC for page titles; 12px information floor; 28px page title; 40px command bar; 200px rail; 24px status; native caption.
7. **Window floor**: 960×560 client; clamp to work area; persist placement; 125% target. 150% and high contrast are V2.1.

## Consequences

- The user gets a small-N experience that is honest today, and a clear graph seed (`TraceMap`) that grows when edges appear.
- We do not spend V2.0 on a full-field renderer or graph library. Edge generation remains a Core/product prerequisite (ADR/roadmap item), not a UI feature.
- TableView column resize/sort is temporarily unavailable; the inspector and spine cover the common path. If dense comparison is needed, V2.1 reintroduces a styled table.
- Persona/hosts, status/forget, SSE, high contrast and 150% remain V2.1; placeholders stay honest in V2.0.

## Verification

- `tools/test-app.ps1`: 19 headless tests.
- `tools/prove-batch-v2.ps1`: copy of `ui-demo`; confirmation open leaves 0 approved; confirm leaves exactly 1 approved.
- Screenshots: 本地截图 at 1360×860 and 1096×720.
- Real `~/.engram` is never written; all writes run on `.engram/ui-*` copies.
