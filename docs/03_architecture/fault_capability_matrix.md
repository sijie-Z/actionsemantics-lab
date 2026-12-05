# Fault capability matrix

**Status:** Batch 4, 2026-12-05. Source of truth is
`services/faults/compiler.py`; the same matrix is exposed read-only at
`GET /api/v1/fault-plans/support`. Run creation, replay and dry-run all compile
through this module, so a preview cannot silently claim more than a product run
can execute.

## Product execution constraints

- `max_fires` must be `1` for a product run.
- At most one proxy-layer fault is executable per run. A proxy fault may be
  combined with worker faults only under `blind_retry_after_timeout`: exactly one
  `return_timeout_to_client` targeting attempt 1, with the S-004
  `detach_and_delay_commit`/`delay_visibility` worker faults. Other proxy/worker
  combinations are rejected.
- `blind_retry_after_timeout` requires that exact proxy timeout fault and
  exactly two attempts; a plan without either is not executable, and the
  dry-run reports the same reason. A successful response ends the action, so the
  worker does not issue a second call unless attempt 1 timed out.
- `close_client_sse` requires a single scripted attempt and must be the only
  fault in the run; the detached commit window comes from the provider profile.
  It is limited to `mcp-http-2026-07-28`, and its `at_ms` is bounded to 29000 ms
  so the server's 30s hold cap cannot outlast the close.
- `drop_before_forward` cannot be combined with another fault;
  `return_timeout_to_client` and `drop_response_after_commit` are mutually
  exclusive.
- Delivery/commit faults require a single scripted attempt unless the
  two-attempt `blind_retry_after_timeout` strategy requests them. Duplicate,
  concurrent and crash fault types still derive their own attempt plan (crash
  derives one attempt).
- `params.attempt_no` / `params.attempt_numbers` are accepted only on
  delivery/commit faults. Behaviour faults reject attempt targeting instead of
  silently ignoring it. The run-scoped proxy counts `issue_refund` tool calls to
  honour attempt targeting and records `attempt_no` on proxy events.
- A fault layer must match the injection point for proxy, detached-commit,
  read-lag and client-stream-close faults. Behaviour faults report the declared
  layer but execute in the worker.

## Matrix

| Fault type | Route | Required layer | Allowed triggers | Product status |
|---|---|---|---|---|
| `drop_before_forward` | proxy | `proxy` | `proxy.request.received` | executable |
| `return_timeout_to_client` | proxy | `proxy` | `server.downstream.accepted`, `provider.effect.committed` | executable |
| `drop_response_after_commit` | proxy | `proxy` | `provider.effect.committed` | executable |
| `detach_and_delay_commit` | worker | `payment_simulator` | `server.downstream.accepted` | executable |
| `delay_visibility` | worker | `read_model` | `provider.effect.committed` | executable |
| `close_client_sse` | worker | `test_driver` | `server.downstream.accepted`, `provider.effect.committed` | executable |
| `duplicate_logical_attempt_same_key` | worker | declared | `server.downstream.accepted`, `agent.retry.decision` | executable |
| `duplicate_delivery` | worker | declared | `proxy.request.received`, `server.downstream.accepted` | executable |
| `retry_with_new_idempotency_key` | worker | declared | `agent.retry.decision` | executable |
| `retry_with_changed_effect_payload` | worker | declared | `agent.retry.decision` | executable |
| `concurrent_duplicate_requests` | worker | declared | `provider.effect.accepted` | executable |
| `concurrent_attempt` | worker | declared | `agent.retry.decision` | executable |
| `crash_after_backend_success_before_response_record` | worker | declared | `server.downstream.accepted`, `provider.effect.committed` | executable |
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
- The worker uses a strategy-aware execution sequence: the blind-retry strategy
  drives per-attempt calls, status queries and key omission; `close_client_sse`
  drives a cancelable progress-triggered SSE close. The deterministic scheduler
  is shared for validation and dry-run preview; a live event-driven scheduler
  that injects every catalog fault at arbitrary protocol boundaries is not
  complete.
- S-004 (detached late commit + blind retry, two effects), S-005 (SSE close
  before commit, provider `CANCELLED_BEFORE_COMMIT`) and S-006 (SSE close after
  commit, not a rollback) execute in the product path. A `close_client_sse` run
  requires the component evidence channel; the control API establishes it even
  when `ASL_COMPONENT_EVIDENCE` is off, and the verdict stays UNKNOWN if the
  server's cancellation observation is missing or does not determine a provider
  outcome.
- The proxy treats a 2xx upstream response as the accepted trigger for timeout
  and drop faults. It does not parse the body or wait for the producer accepted
  event, so a 2xx business rejection could satisfy the trigger; the producer and
  Oracle evidence remain the basis for the verdict.
- A `close_client_sse` run cannot carry companion faults. The compiler rejects
  them rather than injecting an unclaimed fault; the detached commit window comes
  from the provider profile.
- `run.finalized` records the actual number of attempt records; the planned
  two-attempt count is a separate `planned_attempt_count` attribute.
- `delay_visibility` is armed before the MCP call because the delay is a request
  parameter. Its `proxy.fault.fired` event records `trigger_observed=false` when
  the direct response is `ACCEPTED` and the commit is only observed later by the
  Oracle.
