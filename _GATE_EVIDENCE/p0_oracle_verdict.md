# P0 batch 1 — Oracle coverage and verdict authority

**Branch:** `feat/p0-oracle-verdict`
**Issue:** #33

## What changed

### Oracle run coverage is fail-closed

- Run-scoped snapshots now count provider effects/jobs for the same
  case/order whose `run_id` is `NULL`. Any such row makes the snapshot
  `UNKNOWN` with `UNSCOPED_EFFECTS_PRESENT` or `UNSCOPED_JOBS_PRESENT` and
  `evidence_source=oracle.coverage`, even when scoped effects are visible.
  Foreign-run rows are counted separately and are never folded into this run.
- `coverage` is recorded in the snapshot (`scope`, `complete`,
  `scoped_effect_count`, `unscoped_effect_count`, `unscoped_job_count`,
  foreign counts, `reason`).
- `visibility` records the read-model projection separately from the
  authoritative outcome (`VISIBLE`, `PENDING_VISIBILITY`, `NOT_VISIBLE`,
  `STALE`, `UNKNOWN`). `PENDING_VISIBILITY` is now produced:
  - a durable job is `COMMITTED` but its effect row is not visible yet; or
  - a job is `ACCEPTED/IN_PROGRESS` and the read model has not caught up.
- `drop_before_forward` no longer synthesizes `NOT_DISPATCHED`/PASS over an
  Oracle error or incomplete coverage; it preserves the UNKNOWN observation.
- `OracleReader.query_version` is `oracle-refund-v2`; the HTTP adapter carries
  `coverage`/`visibility` through.

### Verdicts are append-only versions

- Migration `0005_run_verdicts` adds `control.run_verdicts`
  (`version`, `status`, `reason`, `oracle_snapshot_id`, `event_watermark`,
  `contract_hash`, `issued_at`, `supersedes_verdict_id`), backfills one v1 row
  per result-bearing run and downgrades historical PASS rows without
  authoritative final evidence.
- `RunStore.finalize_run` writes one version in the same transaction as the
  `control.runs` projection update. A second finalization (contract
  reconciliation) or startup recovery appends a new version and links
  `supersedes_verdict_id`; it never rewrites an older verdict.
- A PASS requires an authoritative final Oracle snapshot
  (`outcome` terminal + `confidence` HIGH/MEDIUM + `link_method`
  EXPLICIT/CONTRACT). Failing that, the effective result is `UNKNOWN`, the run
  row is updated to `UNKNOWN`, and an append-only
  `custom.run.verdict_downgraded` event is written.
- A PostgreSQL trigger (`trg_run_pass_evidence`) enforces the same invariant
  for direct SQL writers and fixtures.
- `GET /runs/{id}` and `GET /runs` expose `verdict_version`/`verdict_id`;
  reports expose `verdict_version`, `query_version`, `snapshot_hash`,
  `coverage` and `visibility`.
- `control.logical_actions.status` now follows non-baseline Oracle
  observations, including `PENDING_VISIBILITY`.

## Verification

```text
uv run pytest -q --basetemp=.scratch/pytest/b1_full
195 passed in 131.28s

uv run ruff check .
All checks passed!

uv run mypy services tests packages
Success: no issues found in 88 source files

pnpm lint
exit 0

pnpm --filter @asl/web test
20 passed

pnpm --filter @asl/web build
exit 0

docker compose -f infra/compose.dev.yml -f infra/compose.provider-isolated.yml config --quiet
exit 0

uv run --with lxml --with pillow python scripts/validate_specs.py
ALL STATIC SPECIFICATION CHECKS PASSED
```

New tests:

- `tests/integration/test_oracle_coverage.py` (5): unscoped effect/job fail
  closed, committed-but-invisible job -> `PENDING_VISIBILITY`, accepted job ->
  `IN_FLIGHT` + `visibility=PENDING_VISIBILITY`, complete run-scoped coverage.
- `tests/integration/test_run_verdicts.py` (5): PASS downgrade without a final
  snapshot, PASS with an authoritative snapshot, reconciliation appends v2,
  trigger downgrades direct SQL PASS, API exposes `verdict_version`.
- `tests/integration/test_run_executor_faults.py`: drop-before-forward over an
  unscoped effect returns `UNKNOWN`, not PASS.

The full suite grew from 184 to 195 tests.

## Remaining

- The default product profile is still the shared database. Unscoped rows are
  now detected and fail closed, but making per-run isolation the default and
  removing direct/unscoped write paths remain open.
- The UI does not yet render verdict versions/history; it reads the latest
  projection.
- Payment service authentication and per-run database isolation defaults remain
  P1/P0 follow-ups.
