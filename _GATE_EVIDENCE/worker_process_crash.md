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
3. Waits until the run is `RUNNING`/`PREPARING`, kills the API process and
   confirms it exited.
4. Starts a second API process with `ASL_RECOVER_ALL_ON_STARTUP=true`, whose
   startup recovery scans non-terminal runs.
5. Asserts the run becomes `ERROR`/`UNKNOWN` (never `PASS`) and that its event
   stream contains `run.recovered` with `reason=worker_restart`.
6. Stops the second process in `finally`; both processes are logged under
   `.scratch/pytest/`.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/integration/test_worker_process_crash.py -q` | 1 passed in 17.12 s |
| `uv run pytest -q` | 469 passed, 5 warnings in 848.95 s (exclusive run) |
| `ruff check` / `format` / `mypy` | exit 0 (117 files) |
| `pnpm lint` | exit 0 |

## Limits

- The worker is not a separate binary; killing the API process is the real
  process-death simulation for this architecture.
- The test runs against the host PostgreSQL fixture, not the Compose topology.
- It asserts terminal ERROR/UNKNOWN and the recovery event; it does not measure
  how quickly recovery runs beyond the 30 s poll.
- A killed process's in-flight provider calls are abandoned by the kernel; the
  test does not assert provider-side cancellation.
