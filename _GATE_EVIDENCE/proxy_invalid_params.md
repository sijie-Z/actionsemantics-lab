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
- `tests/protocol/test_gate7_legacy_compat.py`: new test posts a string
  `params` and asserts HTTP 200, id echo, code -32602 and the message.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/protocol/test_gate7_legacy_compat.py -q` | 4 passed in 3.21 s |
| `uv run pytest tests/protocol/test_gate7_legacy_compat.py tests/protocol/test_proxy_spike.py -q` | 7 passed in 35.82 s |
| `ruff check` / `format` / `mypy` | exit 0 (117 files) |
| `uv run pytest -q` | CI runs it (host DB occupied by the a11y reviewer) |

## Limits

- `null` params are still accepted as absent.
- The other gap #8 bullets remain: the standalone proxy still has no per-run
  SSE timeline/evidence scope or request-record-level correlation, and some
  cancellation/cleanup paths are unchanged.
- Only the POST `/mcp` path is covered; GET/DELETE remain 405 by design.
