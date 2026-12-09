# Run DB profile configuration now fails closed

**Date:** 2026-12-09
**Branch:** `feat/run-db-profile-guard` (base `develop` `9d753fe`)
**Scope:** close the configuration half of gap #3: the profile default was
shared and a mistyped value silently behaved as shared, and the `database`
profile without an admin URL failed only when the first run was created.
Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `services/runtime/run_db.py`: new `validate_profile_config()` rejects any
  `ASL_RUN_DB_PROFILE` value outside `{shared, database}` and requires
  `RUN_DATABASE_ADMIN_URL` when the profile is `database`; the value is
  normalised (case/whitespace) first.
- `services/api/app.py`: calls it at API startup inside the lifespan, so a
  misconfigured deployment fails to start instead of silently sharing one DB or
  failing per run.
- `tests/unit/test_run_db_profile_config.py`: 6 cases (default/shared valid,
  database requires the URL, database with URL valid, typo fails, normalised
  value accepted).

## What did not change

- The code default remains `shared` for bare local/test runs; **Compose is the
  product topology and already sets `ASL_RUN_DB_PROFILE=database` in all five
  services** (verified in `infra/compose.dev.yml`). Flipping the bare default
  would require provisioning run-DB admin URLs for every local/test run.
- Removing direct/unscoped write paths (the other half of gap #3) remains open.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/unit/test_run_db_profile_config.py -q` | 6 passed in 1.37 s |
| `ruff check` / `format` / `mypy` | exit 0 (118 source files) |
| `uv run pytest -q` | reviewer: 474 passed, 4 failed (environmental load; see review); CI runs it on every head |

## Independent review

**Verdict: PASS** at `9a38606`, from a fresh SSH clone (clean). The reviewer
confirmed the guard strips/lowers the profile and rejects anything outside
`{shared, database}` (including empty) and `database` without a non-blank admin
URL; the API lifespan calls it first, and entering the lifespan with a typo
aborts with `RuntimeError`. Unit tests 6 passed in 1.57 s; validators,
`s sha256sum`, secret scan, ruff/format/mypy all pass.

Its exclusive full suite ran **474 passed, 4 failed in 23:33** under 94–100%
external CPU load. All four failures are worker/timing tests in untouched code
(`test_gate7_concurrent`, `test_gate7_duplicate`, two `test_run_executor_faults`);
two passed on isolated rerun immediately, the other two passed on a second
isolated rerun and on the base commit — environmental, not a batch regression.
A single clean full-suite run was not achieved; CI runs the suite per head.
Artifacts: `guard_review_9a38606_*`.

## Limits

- The guard is unit-tested; the reviewer exercised the in-process lifespan, not
  a real uvicorn/Compose startup with an invalid profile.
- It validates the control API only; target services derive names but do not
  provision databases.
- Physical isolation remains one PostgreSQL instance (single failure domain),
  as documented.
