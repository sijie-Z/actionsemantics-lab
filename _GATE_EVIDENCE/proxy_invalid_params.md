# Proxy rejects malformed params as JSON-RPC -32602

**Date:** 2026-12-09
**Branch:** `feat/proxy-invalid-params` (base `develop` `9d753fe`)
**Scope:** a concrete bullet from gap #8: malformed `params` were coerced to
`{}` and forwarded, producing generic upstream errors. Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `services/proxy/app.py`: after parsing, a `params` value that is neither an
  object nor `null` is rejected with a JSON-RPC `-32602` error
  (`"Invalid params: params must be an object"`), emitted as
  `proxy.request.rejected` with `reason=InvalidParams`, and never forwarded.
  `params: null` is still treated as absent for client compatibility.
- `_jsonrpc_error` gained an optional `status_code` (default 400); invalid
  params uses HTTP 200 because the request itself is valid JSON-RPC.
- `proxy.request.rejected` is registered in the event vocabulary:
  `docs/03_architecture/event_catalog.md`, the `event.schema.json` enum and the
  `proxy_design.md` event list. The reviewer found it emitted but unregistered,
  which would have persisted an out-of-schema event in `control.run_events`.
- `tests/protocol/test_gate7_legacy_compat.py`: the new test posts a string
  `params` to a proxy whose upstream is a dead port (proving no forwarding) with
  an event sink, and asserts HTTP 200, id echo, code -32602, the message, and
  exactly one `proxy.request.rejected` event with `reason=InvalidParams`.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/protocol/test_gate7_legacy_compat.py -q` | 4 passed (strengthened test with event sink + dead upstream) |
| `uv run pytest tests/protocol/test_gate7_legacy_compat.py tests/protocol/test_proxy_spike.py -q` | 7 passed in 39.82 s |
| `ruff check` / `format` / `mypy` | exit 0 (117 files) |
| `uv run pytest -q` | CI runs it (host DB occupied by the a11y reviewer) |

## Independent review

The first review returned **FAIL** on one repository-contract defect: the
`proxy.request.rejected` event was emitted and persisted by the proxy event
sink but was absent from the event catalog and schema enum (which validate
`custom.*` names), so a run could store an out-of-vocabulary event. This commit
registers it in the catalog, schema and design doc, and strengthens the test to
assert the event through a sink and non-forwarding through a dead upstream.

The delta at `d0d7ac6` is **PASS**: the event validates as
`SCHEMA_ACCEPTED proxy.request.rejected`; the strengthened test passes in the two
protocol files (7 passed in 66.29 s); manifest/commit validators and
`sha256sum -c` pass; ruff/format/mypy clean. The reviewer independently
confirmed the original behavior with a live script (string/array/number/boolean
params -> -32602 over HTTP 200, zero upstream requests; null/omitted/{} forwarded
once) and that other `_jsonrpc_error` sites still default to HTTP 400. Its
original full suite was 472 passed with one environmental `ReadTimeout` flake
that passed isolated. Artifacts: `proxy_review_d0d7ac6_*`.

## Limits

- `null` params are still accepted as absent.
- The other gap #8 bullets remain: the standalone proxy still has no per-run
  SSE timeline/evidence scope or request-record-level correlation, and some
  cancellation/cleanup paths are unchanged.
- Only the POST `/mcp` path is covered; GET/DELETE remain 405 by design.
