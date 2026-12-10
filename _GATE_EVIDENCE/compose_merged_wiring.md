# Merged Compose wiring assertions

**Date:** 2026-12-10
**Branch:** `feat/compose-merged-tests` (base `develop` `598205c`)
**Scope:** close the test gap that `test_compose_isolation.py` only parsed YAML
text; the overlay merge and service wiring were exercised only by the real-stack
CI job. Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `tests/integration/test_compose_isolation.py`: a `_merged_compose()` helper
  runs `docker compose --env-file .env.example -f infra/compose.dev.yml -f
  infra/compose.provider-isolated.yml config --format json` and the two new
  tests assert the resolved configuration:
  - API runs the `database` profile with an admin URL; the payment service
    receives the same per-service API/MCP tokens as the API/MCP services, and
    each of those services does not receive the other's token.
  - The proxy receives `http://api:8080` as the evidence URL and the same
    evidence token as the API.
  - Provider-consumer URLs point at `postgres_provider` for payment, the MCP
    read model and the API admin URL; `postgres_provider` is on `asl-payment`.
- The helper skips with a clear message when the Docker CLI is absent or the
  config command fails; it never silently passes.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/integration/test_compose_isolation.py -q` | 7 passed in 5.01 s |
| ruff / format / mypy | exit 0 |

The full suite and CI run the same tests; on hosts without Docker they skip
rather than pass vacuously.

## Limits

- `docker compose config` resolves and validates the Compose model but does not
  start containers; runtime behavior remains covered by the real-stack job and
  the compose smoke.
- Assertions cover the two overlay files in this repository; new overlays must
  extend the command.
