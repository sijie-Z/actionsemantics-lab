# Proxy GET back-channel and DELETE session termination

**Date:** 2026-12-10
**Branch:** `feat/proxy-transport` (base `develop` `348e669`)
**Scope:** close the documented transport gap: the standalone proxy only
handled POST `/mcp`; a legacy session's GET back-channel and DELETE termination
returned 405. Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `services/proxy/app.py`: a new `handle_transport` handles GET and DELETE
  `/mcp`, forwarding them to the upstream with the same header filtering as
  POST (hop-by-hop, framing and internal `x-asl-*` headers stripped), streaming
  the upstream response back (SSE for GET, the termination response for
  DELETE). It emits `proxy.upstream.request.started` and
  `proxy.response.completed` with the HTTP method. Proxy-layer faults target
  JSON-RPC POST semantics and are not injected on these methods, as documented.
- `tests/protocol/test_proxy_transport_passthrough.py` (new): a streaming
  upstream proves GET is forwarded as `text/event-stream`, internal headers do
  not leak (`X-Saw-Run`/`X-Saw-Record` are `none`), and DELETE returns 204.
- `tests/protocol/test_gate7_legacy_compat.py`: the former "GET/DELETE return
  405" limitation test is replaced by the passthrough tests above; the module
  docstring and POST/cancellation assertions are unchanged.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/protocol/test_proxy_transport_passthrough.py tests/protocol/test_gate7_legacy_compat.py -q` | 5 passed in 3.73 s |
| `uv run pytest -q` | 516 passed, 5 warnings in 864.40 s |
| ruff / format / mypy | exit 0 |

## Limits

- Faults are not injected on GET/DELETE; they apply to JSON-RPC POST calls.
- Session semantics (session id, event replay) remain the upstream server's;
  the proxy is transparent and stateless.
- The standalone proxy still has no run-level fault configuration; that
  remains open.
