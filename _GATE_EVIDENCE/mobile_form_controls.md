# Mobile form-control sizing (iOS focus zoom)

**Date:** 2026-12-10
**Branch:** `feat/mobile-form-controls` (base `develop` `598205c`)
**Scope:** close the mobile form-control sizing item: inputs/selects were 14px
and monospace textareas 12px, which makes iOS Safari zoom the page on focus.
Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `apps/web/app/globals.css`: inputs, selects and textareas are 16px (the
  smallest size iOS does not zoom on focus); a `max-width: 600px` media query
  raises monospace textareas from 12px to 16px on phone widths while keeping
  the compact editor size on desktop.
- `apps/web/tests/browser-check.mjs`: at a 390x844 viewport it asserts no
  visible input/select/textarea on the login page or the workspace computes to
  a font size below 16px, then restores the 1280x900 viewport.

## Verification

| Check | Result |
|---|---|
| `pnpm --filter @asl/web browser-check` | exit 0 with both mobile assertions |
| `pnpm --filter @asl/web test` | 27 passed |
| `pnpm --filter @asl/web build` | exit 0 |
| `pnpm lint` | exit 0 |

## Limits

- The check uses a resized desktop context, not an emulated iOS device; it
  asserts the CSS condition that drives iOS zoom, not the zoom itself.
- Only login and workspace are covered at the mobile width; other pages inherit
  the same global rules.
- Theme contrast is covered by the existing axe scans (the app is dark-theme
  only); a manual contrast review remains open.
