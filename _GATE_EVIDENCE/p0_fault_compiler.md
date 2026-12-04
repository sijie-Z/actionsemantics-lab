# P0 batch 2 — fault compiler and execution ledger

**Branch:** `feat/p0-fault-compiler`
**Issue:** #33

## What changed

### One compiler for every consumer

- `services/faults/compiler.py` is the single source of truth for fault
  vocabulary, executable subset, required layer, allowed triggers, `max_fires`,
  attempt targeting, combination rules and proxy/worker routing.
- `POST /runs`, `POST /runs/{id}/replay` and `POST /fault-plans/dry-run` compile
  through it. Replay no longer bypasses trigger/layer/max_fires/attempt
  validation.
- `GET /api/v1/fault-plans/support` exposes the 19-type matrix; the readable
  view is `docs/03_architecture/fault_capability_matrix.md`.
- Dry-run returns `executable`, `reasons`, `attempt_plan` and per-fault
  `support` rows while still simulating event-gated firing. A plan that a
  product run rejects is marked non-executable instead of appearing runnable.
- `DEFAULT_FAULT_DRY_RUN_EVENTS` now includes `agent.retry.decision` and
  `provider.effect.accepted`, so valid retry/duplicate triggers are not reported
  as unmatched by default.

### Fire-idempotent execution ledger

- Migration `0006_fault_execution_ledger` adds a unique `(run_id, fault_id)`
  index and a `(run_id, status)` index to `control.fault_executions`.
- Run creation inserts one `SCHEDULED` row per executable fault and appends one
  `proxy.fault.scheduled` event per inserted row (fault id/type, injection
  layer, route, trigger, max_fires, seed).
- The worker claims a fault with an atomic `SCHEDULED -> FIRED` update before
  injecting or appending `proxy.fault.fired`. A duplicate claim injects nothing.
  The proxy sink completes the row for proxy-executed faults.
- `SKIPPED` records an unobserved trigger and appends
  `custom.fault.trigger_unmatched`; a skipped fault cannot fire later.
- Worker-simulated delivery/commit faults now gate on the observed response:
  `detach_and_delay_commit` requires server acceptance; `delay_visibility`
  records `trigger_observed=false` when only an `ACCEPTED` detached commit was
  observed at injection time; response-loss faults do not fire on a rejected
  response. Behaviour faults are claimed/fired once when attempt 2 is prepared
  (or at the crash point), not merely recorded as attributes.
- Proxy faults respect `max_fires` and only fire on an upstream response that is
  not a 5xx. Proxy event attributes now include `route`, `fire_index` and
  `trigger_observed`.

## Verification

```text
uv run pytest -q --basetemp=.scratch/pytest/b2_full
234 passed in 161.15s

uv run ruff check .
All checks passed!

uv run mypy services tests packages
Success: no issues found in 91 source files

pnpm lint
exit 0

pnpm --filter @asl/web test
20 passed

pnpm --filter @asl/web build
exit 0

docker compose -f infra/compose.dev.yml -f infra/compose.provider-isolated.yml config --quiet
exit 0

uv run --with lxml --with pillow python scripts/validate_specs.py --check-manifest
PASS manifest: 382 files
ALL STATIC SPECIFICATION CHECKS PASSED
```

New tests:

- `tests/unit/test_fault_compiler.py` (32): schema/capability sync, every
  executable type compiles alone, schema-only rejection, layer/trigger/
  max_fires/combination/attempt-target rules, replay proxy rejection, dry-run
  scheduler shape.
- `tests/integration/test_fault_execution_ledger.py` (3): schedule/claim
  idempotency, skipped trigger cannot fire later, one scheduled event.
- `tests/integration/test_gate7_fault_dry_run.py`: mixed plan is marked
  non-executable; schema-only fault is previewed with reasons; support endpoint
  matches the executable subset; `max_fires=2` is non-executable.
- `tests/integration/test_run_executor_faults.py`: proxy drop and worker
  detach/read-lag ledger rows are completed with the correct injection layer and
  seed; replay applies `max_fires`/proxy validation; one fired/scheduled event
  per fault.

The full suite grew from 195 to 234 tests.

## Remaining

- The worker still uses an inline, type-routed execution sequence; a live
  event-driven scheduler that injects every catalog fault at arbitrary protocol
  boundaries is not complete.
- S-004's full two-attempt blind-retry combination and S-005/S-006
  `close_client_sse` remain non-executable and are still in the gap register.
- The standalone Compose proxy has no per-run fault configuration; product proxy
  faults use the in-process proxy.
- `delay_visibility` is armed before the MCP call because the delay is a request
  parameter, so its `trigger_observed` can be false at injection time even when
  the later Oracle checkpoint shows the commit.
