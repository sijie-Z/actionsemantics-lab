# Worker crash/restart with a real API process (gap register #14)

**Date:** 2026-12-09
**Branch:** `feat/worker-process-crash` (base `develop` `680ac30`)
**Scope:** close the test gap that recovery was only exercised with a synthetic
stale row, never by starting and killing a real worker process. The worker is an
in-process background task, so the test kills the API process. Not a Gate;
Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

`tests/integration/test_worker_process_crash.py`:

1. Spawns the Control API as a real subprocess
   (`uvicorn services.api.app:build_app --factory`) with
   `ASL_RECOVER_ORPHANED_RUNS=false`, and waits for `/health`.
2. Creates a project, target (the fixture MCP server), contract and a scenario
   with a 30 s `detach_and_delay_commit` fault via the API, then starts a run.
3. Waits until the run is `RUNNING`, then until `server.downstream.accepted`
   proves the target call reached the provider and the delayed-commit fault
   fired, then kills the API process and confirms it exited. `control.fault_executions`
   for `FC-CRASH-DETACH` is `COMPLETED` (it stayed `SCHEDULED` without this wait).
4. Starts a second API process with `ASL_RECOVER_ALL_ON_STARTUP=true`, whose
   startup recovery scans non-terminal runs.
5. Asserts the run becomes `ERROR`/`UNKNOWN` (never `PASS`) and that its event
   stream contains `run.recovered` with `reason=worker_restart`.
6. Stops the second process in `finally`; both processes are logged under
   `.scratch/pytest/`.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/integration/test_worker_process_crash.py -q` | 2 passed runs with the in-flight wait: 13.07 s and 17.02 s |
| `uv run pytest -q` | 469 passed, 5 warnings in 848.95 s (exclusive); reviewer suite 469 passed in 675.71 s |
| `ruff check` / `format` / `mypy` | exit 0 (117 files) |
| `pnpm lint` | exit 0 |

## Independent review

**Verdict: PASS** at `c5f0111`, from a fresh SSH clone (clean; one commit, six
files). The reviewer ran manifest-first validators (1045 files), the targeted
test twice (1 passed, 21.85 s / 18.14 s), an exclusive full suite (**469
passed, 5 warnings in 675.71 s**), ruff/format/mypy, and verified from DB and
subprocess logs: both API instances are real uvicorn processes, the second
logged `recovered 1 orphaned run(s)`, runs ended ERROR/UNKNOWN with
`error_code=WORKER_LOST` and `run.recovered` (`reason=worker_restart`,
`previous_state=RUNNING`), no PASS coercion, and no orphaned processes.

It found one real limitation: the kill landed before the worker dispatched the
target call (0 attempts, 0 MCP requests; fault stayed `SCHEDULED`), so it only
covered a freshly queued RUNNING run. Fixed here: the test now waits for the
`server.downstream.accepted` event before killing; the fault row is `COMPLETED`
and both reruns pass (13.07 s / 17.02 s). A targeted delta re-check at `67e52e2` is PASS: targeted runs 13.04 s / 11.61 s, the fault row is `COMPLETED` with `trigger_observed=true`, and progress rows show 1 attempt / 1 MCP request (previously 0/0); the copied artifacts verify against their hash table.

## Limits

- The worker is not a separate binary; killing the API process is the real
  process-death simulation for this architecture.
- The test runs against the host PostgreSQL fixture, not the Compose topology.
- It asserts terminal ERROR/UNKNOWN and the recovery event; it does not measure
  how quickly recovery runs beyond the 30 s poll.
- The kill happens after the provider accepted the call; the test still does
  not assert provider-side cancellation of the abandoned in-flight call.
