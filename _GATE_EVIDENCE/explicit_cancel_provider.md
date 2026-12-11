# Explicit run cancel attempts provider cancellation

**Date:** 2026-12-11
**Branch:** `feat/explicit-cancel-provider` (base `develop` `64fa2c2`)
**Scope:** post-gate hardening follow-up from the external review's cancellation
semantics (item 8). Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## Problem

`POST /api/v1/runs/{run_id}/cancel` only set `CANCEL_REQUESTED`. The worker
finalized the run as CANCELLED, but a detached provider job kept running and
could commit later. The review's semantics distinguish explicit cancellation
from a worker crash: an explicit cancel before commit should *attempt* to cancel
the durable provider job, while a committed effect is never rolled back and a
worker crash must not auto-cancel.

## What changed

- `services/api/app.py`: `cancel_run` now calls `_attempt_provider_cancel` after
  the state transition. It uses the run's sealed `initial_state.refund_case_id`
  and the Payment Simulator's authoritative jobs endpoint, filtered by
  `run_id`. Jobs in `ACCEPTED` or `IN_PROGRESS` get the existing cancel call;
  HTTP 200 (cancelled) and 409 (already committed) both count as an attempt.
  The response adds `provider_cancel_attempted`.
- The attempt is best-effort and bounded (3-second client timeout): a provider
  outage does not fail the cancellation request. The run still finalizes
  CANCELLED; a later commit remains visible through provider evidence and the
  existing late-evidence reconciliation.
- `_payment_internal_auth()` centralizes the API caller token (legacy only when
  explicitly enabled) for both evidence-channel registration and this call.
- Worker crash recovery is unchanged: it does not call this path, so a crash
  never cancels a job that may still commit.
- `services/worker/runner.py`: after the final snapshot, an explicit
  `CANCEL_REQUESTED` now wins over a PASS/FAIL verdict. CI exposed a race where
  cancelling during the observation window made the provider job look terminal
  (CANCELLED_BEFORE_COMMIT) before the worker's next pre-call check, so the run
  completed instead of cancelling.
- OpenAPI documents the attempted provider cancellation and the response field.

## Verification

| Check | Result |
|---|---|
| `tests/integration/test_explicit_cancel_provider.py` | 3 consecutive runs passed (11.78 s, 12.32 s, 11.89 s): detached job ACCEPTED, cancel returns 202 with `provider_cancel_attempted >= 1`, provider job becomes `CANCELLED_BEFORE_COMMIT`, run becomes `CANCELLED/CANCELLED`, cancellation and provider evidence events present |
| `tests/integration/test_batch4_scenarios.py` + `test_gate5.py` (cancel regressions) | 6 passed in 76.40 s |
| `ruff` / `mypy services tests packages` | clean |

## Limits

- The attempt is best-effort. If the provider is unreachable, the job may still
  commit; the run is CANCELLED and the effect is recorded by provider evidence.
- Only jobs visible in the run's refund-case job list are attempted; a job
  created after the list read is not covered.
- A 409 (already committed) is not a rollback; the committed effect remains and
  is reported.
- The direct-client SSE close path still uses the MCP server's cancellation
  observation; proxy disconnect evidence for that path remains out of scope.
- There is no retry loop for a failed cancellation attempt.
