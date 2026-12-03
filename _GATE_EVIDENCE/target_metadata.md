# Target discovery metadata evidence — FR-003 / ASL-0006

**Branch:** `feature/target-metadata`
**Commit:** `e35bbe8 feat(targets): persist MCP discovery metadata`
**Date:** 2026-12-04

## What was added

- Alembic `0003_target_discovery_metadata` (after `0002_idempotency_case_scope`)
  adds to `control.targets`:
  `server_name`, `server_version`, `protocol_version`,
  `capabilities JSONB DEFAULT '{}'`, `instructions`, `last_seen_at`,
  `last_probe_error`, `probe_count`.
- `database/schema.sql` snapshot updated to match.
- `Repository` target reads return metadata; `record_target_probe()` updates
  discovery fields, stamps `last_seen_at` only on success, clears
  `last_probe_error` on success and increments `probe_count`.
- `POST /api/v1/targets/{target_id}/probe`:
  - bearer auth + public-demo read-only guard;
  - re-validates the stored endpoint with the target policy;
  - connects with `mcp.client.Client(..., mode="auto", read_timeout_seconds=10)`;
  - captures `server_info`, `server_capabilities`, `protocol_version` and
    `instructions`;
  - success returns the updated target; failure persists only the exception
    class name and returns 502 without endpoint/token data.
- Target creation remains fast and probe-free.
- UI target table shows server name/version, protocol, capability keys,
  last-seen, probe count, last probe error and a Probe button.
- BFF allowlist permits only `POST /targets/<uuid>/probe`.

## Verification

```text
uv run pytest tests/integration/test_gate7_target_probe.py -q
3 passed in 4.74s

uv run pytest tests/integration/test_gate6_security.py::test_every_non_health_api_endpoint_requires_401 -q
1 passed in 1.10s

uv run pytest -m integration -q
54 passed in 35.74s

uv run pytest -m "unit or protocol" -q
27 passed in 44.35s

uv run ruff check .
All checks passed!

pnpm --filter @asl/web exec tsc --noEmit
exit 0

pnpm --filter @asl/web test
13 passed

pnpm lint
All matched files use Prettier code style!
```

GitHub Actions PR #21: 9/9 required checks green, including `real-stack` and
`Analyze (javascript-typescript)`.

## Limitations

- Probing is explicit, not automatic on registration or run start.
- A failed probe increments `probe_count` and records the error class while
  retaining the previous successful metadata/last-seen.
- `auth_ref` credentials are not injected into the probe.
- No browser-level test of the target table; TypeScript/build/unit checks only.
