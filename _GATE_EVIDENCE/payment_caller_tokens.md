# Payment per-caller identity (gap register #7)

**Date:** 2026-12-09
**Branch:** `feat/payment-caller-tokens` (base `develop` `680ac30`)
**Scope:** narrow the payment-boundary gap where one shared static bearer was
used by the Control API and the MCP server with no caller identity. Not a Gate;
Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `services/payment_simulator/app.py` resolves up to three caller tokens per
  request: `ASL_PAYMENT_API_TOKEN` (api), `ASL_PAYMENT_MCP_TOKEN` (mcp) and the
  legacy `ASL_PAYMENT_INTERNAL_TOKEN` (legacy). The bearer is compared with every
  configured token in constant time; the matched caller is stored on
  `request.state.payment_caller` and returned by the dependency. Missing
  configuration is 503, missing/malformed/unknown bearer is 401.
- **Channel-registration scoping:** `PUT /internal/runs/{run_id}/evidence`
  rejects the MCP caller with 403, so only the control plane (API or legacy) can
  register evidence channels. All other internal routes accept API/MCP/legacy.
- The Control API client sends `ASL_PAYMENT_API_TOKEN` (legacy fallback); the MCP
  refund server sends `ASL_PAYMENT_MCP_TOKEN` (legacy fallback).
- Compose passes the API token to the API container, the MCP token to the MCP
  container and both to the payment container; the legacy token remains for
  local scripts. `.env.example` documents the precedence and the channel scope.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/unit/test_payment_caller_auth.py -q` | 2 passed (caller identification, wrong 401, unconfigured 503) |
| `uv run pytest tests/integration/test_payment_internal_auth.py -q` | pending: runs as soon as the concurrent reviewer suite releases the shared database; CI also runs it |
| `uv run pytest -q` | pending: exclusive executor rerun queued behind the reviewer suite; CI runs it too |
| `ruff` / `format` / `mypy` | exit 0 (117 files) |
| `pnpm lint` / `prettier --check` | exit 0 |

## Limits

- Tokens remain static bearer values; there is no rotation, revocation list,
  per-route identity beyond channel registration, or mTLS. A holder of one
  service token can still call the shared refund/job routes.
- The legacy shared token is accepted by design for compatibility and has no
  scope restriction; deployments should leave it blank.
- Caller identity is used for authorization and request state; it is not
  persisted in provider evidence rows.
- Compose separates services by network, but that is not cryptographic
  identity.
