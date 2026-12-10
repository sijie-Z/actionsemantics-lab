# Late provider evidence reconciliation

**Date:** 2026-12-11
**Branch:** `feat/provider-evidence-hardening` (base `develop` `0e10b02`)
**Scope:** post-gate hardening P1-8 from the external review. Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## Problem

When a worker is killed, startup recovery marks the run `ERROR/UNKNOWN` with
`error_code=WORKER_LOST`, and the provider may still commit later. The late
`provider.effect.committed` event was accepted and appended, but nothing
re-evaluated the Oracle or appended a verdict: the run stayed UNKNOWN even when
an authoritative terminal effect existed. The existing crash test did not
assert this path.

## What changed

- `services/worker/store.py`: `latest_logical_action_id(run_id)` returns the
  run's logical action so reconciliation can record a final snapshot.
- `services/api/reconciliation.py`: `reconcile_late_provider_evidence` is
  eligible only for a run in state `ERROR` with `error_code=WORKER_LOST`. It
  reads the run's initial state from the sealed config snapshot, takes a fresh
  run-scoped Oracle snapshot, and requires a terminal outcome with
  `confidence in {HIGH, MEDIUM}` and `link_method in {EXPLICIT, CONTRACT}`.
  It then records a `final` snapshot, appends
  `custom.run.result_reconciled` (reason `late_provider_evidence`), and calls
  `finalize_run(..., state="COMPLETED", result=PASS|FAIL,
  reason="late_provider_evidence")`. The initial UNKNOWN verdict is never
  rewritten; the new verdict gets a later version and watermark.
- `services/api/app.py`: terminal payment evidence
  (`provider.effect.committed`, `provider.effect.rejected`,
  `custom.provider.effect.rejected`,
  `provider.job.cancelled_before_commit`) schedules the reconciliation as a
  FastAPI background task after the ingest response. A reconciliation failure
  is logged and never fails the producer's ingest.
- Non-eligible states are untouched: normal successful runs, deliberate
  cancellations, and non-worker errors do not get a late verdict.

## Verification

| Check | Result |
|---|---|
| `test_worker_crash_late_commit_is_reconciled_after_restart` | 1 passed in 20.65 s |
| Both crash tests + provider hardening + component evidence | 6 passed in 42.80 s |
| Assertions | initial verdict UNKNOWN/`worker_recovery`, second verdict PASS/`late_provider_evidence`, later version and watermark; run projection `COMPLETED/PASS`; `provider.effect.committed` and `custom.run.result_reconciled` events exist |
| `ruff` on the test file | clean |

The test spawns the API as a real subprocess, enables `ASL_COMPONENT_EVIDENCE`
with a stable evidence URL, kills the process after `server.downstream.accepted`,
waits for the provider's Oracle effect to commit during downtime, restarts on
the same port with startup recovery, and then waits for the second verdict.

## Limits

- Only `ERROR/WORKER_LOST` runs are reconciled. A cancelled run whose provider
  job commits later keeps its cancellation verdict; that is a separate policy
  decision.
- The Oracle read happens when the late event arrives. If the effect is still
  non-terminal, no verdict is appended; a later terminal provider event can
  trigger another attempt.
- Reconciliation appends a new verdict and can move the run projection from
  ERROR to COMPLETED. The original UNKNOWN verdict remains visible; this is not
  a rewrite of history and not a claim that the original observation was wrong.
- The provider event is the trigger. If evidence delivery is dead-lettered
  before it reaches the control plane, no reconciliation occurs until an
  operator replays it.
- The reconciliation runs in the control API process and uses the configured
  Oracle adapter (direct local DB or the HTTP Oracle service).
