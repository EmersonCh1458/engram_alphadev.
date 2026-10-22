# V2 P0 — batch confirmation scope

**Date**: 2026-10-21
**Scope**: Desktop V2 Phase 0. Runs on `C:\test\engram\.engram\ui-batch-v2`, a copy of
`ui-demo`; the real `~/.engram` is never touched.

## Reproduction

```powershell
pwsh -NoProfile -File tools/prove-batch-v2.ps1
```

The script starts the real Avalonia window, uses the accessibility tree to check the
first proposal, invokes **通过选中**, checks the DB **before** confirming, then invokes
**确认** and checks again.

## Result

```text
--- before
statuses [('accepted', 3)]
approved 0
denied 0

--- after-confirm-open (must still be 0 approved)
statuses [('accepted', 3)]
approved 0
denied 0

--- after-confirm (must be exactly 1 approved)
statuses [('accepted', 2), ('approved', 1)]
approved 1
denied 0
```

## What this proves

- A checked row never exposes a separate single-item decision path.
- Opening the batch confirmation is a zero-write state.
- Confirming writes exactly the snapshot count (one checked row → one approved).
- The footer is one action surface; the old right-hand "通过" bar is gone.
- Headless tests additionally cover: `a` with checked rows opens batch confirm;
  `Space` is frozen while confirm is open; `WindowPlacement` clamps to the work area.

Screenshot: `../shots/app-v2-batch-confirm.png`.