# Automated axe accessibility scans

**Date:** 2026-12-10
**Branch:** `feat/axe-a11y` (base `develop` `3300f30`)
**Scope:** automate the a11y depth that was still manual: run axe-core over the
rendered workspace and run detail and fail on serious/critical WCAG 2 A/AA
violations. Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `@axe-core/playwright` (4.14.1) added to the web dev dependencies;
  `pnpm-lock.yaml` updated.
- `apps/web/tests/browser-check.mjs`: `assertNoSeriousAxeViolations` runs
  `AxeBuilder.withTags(["wcag2a", "wcag2aa"])` on the workspace, run detail,
  login (error state), demo index, demo dataset and matrix pages, fails on
  `serious`/`critical` violations (with rule ids and node targets in the
  message), and logs moderate/minor findings as advisory. The authenticated
  page uses `browser.newContext().newPage()` because axe-core requires a
  browser context.
- Fixes the scan required:
  - `.table-scroll` regions on the workspace, run list, run detail and matrix
    now carry `role="region"`, `aria-label="Scrollable table"` and
    `tabIndex={0}` so keyboard users can scroll them
    (`scrollable-region-focusable`).
  - The run detail raw-data `<pre>` blocks (and the demo dataset block) are
    focusable for the same rule.
  - `jsx-a11y/no-noninteractive-tabindex` is disabled in `eslint.config.mjs`
    with a comment: it directly conflicts with axe's focusable-scroll-region
    requirement, which the browser check enforces.

## Verification

| Check | Result |
|---|---|
| `pnpm --filter @asl/web browser-check` | exit 0 with axe scans on workspace, run detail, login (error), demo index, demo dataset and matrix (no serious/critical) |
| `pnpm --filter @asl/web test` | 27 passed |
| `pnpm --filter @asl/web build` | exit 0 |
| `pnpm lint` | exit 0 |
| CI | browser check runs in the pipeline; no workflow change needed |

## Limits

- The faults page and the not-found route are not scanned; the login scan runs
  in its error state (the only state the check visits before authenticating).
- Moderate/minor violations are advisory, not gated.
- The scan uses the axe-core WCAG 2 A/AA rule set; it is not a substitute for a
  manual keyboard or screen-reader audit, and theme contrast is only covered to
  the extent axe checks it on the scanned pages.

## 2026-12-12 update

- `assertNoSeriousAxeViolations` now runs axe with `wcag2a`, `wcag2aa`,
  `wcag21a`, `wcag21aa` and `wcag22aa` tags.
- The faults support page is now scanned; the not-found route remains
  unscanned.
- `pnpm --filter @asl/web browser-check` passes with no serious/critical
  violations; web build, lint and 27 web tests pass.
- `docs/05_plan/MANUAL_A11Y_AUDIT.md` defines the remaining human audit
  (keyboard, NVDA/VoiceOver, forms, tables/timeline, dark-theme contrast, zoom
  and reduced motion) and the record required to close the P2 item. Automated
  checks are still not a signed audit.
