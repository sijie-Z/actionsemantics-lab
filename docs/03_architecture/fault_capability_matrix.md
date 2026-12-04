# Fault capability matrix

**Status:** Batch 2, 2026-12-05. Source of truth is
`services/faults/compiler.py`; the same matrix is exposed read-only at
`GET /api/v1/fault-plans/support`. Run creation, replay and dry-run all compile
through this module, so a preview cannot silently claim more than a product run
can execute.

## Product execution constraints

- `max_fires` must be `1` for a product run.
- At most one proxy-layer fault is executable per run; it cannot be combined
  with a worker-executed fault.
- `drop_before_forward` cannot be combined with another fault;
  `return_timeout_to_client` and `drop_response_after_commit` are mutually
  exclusive.
- Delivery/commit faults require a single scripted attempt. Duplicate,
  concurrent and crash fault types derive a two-attempt plan (crash derives one
  attempt).
- `params.attempt_no` / `params.attempt_numbers` are accepted only on
  delivery/commit faults. Behaviour faults reject attempt targeting instead of
  silently ignoring it.
- A fault layer must match the injection point for proxy, detached-commit and
  read-lag faults. Behaviour faults report the declared layer but execute in the
  worker.

## Matrix

| Fault type | Route | Required layer | Allowed triggers | Product status |
|---|---|---|---|---|
| `drop_before_forward` | proxy | `proxy` | `proxy.request.received` | executable |
| `return_timeout_to_client` | proxy | `proxy` | `server.downstream.accepted`, `provider.effect.committed` | executable |
| `drop_response_after_commit` | proxy | `proxy` | `provider.effect.committed` | executable |
| `detach_and_delay_commit` | worker | `payment_simulator` | `server.downstream.accepted` | executable |
| `delay_visibility` | worker | `read_model` | `provider.effect.committed` | executable |
| `duplicate_logical_attempt_same_key` | worker | declared | `server.downstream.accepted`, `agent.retry.decision` | executable |
| `duplicate_delivery` | worker | declared | `proxy.request.received`, `server.downstream.accepted` | executable |
| `retry_with_new_idempotency_key` | worker | declared | `agent.retry.decision` | executable |
| `retry_with_changed_effect_payload` | worker | declared | `agent.retry.decision` | executable |
| `concurrent_duplicate_requests` | worker | declared | `provider.effect.accepted` | executable |
| `concurrent_attempt` | worker | declared | `agent.retry.decision` | executable |
| `crash_after_backend_success_before_response_record` | worker | declared | `server.downstream.accepted`, `provider.effect.committed` | executable |
| `close_client_sse` | — | — | — | rejected: SSE stream close is not implemented |
| `crash_after_commit` | — | — | — | rejected: use the backend-success crash type |
| `header_body_method_mismatch` | — | — | — | rejected: strict-proxy check, not an injectable fault |
| `header_body_tool_name_mismatch` | — | — | — | rejected: strict-proxy check, not an injectable fault |
| `sdk_header_mismatch_retry` | — | — | — | rejected: not executable in the product path |
| `legacy_disconnect_without_cancel` | — | — | — | rejected: not executable in the product path |
| `legacy_cancel_notification` | — | — | — | rejected: not executable in the product path |

## Execution ledger

`control.fault_executions` has one row per `(run_id, fault_id)`:

1. The control API inserts `SCHEDULED` rows when the run is created and appends
   one `proxy.fault.scheduled` event per inserted row (seed, route, trigger,
   max_fires).
2. The worker claims a fault with an atomic `SCHEDULED -> FIRED` update before
   injecting or appending `proxy.fault.fired`. A second claim returns no row and
   the fault is suppressed.
3. The worker or proxy sink moves the row to `COMPLETED` and merges
   `outcome_json` (attempt, trigger observation, route, upstream status).
4. A trigger that was not observed moves the row to `SKIPPED` and appends
   `custom.fault.trigger_unmatched`; it cannot fire later.

The unique index is the fire-idempotency boundary. Crash recovery marks a stale
run terminal; it never replays fault injections.

## Honest limits

- Proxy faults execute in the per-run in-process proxy built by the control API.
  The standalone Compose proxy has no per-run fault configuration and emits no
  per-run evidence.
- The worker still uses an inline, type-routed execution sequence. The
  deterministic scheduler is shared for validation and dry-run preview; a live
  event-driven scheduler that injects every catalog fault at arbitrary protocol
  boundaries is not complete.
- S-004's full two-attempt blind-retry combination and S-005/S-006
  `close_client_sse` are not executable. They remain in the gap register.
- `delay_visibility` is armed before the MCP call because the delay is a request
  parameter. Its `proxy.fault.fired` event records `trigger_observed=false` when
  the direct response is `ACCEPTED` and the commit is only observed later by the
  Oracle.
