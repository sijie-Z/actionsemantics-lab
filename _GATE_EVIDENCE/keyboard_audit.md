# Automated keyboard audit on the workspace

**Date:** 2026-12-10
**Branch:** `feat/keyboard-audit` (base `develop` `b10c844`)
**Scope:** automate a first slice of the still-open manual keyboard audit.
Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `apps/web/tests/browser-check.mjs`: after the axe scan, the workspace is
  reloaded (so the sequential focus starting point is the document start; the
  route announcer otherwise focuses `<main>`), then nine Tab presses collect
  the focused element's name and computed focus indicator. Assertions:
  - the skip link is the first Tab stop;
  - the brand link follows, then the six primary nav links in order
    (Workspace, Runs, Matrix, Faults, Demo, Login);
  - every stop paints a visible focus indicator (`outline` non-none or a
    `box-shadow`).

## Verification

| Check | Result |
|---|---|
| `pnpm --filter @asl/web browser-check` | exit 0 with the keyboard assertions |
| `pnpm --filter @asl/web test` | 27 passed |
| `pnpm lint` | exit 0 |

## Limits

- Only the first nine Tab stops on the workspace are audited; form controls,
  tables, run detail and dialogs are not yet covered by an ordered tab walk.
- Computed focus styles are Chromium-specific; the check runs in the same
  Chromium headless setup as the rest of the browser check.
- This complements, and does not replace, a manual screen-reader and keyboard
  audit.
