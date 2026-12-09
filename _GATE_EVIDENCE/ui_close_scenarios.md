# UI click-through for close scenarios (S-005/S-006)

**Date:** 2026-12-09
**Branch:** `feat/ui-close-scenarios` (base `develop` `680ac30`)
**Scope:** close the remaining real-stack UI gap: the workspace form could not
express an expected effect count, a provider profile, or a fault plan (the
`faultPlanText` state had no input after a refactor), so S-005/S-006 could only
be created through the BFF/API. Not a Gate; Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `apps/web/app/page.tsx`: restored the **fault-plan JSON editor** in the
  scenario form (it was dead state) and added **expected effect count** and
  **provider profile** (default vs detached durable job) inputs. The scenario
  body now sends `max_effects_per_action = max(1, count)`,
  `expected_result_for_this_arm` (`DUPLICATE_EFFECT` when count > 1), the
  expected count, and `provider_profile` when detached is selected. Invalid
  counts fail before the request.
- `apps/web/tests/real-stack-check.mjs`: after the BFF-driven S-004/S-005/S-006,
  it drives **S-005 and S-006 through the workspace form**: select the project,
  re-validate the contract, fill scenario name / expected count / provider
  profile / fault plan JSON, create the scenario, start the run, wait for the
  PASS badge, and assert the same close/cancel/provider/report evidence through
  the BFF. Both UI runs are required in the run list and reported in the output.
- `apps/web/tests/browser-check.mjs`: asserts the three restored fields exist on
  the workspace.

## Verification

| Check | Result |
|---|---|
| `pnpm lint` | exit 0 |
| `pnpm --filter @asl/web test` | 27 passed |
| `pnpm --filter @asl/web build` | exit 0 |
| `pnpm --filter @asl/web browser-check` | exit 0; new field assertions pass |
| Compose real-stack check with the UI flow | 0 in ~2 min; 7 runs (UI source + replay, BFF S-004/S-005/S-006, UI S-005/S-006) |
| `uv run pytest -q` | 468 passed, 5 warnings in 830.31 s (quiet exclusive run) |
| ruff / mypy / validators | exit 0 |

## Suite flake disclosure

Earlier runs on this branch were not clean: one was stopped mid-suite (branch
switches for a CI fix), the next failed one seed test from leftover state, and a
third (under concurrent builds) failed two snapshot/replay tests plus a teardown
error with a dropped run DB. All three named tests passed in isolation
(53.06 s), and a quiet rerun with no concurrent work passed **468 tests**. The
failures are load/order flakes, not reproducible product failures; CI also runs
the suite on every head.

## Independent review

**Verdict: PASS** at `afca263`, from a fresh SSH clone (clean before/after). The
reviewer verified the dead-state fix, the three controlled fields and the body
wiring in source and in the stack DB; `-1` and `1.5` counts produce an alert and
**zero** scenario POSTs while a valid `1` produces exactly one. It ran its own
Compose project (ports 3104/55435; 3103 was held by a stale `next start`), got
7 runs (source, replay, BFF S-004/S-005/S-006, UI S-005/S-006), and independently
read back UI S-005 (16 events, `CANCELLED_BEFORE_COMMIT`, final count 0) and UI
S-006 (17 events, `JOB_ALREADY_COMMITTED` / `cancellation_is_not_rollback`,
count 1). Validators, lint, 27 web tests, build and browser-check passed; the
exclusive full suite passed **468 tests in 663.22 s**; ruff/format/mypy clean.

Minor findings, documented but not changed: the count-validation message is
swallowed by `runAction` (the request is still never sent); count 0 maps to
`SINGLE_EFFECT` (matches the BFF S-005 body; no downstream consumer); the UI
assertions check `provider_cancel_status` and the report but not `post_commit`
or `cancellation_is_not_rollback`, which the reviewer read back independently.
Artifacts: `ui_review_afca263_*` with `ui_review_afca263_artifact_sha256.txt`.

## Limits

- The UI form still hardcodes the observation window (`[0]`, 15 s) and the
  currency; close faults use their own `at_ms`.
- The UI click-through runs against the Compose stack in the real-stack job, not
  the host fixture.
- The fault-plan editor accepts raw JSON; validation errors come from the API
  scenario validator.
