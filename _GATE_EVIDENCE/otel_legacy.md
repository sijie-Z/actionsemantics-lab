# OTel non-identity / legacy compatibility evidence — FR-054, FR-014 / ASL-0404, ASL-0204

**Branch:** `feature/otel-legacy`
**Commit:** `56bf2cc test: cover OTel non-identity and legacy MCP compatibility`
**Date:** 2026-12-04

## OTel trace/span non-identity (FR-054)

- Integration tests insert real events into the control store and query the real
  `/events` and `/timeline` APIs.
- Same `trace_id`/`span_id` across two different `logical_action_id`,
  `attempt_id` and `refund_case_id` values:
  - events remain two rows;
  - the agent lane carries both;
  - the DB shows two distinct logical actions/business identities under one
    trace.
- Same logical action across two different traces:
  - remains one action with two attempts and an explicit parent link.
- Unit test drives the real `build_report()`: two actions sharing one trace plus
  a cross-trace retry produce `attempt_count=3`; trace/span are not report
  identity fields.
- Finding: no production correlation bug; trace/span are stored as nullable
  observation metadata and are not used for grouping.

## Legacy MCP compatibility (ASL-0204)

- Legacy `Client(mode="legacy")` negotiates `2025-11-25` through the Gate 2
  proxy and performs `list_tools` + `echo`.
- Caller cancellation forwards a real `notifications/cancelled` POST through the
  proxy and the upstream handler observes cancellation.
- Documented proxy limitation asserted (not skipped): the proxy implements
  `POST /mcp` only, so legacy GET back-channel/DELETE session termination
  return 405. This is a proxy scope limitation, not an SDK limitation; POST
  request/response and cancellation are covered.

## Verification

```text
uv run pytest -q tests/integration/test_gate7_otel_identity.py tests/unit/test_gate7_otel_identity_report.py tests/protocol/test_gate7_legacy_compat.py
6 passed in 3.17s

combined new + relevant existing suite
36 passed in 58.46s

uv run ruff check .
All checks passed!

uv run ruff format --check .
118 files already formatted

uv run mypy services tests
Success: no issues found in 63 source files
```

GitHub Actions PR #26: 9/9 required checks green, including `real-stack` and
`Analyze (javascript-typescript)`.

## Limitations

- The proxy's legacy GET back-channel and DELETE termination are not implemented;
  405 is asserted as a known limitation.
- No production behavior changed in this iteration.
- The shared local PostgreSQL can be disturbed by parallel agent/test sessions;
  isolated reruns passed.
