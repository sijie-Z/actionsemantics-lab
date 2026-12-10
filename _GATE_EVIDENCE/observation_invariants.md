# Observation settings: canonical values and the deadline invariant

**Date:** 2026-12-11
**Branch:** `feat/observation-invariants` (base `develop` `cf5b6f5`)
**Scope:** post-gate hardening P1-5 from the external review. Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## Problems

- `unknown_if_deadline_exceeded` was inert. The executor already produced
  UNKNOWN on a non-terminal deadline through the `authoritative` check, but
  the flag was only copied into an event attribute; a Scenario could submit
  `false` and the UI let a user uncheck it, implying a behavior the product
  does not and must not offer.
- Checkpoints were sorted/deduplicated only inside the worker
  (`parse_observation`). The API stored the submitted order and duplicates in
  `control.scenarios.scenario_json`, hashed that raw object, and copied it into
  the run config snapshot and replay manifest. Two Scenarios that differ only
  in checkpoint order had different hashes but identical execution, and the
  PR #115 evidence incorrectly stated that execution used unsorted values.

## What changed

- `services/faults/product_plan.py`: new `normalize_observation()` is the one
  canonicalizer. It validates types/ranges, sorts and deduplicates checkpoints,
  defaults missing fields, and raises `ProductFaultPlanError` unless
  `unknown_if_deadline_exceeded` is exactly `true`. `parse_observation()` now
  delegates to it, so API storage, the config snapshot, the replay manifest and
  execution share one result.
- `services/api/app.py`: `POST /api/v1/scenarios` normalizes the observation
  before `content_hash` and storage; an invalid observation is a 422 with a
  precise detail. No Scenario-update endpoint exists, so creation is the only
  write boundary.
- `docs/04_api/scenario.schema.json`: the flag is `const: true` with an
  explanatory description. The OpenAPI create body references this schema.
- `apps/web/app/page.tsx`: the checkbox is checked, disabled and read-only,
  with an `aria-describedby` note explaining that a deadline without an
  authoritative outcome is never converted to PASS/FAIL. The submitted body
  always sends `true`.
- `apps/web/tests/browser-check.mjs`: asserts the checkbox is checked and
  disabled and that the note says "Required".
- Corrected the stale PR #115 evidence statement in
  `_GATE_EVIDENCE/ui_observation_settings.md`.

## Verification

| Check | Result |
|---|---|
| Observation unit tests + API validation model tests | 7 passed in 2.58 s |
| `test_observation_normalization.py` (stored Scenario, config snapshot, checkpoint snapshots, 422 for `false`) | 2 passed in 7.72 s |
| Checkpoint/late-commit executor tests + normalization | 4 passed in 32.43 s |
| `pnpm --filter @asl/web build` | exit 0 |
| `pnpm --filter @asl/web browser-check` | exit 0; checked+disabled assertion and note assertion pass |
| `pnpm lint` (prettier + eslint) | exit 0 |
| `pnpm --filter @asl/web test` | 27 passed |

## Limits

- Checkpoints greater than `final_deadline_ms` are still omitted by the
  executor (unchanged); the API does not reject them. This is a separate
  decision and remains documented rather than silently normalized away.
- Legacy Scenarios already stored with `false` are not migrated; executing one
  fails closed as ERROR/UNKNOWN through `parse_observation`, never as PASS.
- Environments are immutable (create-only); there is no PATCH path to
  re-normalize an existing Scenario.
- The browser check submits no real Scenario (the mock API has no scenario
  endpoint); the API integration test is the storage/execution authority.
