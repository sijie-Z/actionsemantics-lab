# Identity and component capability side channel

**Date:** 2026-12-11
**Branch:** `feat/identity-side-channel` (base `develop` `cf5b6f5`)
**Scope:** post-gate hardening P1-3 from the external review. Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`; this changes how the harness transports identity,
not any gate verdict.

## Problem

The worker injected `asl_run_id`, `asl_attempt_id`, `asl_request_id`,
`asl_logical_action_id`, `asl_component_url` and `asl_component_token` into MCP
tool arguments. The reference server accepted them, but a third-party tool with
`additionalProperties: false` would reject the call, the tool schema was
polluted with harness fields, and the component capability was model-visible
input. This contradicted `agent_adapter_spec.md` §5 and PRD FR-015.

## What changed

- `services/runtime/mcp_identity.py`: one namespaced, non-sensitive identity
  fragment (`asl/run_id`, `asl/logical_action_id`, `asl/attempt_id`,
  `asl/request_record_id`) with strict string filtering. Capabilities are not
  representable in this module.
- `services/worker/runner.py`: all identity is passed through the MCP SDK's
  `call_tool(..., meta=...)`, which becomes JSON-RPC `params._meta`. Business
  arguments now contain exactly the Scenario's fields plus the per-attempt
  idempotency key; the component URL/token are no longer arguments.
- `services/mcp_refund_server/app.py`: `issue_refund`, `get_refund_status` and
  `get_refund_summary` read identity from `ctx.request_context.meta`. Their
  advertised input schemas contain no `asl_*` fields. A new authenticated
  `POST /internal/v1/run-context` route accepts `{run_id, evidence_url, token}`
  with `Authorization: Bearer ASL_MCP_CONTROL_TOKEN` (503 when unconfigured,
  401 on mismatch, 422 on an invalid evidence URL), stores the run-scoped
  capability in process memory with a TTL, and returns no token.
- `services/api/app.py`: after minting component capabilities, the control
  plane registers the `mcp_server` capability with the target over that
  channel (best effort; a third-party target without the route simply runs
  without component evidence). Registration uses `issued["token"]`; the Oracle
  and provider tokens never go to the target.
- `services/proxy/app.py`: the request-record id comes from the internal
  header or `params._meta["asl/request_record_id"]`; the old
  `params.arguments.asl_request_id` fallback is removed. Business parameters
  are still never rewritten.
- Compose and `.env.example` add `ASL_MCP_CONTROL_TOKEN`; the integration
  fixture sets a test value shared by the API and the in-process MCP server.

## Verification

| Check | Result |
|---|---|
| `pytest` identity/proxy/worker unit subset (`test_mcp_identity`, `test_proxy_helpers`, `test_mcp_producer_evidence`, `test_llm_runner`, `test_worker_concurrent`) | 31 passed in 4.36 s |
| `test_component_evidence_originates_from_mcp`, `test_inproc_proxy_events_link_to_the_request_record` | 2 passed in 62.02 s |
| `test_mcp_tool_schema` (schema has no `asl_*`; business-only call succeeds) | 2 passed in 6.20 s |
| `test_gate4_sdk_header_mismatch`, `test_run_db_isolation` | 2 passed in 16.04 s |
| `ruff check` on changed services/tests | All checks passed |
| `mypy` on changed services | Success: no issues found in 6 source files |

## Limits

- `params._meta` is protocol metadata, not authentication. A third-party target
  may ignore it; correlation then falls back to Proxy request records and
  Contract/Oracle linkage, with the existing `CONTRACT`/`HEURISTIC`/`UNKNOWN`
  confidence labels.
- The control channel is implemented by the reference MCP server only. It is a
  server-to-server bearer surface (`ASL_MCP_CONTROL_TOKEN`), not a per-run
  capability; the run-scoped token itself is stored in process memory and
  expires with `ASL_MCP_RUN_CONTEXT_TTL_SECONDS` (default 24 h, clamped to 7 d).
- No automatic revocation at run finalization: late provider/Oracle evidence
  must remain deliverable. The `mcp_server` capability keeps its existing
  60-second post-finalization grace plus TTL.
- A multi-replica reference server would need shared storage for the run
  context; the current topology runs one reference server process.
- Logs never contain the capability or control token; the registration body is
  not logged.
