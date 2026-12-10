# Proxy request-record-level correlation

**Date:** 2026-12-10
**Branch:** `feat/proxy-request-correlation` (base `develop` `5c1ce8c`)
**Scope:** close the remaining correlation bullet of gap #8: proxy events now
link to the worker's MCP request records. Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `services/proxy/app.py`: each request derives an MCP request record id from
  `X-ASL-Request-Record-Id` (standalone clients) or, for product runs, from the
  JSON-RPC `params._meta["asl/request_record_id"]` identity key; both are
  UUID-validated. Every emitted event carries `mcp_request_record_id` when
  known. The internal `x-asl-run-id` and `x-asl-request-record-id` headers are
  stripped from the forwarded request so they never reach the MCP server.
- `services/worker/runner.py`: identity (`asl/run_id`, `asl/attempt_id`,
  `asl/request_record_id`, `asl/logical_action_id`) is sent as JSON-RPC
  `params._meta`, never as business tool arguments. The run-scoped component
  capability is registered over the authenticated control channel instead.
- `services/worker/store.py`: `find_mcp_request_id(run_id, jsonrpc_request_id)`
  resolves a record by wire id as a fallback.
- `services/api/app.py`: the in-process `proxy_event_sink` validates an
  event-provided record id belongs to the run, otherwise falls back to the
  JSON-RPC id lookup, then persists `mcp_request_record_id`. The standalone
  ingest endpoint accepts an optional record id, validates it with
  `mcp_request_exists`, and returns 422 for an unknown/foreign id.
- Tests: proxy event payload carries the header value; the store lookup and
  ingest path are covered; an end-to-end scenario with a proxy fault asserts
  every `tools/call` `proxy.request.received` event carries the worker's
  request record.

## Verification

| Check | Result |
|---|---|
| Proxy/correlation targeted tests (`test_proxy_evidence_forwarding`, `test_proxy_evidence_forwarder`, `test_proxy_evidence_ingest`) | 10 passed in 21.41 s |
| Proxy/scenario regressions (`test_gate2`, `test_batch4_scenarios`) | 26 passed in 121.45 s |
| `uv run pytest -q` | 515 passed, 5 warnings in 1408.62 s |
| ruff / format / mypy | exit 0 |

## Limits

- Handshake requests (initialize, tools/list) have no request record and stay
  unlinked; only `tools/call` events correlate.
- Standalone callers must send the header or include the
  `asl/request_record_id` key in `params._meta`; the JSON-RPC-id fallback only
  matches when the wire id equals the stored id, which the MCP SDK generally
  assigns itself.
- Historical events are not backfilled; correlation applies to new events.
- The record id is validated against the run, but the proxy does not
  authenticate the caller's claim beyond that membership check.
