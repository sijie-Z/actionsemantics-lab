# Internal run-proxy hop streams responses

**Date:** 2026-12-10
**Branch:** `feat/run-proxy-streaming` (base `develop` `8802745`)
**Scope:** close the buffered-hop bullet of gap #8: the Control API's internal
run-proxy route read the whole proxy response (`client.post` +
`Response(content=upstream.content)`), so worker calls through a run proxy saw
SSE only after completion. Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `services/api/app.py`: `POST /internal/run-proxy/{run_id}/mcp` now builds the
  request with `client.send(..., stream=True)` and returns a
  `StreamingResponse` whose generator forwards `aiter_raw()` chunks and closes
  the upstream response and the ASGI-bound client in `finally`. Upstream
  response headers are forwarded except hop-by-hop/framing and content-type
  (the last becomes the response media type). Client cancellation closes the
  inner client and propagates to the proxy/upstream.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/integration/test_batch4_scenarios.py -q` (exercises the run proxy) | 4 passed in 64.31 s |
| `uv run pytest tests/integration/test_gate7_concurrent.py -q` | 2 passed in 16.60 s |
| `uv run pytest -q` | 528 passed, 5 warnings in 1286.43 s |
| ruff / format / mypy | exit 0 |

Note: an earlier combined two-file gate7 run took 56 minutes with one failure
and one error; the same file passed alone in 16.60 s and the full suite passed,
so that run was environmental, not the streaming change.

## Limits

- No direct time-to-first-byte assertion on the internal hop was added; the
  Gate 2 protocol tests assert incremental SSE at the proxy, and the batch4
  scenarios exercise the hop end to end.
- The hop still reads and validates the request body up front (bounded at
  2 MiB); only responses are streamed.
- Provider-side abandonment after a killed worker remains outside this hop
  (documented in the worker-crash evidence).
