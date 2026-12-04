# Oracle service isolation evidence — NFR-002

**Branch:** `feature/oracle-isolation`
**Commit:** `4ed7f96 feat(oracle): isolate Oracle behind a local HTTP service`
**Date:** 2026-12-04

## What changed

- New `services/oracle_service` FastAPI app:
  - `GET /health` (unauthenticated);
  - `GET /snapshot?refund_case_id=&run_id=&order_id=`;
  - optional bearer auth via `ASL_ORACLE_SERVICE_TOKEN`, constant-time compare;
  - stable 401/422/503 responses, no DB URL/token/exception text leakage;
  - scoped `PostgresOracleAdapter` is the only Oracle DB reader.
- Compose:
  - `oracle_service` is the only container with `ORACLE_DATABASE_URL`;
  - API/worker use `ASL_ORACLE_ADAPTER=http`,
    `ASL_ORACLE_HTTP_URL=http://oracle_service:58004`,
    shared bearer token and host allowlist;
  - API depends on Oracle service health; oracle service has no published
    port, is internal-network only, non-root/cap-drop/no-new-privileges.
- Rendered Compose check: `api_has_ORACLE_DATABASE_URL=False`,
  `services_with_oracle_url=['oracle_service']`.

## Verification

```text
uv run pytest tests/integration/test_oracle_service.py -q
9 passed in 3.27s

uv run pytest -m integration -q
71 passed in 59.85s

uv run pytest -q
161 passed in 110.60s

uv run ruff check .
All checks passed!

uv run ruff format --check .
128 files already formatted

uv run mypy services tests
Success: no issues found in 69 source files

docker compose -f infra/compose.dev.yml config --quiet
exit 0
```

GitHub CI for this branch is pending; no full Compose stack was started locally.

## Limitations

- Host-run local development may still use the direct PostgreSQL Oracle adapter
  (`ASL_ORACLE_ADAPTER=postgres`); the Compose profile is isolated.
- The Oracle service is local-only and has no mTLS/attestation; it relies on the
  internal Compose network plus optional bearer token.
- Real-stack CI must verify the full HTTP path; this evidence covers isolated
  ASGI tests and rendered Compose config.
