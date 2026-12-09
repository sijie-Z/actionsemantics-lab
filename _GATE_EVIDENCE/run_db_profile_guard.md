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
| `uv run pytest -q` | CI runs it (host DB was occupied by the a11y reviewer's suite) |

## Limits

- The guard is unit-tested; no test starts a real uvicorn with an invalid
  profile to observe the abort (the lifespan call is trivial).
- It validates the control API only; target services derive names but do not
  provision databases.
- Physical isolation remains one PostgreSQL instance (single failure domain),
  as documented.
