# Proxy-originated product evidence — audit blocker batch

**Branch:** `feature/proxy-evidence`
**Issue:** #33

## What changed

- `services/proxy/app.py` can accept a structured `event_sink`. Proxy events are
  emitted by the proxy handler itself (`proxy.request.received`,
  `proxy.headers.validated`, `proxy.fault.fired`, `proxy.response.completed`,
  `proxy.response.dropped`, `client.timeout.observed`,
  `proxy.client_stream.closed`), with fault id/type and
  `execution_origin="PROXY"`.
- Product runs with a proxy-layer fault (`drop_before_forward`,
  `return_timeout_to_client`, `drop_response_after_commit`) now create a
  run-scoped in-process proxy. The worker calls the run-scoped route; the proxy
  records its own events under `source_component="proxy"`.
- Proxy faults are scoped to `tools/call` so MCP discovery is not dropped.
- The worker does not synthesize these proxy events. On a proxy transport
  failure it takes the run-scoped final Oracle snapshot and derives the verdict
  from the delta; drop-before-forward uses the proxy dispatch fence and
  `NOT_DISPATCHED`. Nonterminal evidence remains UNKNOWN.
- A proxy-layer fault cannot be combined with another executable fault; the API
  rejects that combination with 422 before creating a run.

## Verification

```text
uv run pytest -q
173 passed in 132.12s

uv run ruff check .
All checks passed!

uv run mypy services tests
Success: no issues found in 72 source files
```

`test_run_executor_faults.py` now asserts:
- the proxy records `proxy.fault.fired` with `execution_origin=PROXY`;
- drop PASS/FAIL is driven by the declared expected zero/one effect;
- response loss records the proxy canonical event and does not fabricate a
  worker `server.execution.accepted` response;
- mixing proxy and non-proxy faults is rejected with 422.

## Limitations (not claimed)

- The product path runs the proxy in the API process, not as the standalone
  Compose proxy service, and buffers the response for the internal route. This
  is adequate for the controlled proxy-fault subset, not a general streaming
  proxy claim.
- Proxy events are run-scoped but not linked to an attempt/request ID because
  the MCP client cannot carry custom headers through this path.
- No normal (fault-free) product run is routed through the proxy.
- The standalone proxy service remains the Gate 2 implementation and is covered
  by its own tests.
