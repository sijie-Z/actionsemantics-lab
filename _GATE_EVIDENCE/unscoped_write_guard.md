# Unscoped access fails closed under run DB isolation (gap #3)

**Date:** 2026-12-10
**Branch:** `feat/unscoped-write-guard` (base `develop` `6438160`)
**Scope:** close the remaining direct/unscoped path of gap #3: under
`ASL_RUN_DB_PROFILE=database`, only a *missing* run id was rejected; a
malformed non-empty run id still resolved to the shared database. Gates 0–7
remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `services/mcp_refund_server/app.py`: `_business_url` and `_read_model_url`
  raise `RUN_DB_REQUIRED` when the profile is `database` and the run id does
  not form a valid per-run database name (previously only `None`).
- `services/oracle/reader.py`: `snapshot` returns an UNKNOWN snapshot with
  `error_code=RUN_DB_REQUIRED` for a missing or malformed run id under the
  database profile, instead of reading the shared database.
- `services/payment_simulator/app.py`: `create_refund` returns 422
  `RUN_DB_REQUIRED` for a missing or malformed run id under the database
  profile (previously only a falsy id).
- `tests/unit/test_unscoped_write_guard.py`: 4 tests lock the shared-profile
  behavior, the database-profile rejection for `None`/empty/malformed ids, the
  per-run URL for a valid id, the Oracle UNKNOWN snapshot, and the payment 422.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/unit/test_unscoped_write_guard.py -q` | 4 passed in 3.95 s |
| `uv run pytest tests/integration/test_run_db_isolation.py tests/integration/test_provider_instance_split.py -q` | 2 passed in 18.40 s |
| `uv run pytest -q` | 528 passed, 5 warnings in 883.36 s |
| ruff / format / mypy | exit 0 |

## Remaining / by design

- The control database (`control.*`: runs, events, verdicts) is intentionally
  shared across runs; isolation applies to business/business-read-model/provider
  data.
- The sandbox database and migration/bootstrap URLs are infrastructure scopes,
  not run data.
- The `shared` profile remains the bare local/test default; Compose always runs
  the `database` profile.
- Provider background sweeps resolve each job's run id from the job row; they
  are unaffected.
