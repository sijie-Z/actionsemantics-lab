# Editable observation settings in the workspace

**Date:** 2026-12-10
**Branch:** `feat/ui-observation-settings` (base `develop`)
**Scope:** resolve the P2 item "Observation settings are hidden in the UI when a
fault plan is empty". The workspace previously hardcoded the observation window
(`[0]`, 15 s) and exposed no fields at all; the run detail only displayed the
snapshot. Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `apps/web/app/page.tsx`: the scenario form now has, always visible:
  - **Oracle checkpoints (ms, comma-separated)** — default `0`;
  - **Final deadline (ms)** — default `15000`;
  - **UNKNOWN if the deadline is exceeded** — checked by default.
  Values are validated before the request: at least one non-negative integer
  checkpoint, and a positive integer deadline; invalid input fails before any
  POST. The scenario body sends the parsed values and the boolean.
- `apps/web/tests/browser-check.mjs`: asserts the three fields exist with those
  defaults on the workspace.

## Verification

| Check | Result |
|---|---|
| `pnpm --filter @asl/web browser-check` | exit 0; fields and defaults asserted |
| `pnpm --filter @asl/web test` | 27 passed |
| `pnpm --filter @asl/web build` | exit 0 |
| `pnpm lint` | exit 0 |

## Limits

- Validation is client-side only; the API scenario validator remains the
  authority (it accepted these values before).
- Checkpoint values are not sorted or deduplicated; the executor queries them
  in order.
- The browser check asserts the form but does not submit a scenario through the
  mock API (it has no scenario endpoint); the real-stack UI flow submits S-005/
  S-006 with the default observation values.
