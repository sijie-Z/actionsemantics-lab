# Run-scoped Oracle evidence

**Branch:** `feature/run-scoped-oracle`
**Issue:** #33

## What changed

- `provider.refund_jobs` and `provider.refund_effects` now carry an optional
  `run_id` control-plane correlation column (Alembic `0004_run_scoped_effects`).
- The worker passes the run id through the reference MCP tool to the local
  Payment Simulator; the value is not a business idempotency key and is not
  exposed to an Agent. Since 2026-12-11 it travels in JSON-RPC `params._meta`
  rather than as a tool argument (`_GATE_EVIDENCE/identity_side_channel.md`).
- `OracleReader.snapshot(..., run_id=...)` filters both jobs and effects to the
  requested run. When `run_id` is omitted, the historical case-wide read remains
  available for legacy fixtures and direct tests.
- The read-only Oracle column grants include the new columns; no Oracle
  credentials are shared with the Agent/Proxy/MCP server.
- Reports and evidence already use the recorded baseline/final snapshots; those
  snapshots now carry run-scoped counts.

## Verification

```text
uv run pytest -q
173 passed in 131.70s
```

`tests/integration/test_gate5.py` now asserts that a run-scoped snapshot sees
one effect and a random run scope sees zero/UNKNOWN, using the same case/order.

## Changed-payload retry (same run)

- `retry_with_changed_effect_payload` is now an executable same-key attempt
  fault: attempt 2 keeps the idempotency key and changes the amount by
  `params.amount_delta_minor` (default -1, still within the requested refund).
- The provider returns `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH`; the worker records
  the second attempt/response and the final Oracle delta remains one effect.
- New integration test covers the domain-error evidence and run-scoped count.

## Remaining

- The physical database is still shared (documented MVP limitation); this is
  logical run scoping, not a separate database per run.
- Read-model rows remain case-scoped because the synthetic read model is a
  case-level projection; effect/job evidence is run-scoped.
- Pytest export reproduction is addressed in `export_reproduction.md`; Proxy-originated
  coverage remains partial.
