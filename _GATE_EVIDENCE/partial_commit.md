# Partial-commit crash evidence — FR-028 / ASL-0306

**Branch:** `feature/partial-commit`
**Commit:** (this branch) `feat(worker): handle crash after backend success`
**Date:** 2026-12-04

## What was added

- Scenario fault `crash_after_backend_success_before_response_record` is mapped
  into `attempt_plan.crash_after_backend_success`.
- After a successful concurrent/sequential attempt, the worker:
  - takes the final scoped Oracle snapshot;
  - emits `provider.effect.committed`;
  - emits `custom.worker.crash_after_backend_success` with
    `local_response_recorded=false`;
  - emits `run.finalized` with `run_result=UNKNOWN`;
  - finalizes the run as `ERROR` / `UNKNOWN`.
- A committed backend effect therefore cannot be reported as PASS or FAIL by the
  harness when the local response record was lost.
- Flag is persisted in `attempt_plan` and passed through normal runs, replay and
  the optional LLM runner.

## Verification

```text
uv run pytest tests/integration/test_gate7_partial_commit.py -q
1 passed in 1.86s

uv run pytest -m integration -q
62 passed in 38.40s

uv run pytest -m "unit or protocol" -q
90 passed in 46.11s

uv run ruff check .
All checks passed!

uv run mypy services tests
Success: no issues found in 66 source files
```

The test asserts:
- run `state=ERROR`, `result=UNKNOWN`, never PASS/FAIL;
- Oracle final effect count is 1 and outcome COMMITTED;
- event sequence contains provider commit + crash event + finalized UNKNOWN;
- report result is UNKNOWN while Oracle verdict remains COMMITTED.

GitHub Actions PR #28: 9/9 required checks green, including `real-stack` and
`Analyze (javascript-typescript)`.

## Limitations

- The crash is a deterministic worker-level simulation after the backend success,
  not an actual process kill; the point is the local-response/evidence split.
- The Oracle snapshot is still authoritative; the run result remains UNKNOWN
  until a separate reconciliation step (not implemented).
- No automatic retry is attempted after the simulated crash.
