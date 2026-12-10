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
  authority.
- **Corrected 2026-12-11:** checkpoint values are sorted and deduplicated at
  the API boundary before the Scenario is stored or hashed; the executor uses
  that canonical list. The earlier statement that execution used unsorted
  values was wrong (`_GATE_EVIDENCE/observation_invariants.md`).
- **Updated 2026-12-11:** the UNKNOWN-on-deadline checkbox is now checked and
  disabled, and the API rejects `false` with 422. It is a safety invariant, not
  a configurable relaxation.
- The browser check asserts the form but does not submit a scenario through the
  mock API (it has no scenario endpoint); the real-stack UI flow submits S-005/
  S-006 with the default observation values.
