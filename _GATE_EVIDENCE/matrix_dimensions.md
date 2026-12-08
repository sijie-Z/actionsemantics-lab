# Reliability-matrix dimensions (idempotency, reconciliation, fault parameters)

**Date:** 2026-12-09
**Branch:** `feat/matrix-dimensions` (base `develop` `307cf5c`)
**Scope:** close the UX/PRD gap that the reliability matrix omitted the
idempotency and reconciliation policy dimensions and collapsed fault parameters
and `max_fires` into the type-only signature. Not a Gate; Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## What changed

`Repository.reliability_matrix` now groups by two additional dimensions:

- **idempotency_policy**: the experiment arm's `key_delivery_mode`, else the
  agent strategy's `retry_key_mode`, else the provider's
  `idempotency_enforcement`, else `unspecified`.
- **reconciliation_policy**: the experiment arm's `reconciliation_policy`, else
  the agent strategy, else `unspecified`.

The fault signature now uses a canonical **descriptor** per distinct fault that
includes the fault `type`, its `params` (JSONB canonical text) and
`max_fires`, joined with `+`. Array order remains deliberately excluded: the
same fault set in a different order is the same scenario, and an existing Gate 7
test asserts that order-insensitivity. Different parameters or `max_fires` now
split cells.

The OpenAPI `MatrixRow` schema documents both new required fields and the
descriptor semantics; the `/matrix` page shows Idempotency and Reconciliation
columns and includes them in the row key.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/integration/test_gate7_matrix.py -q` | 3 passed (grouping + API shape updated, plus a new dimension test covering params, `max_fires`, key delivery, reconciliation, and order-insensitive descriptors) |
| `pnpm lint` / web tests / build | exit 0; 27 passed |
| `pnpm --filter @asl/web browser-check` | exit 0; `/matrix` renders Idempotency/Reconciliation headers and an `omit` / `blind_retry` row (screenshot `_GATE_EVIDENCE/raw/ui-matrix.png`) |
| `ruff check` / `format` / `mypy` | exit 0 |
| Validators (`--check-commits`, `--check-manifest`) | exit 0 |
| `uv run pytest -q` | 459 passed, 5 warnings in 870.80 s (exclusive run on an idle host) |

## Limits

- Policy dimensions are derived from scenario JSON heuristics; older scenarios
  without `experiment_arm`/profiles group under `unspecified`.
- Fault order is still intentionally collapsed (documented above); only the
  descriptor set is a dimension.
- The matrix remains an observed-count view, not a statistical benchmark or an
  experiment-design engine.
