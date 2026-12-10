# FastAPI ↔ OpenAPI route-sync guard

**Date:** 2026-12-10
**Branch:** `feat/openapi-route-sync` (base `develop` `102cba7`)
**Scope:** prevent API documentation drift: a test now asserts every FastAPI
route is documented and every documented route exists. Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `tests/integration/test_openapi_route_sync.py` (new): builds the Control API
  with a dummy `DATABASE_URL` (no connection), normalises `/api/v1/*` paths to
  the spec's server-relative form, and compares the full set of
  `(method, path)` pairs with `docs/04_api/openapi.yaml` in both directions.
- `docs/04_api/openapi.yaml`: documents the two previously missing internal
  routes — `POST /internal/run-events/{run_id}` (component evidence capability)
  and `POST /internal/run-proxy/{run_id}/mcp` (per-run proxy capability) — with
  new `ComponentEvidenceToken` and `RunProxyCapability` apiKey schemes. The spec
  now has 22 paths.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/integration/test_openapi_route_sync.py -q` | 1 passed in 2.55 s |
| `validate_specs.py` | ALL STATIC CHECKS PASSED; OpenAPI 22 paths |
| ruff / format / mypy | exit 0 |

## Limits

- The guard compares paths and methods, not parameters, request bodies or
  response schemas; those remain documented but not machine-checked against the
  app.
- Route introspection requires the app to build; a dummy database URL is used
  because no connection is opened.
- FastAPI's automatic `/docs`, `/redoc` and `/openapi.json` are disabled in the
  product app, so no exclusions are needed beyond `/health` (documented).
