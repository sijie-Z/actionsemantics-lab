# Generic Oracle adapter evidence — FR-044 / ASL-0405

**Branch:** `feature/oracle-adapter`
**Commits:** `8017c9d feat(oracle): add pluggable Oracle adapter interface` + scope hardening
**Date:** 2026-12-04

## What was added

- `services/oracle/base.py`: `OracleAdapter` protocol with
  `snapshot(refund_case_id, *, run_id=None, order_id=None)`, required snapshot
  keys, outcome/confidence validation, canonical snapshot hashing and
  `unknown_snapshot()`.
- `services/oracle/reader.py`: `PostgresOracleAdapter` (backward-compatible
  `OracleReader`):
  - queries the case first; an `order_id` mismatch returns
    `UNKNOWN` / `ORACLE_SCOPE_MISMATCH`;
  - effect/job queries are fenced by `refund_case_id` + `order_id`;
  - `run_id` is recorded as snapshot scope metadata because the synthetic
    provider ledger has no run_id column.
- `services/oracle/http_adapter.py`: optional local-only HTTP adapter:
  - `GET {base}/snapshot?refund_case_id=...&run_id=...&order_id=...`;
  - host allowlist / loopback policy, no embedded credentials, no redirects,
    `trust_env=False`;
  - malformed/unavailable/different-scope response -> safe `UNKNOWN` snapshot;
  - bearer token never logged or included in snapshots.
- `services/oracle/registry.py`: `ASL_ORACLE_ADAPTER=postgres|http`; unknown
  names fail loudly instead of silently falling back.
- Worker uses one adapter per run for baseline/final; default PostgreSQL path is
  unchanged.
- `.env.example` and `docs/03_architecture/effect_oracle_design.md` document the
  adapter interface, scope and HTTP response contract.

## Verification

```text
uv run pytest tests/unit/test_oracle_adapter.py -q
44 passed in 0.52s

uv run pytest tests/integration/test_gate7_oracle_scope.py -q
2 passed in 1.53s

uv run pytest -m integration -q
56 passed in 34.98s

uv run pytest -m "unit or protocol" -q
71 passed in 44.36s

uv run ruff check .
All checks passed!
```

Unit tests cover registry selection, URL policy, missing/invalid fields, HTTP
status/invalid JSON/transport failures, scope mismatches, token redaction and
UNKNOWN safety. Integration tests cover DB order-scope mismatch and run/order
scope persisted in baseline/final snapshots.

GitHub Actions PR #24: 9/9 required checks green, including `real-stack` and
`Analyze (javascript-typescript)`.

## Limitations

- `run_id` cannot be a provider-ledger SQL filter because the synthetic ledger
  has no run_id column; it is recorded as scope metadata.
- HTTP adapter is synchronous (matching the existing reader) and optional;
  default remains PostgreSQL.
- External HTTP Oracle independence/attestation is an open question, recorded in
  `_orchestrate/06_Post-RC_Open_Questions_GPT.md`.
