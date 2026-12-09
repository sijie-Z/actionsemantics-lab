# Standalone proxy run-scoped evidence (gap #8 / FR-021)

**Date:** 2026-12-10
**Branch:** `feat/proxy-evidence-ingest` (base `develop` `8098366`)
**Scope:** proxy-originated evidence from the standalone Compose proxy. Product
runs already record in-process proxy events through `event_sink`; the standalone
proxy had no path to the control event store. Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `services/proxy/evidence.py` (new): `EvidenceForwarder` — a bounded
  (1000-event) queue on a daemon thread posts events to
  `POST {ASL_PROXY_EVIDENCE_URL}/internal/runs/{run_id}/proxy-events` with
  `Authorization: Bearer {ASL_PROXY_EVIDENCE_TOKEN}`, a 2 s timeout, and
  best-effort semantics (failures are dropped; the request never blocks).
  `PROXY_EVENT_TYPES` is the allowlist; `valid_run_id` accepts only UUIDs.
- `services/proxy/app.py`: `build_proxy_app` accepts an optional forwarder; when
  `ASL_PROXY_EVIDENCE_URL` and `ASL_PROXY_EVIDENCE_TOKEN` are both set it builds
  one. `handle_mcp` reads `X-ASL-Run-Id` into a context variable (concurrency
  safe) and every `emit()` forwards the event for that run. Requests without
  the header forward nothing.
- `services/api/app.py`: `POST /internal/runs/{run_id}/proxy-events` (202) with
  a **separate** bearer (`ASL_PROXY_EVIDENCE_TOKEN`, constant-time compare,
  503 when unconfigured, 401 otherwise), run existence check, event-type
  allowlist, attributes must be an object, serialized size ≤ 4096 bytes, then
  `RunStore.append_event(source_component="proxy", attempt_origin="PROXY_FAULT",
  confidence="HIGH")`.
- Compose: the proxy receives `ASL_PROXY_EVIDENCE_URL` (default
  `http://api:8080`) and the token; the API receives the token; `.env.example`
  documents both. `docs/04_api/openapi.yaml` documents the endpoint with a new
  `ProxyEvidenceBearer` scheme (19 paths).

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/unit/test_proxy_evidence_forwarder.py tests/protocol/test_proxy_evidence_forwarding.py -q` | 6 passed in 2.55 s |
| `uv run pytest tests/integration/test_proxy_evidence_ingest.py -q` | 4 passed in 14.77 s |
| `uv run pytest -q` | 490 passed, 5 warnings in 771.56 s |
| `docker compose ... config --quiet` (both files) | exit 0 |
| `validate_specs.py` | ALL STATIC CHECKS PASSED; OpenAPI 19 paths |
| ruff / format / mypy | exit 0 |

The integration tests cover: persistence with source component `proxy` and
attributes, 503 when the token is unconfigured, 401 for missing/wrong/control
tokens, 404 unknown run, 422 unsupported type or non-object attributes, 413
attributes over 4 KiB.

## Limits

- Forwarding is best-effort: the queue drops events when full or on transport
  failure; no retry or acknowledgment exists.
- Run identity is a caller-provided `X-ASL-Run-Id`; direct clients that do not
  send it produce no standalone-proxy evidence. The in-product path still uses
  the in-process proxy and its direct sink.
- The standalone proxy still has no per-run fault configuration and no GET
  back-channel; responses remain buffered. Request-record-level correlation is
  unchanged.
- Evidence ordering is per-connection queue order, not a global sequence; the
  control store assigns sequence numbers at ingest.
