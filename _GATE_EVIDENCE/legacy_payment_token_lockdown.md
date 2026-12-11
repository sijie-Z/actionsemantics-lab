# Legacy payment token lockdown

**Date:** 2026-12-11
**Branch:** `feat/legacy-token-lockdown` (base `develop` `3ff8749`)
**Scope:** post-gate hardening follow-up from the external review (item 7).
Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## Problem

The shared `ASL_PAYMENT_INTERNAL_TOKEN` was accepted on every Payment Simulator
`/internal/*` route, including evidence-channel registration, and both clients
fell back to it when their per-service token was blank. Compose published a
default legacy value. That left a broad, static, unscoped secret in the product
topology after per-service tokens were introduced.

## What changed

- `services/runtime/component_evidence.py`: `legacy_payment_token_enabled()`
  reads `ASL_ALLOW_LEGACY_PAYMENT_BEARER` (truthy values only) and
  `legacy_payment_token()` returns the legacy value only when enabled.
- `services/payment_simulator/app.py`: `_configured_caller_tokens()` omits the
  legacy caller entirely unless the flag is true. A legacy bearer presented
  while disabled is simply unknown and returns 401. Channel registration now
  accepts **only** the `api` caller; MCP and legacy callers get 403 with
  "only the control API token may register evidence channels".
- `services/api/app.py` and `services/mcp_refund_server/app.py`: the legacy
  fallback is used only when the flag is enabled. With per-service tokens
  configured (Compose and tests), the clients never consult the legacy value.
- `infra/compose.dev.yml`: the payment service no longer receives
  `ASL_PAYMENT_INTERNAL_TOKEN`. Compose uses `ASL_PAYMENT_API_TOKEN` for the
  API and `ASL_PAYMENT_MCP_TOKEN` for the MCP server.
- `.env.example` and the operations docs mark the legacy token as disabled by
  default and document the explicit opt-in.
- Test fixtures set both per-service tokens; direct payment calls use the API
  token. A fixture clears the opt-in flag so the suite exercises the default.

## Verification

| Check | Result |
|---|---|
| `tests/unit/test_payment_caller_auth.py` (identification, default-off, non-truthy flags, rotation, revocation, ambiguity) | 11 passed in 3.75 s |
| `tests/integration/test_payment_internal_auth.py` (default-off 401, opt-in 200, legacy registration 403, existing API/MCP scoping) | 6 passed in 3.55 s |
| Token-affected integration suite (auth, compose, provider hardening/outbox, gate2/3/4) | 56 passed in 69.06 s |
| Executor/Oracle/crash regression subset | 42 passed in 235.13 s |
| `ruff` / `mypy` on changed services/tests | clean |

## Limits

- When explicitly enabled, the legacy token can still create, cancel and query
  jobs; it cannot register evidence channels. This is a compatibility window,
  not a recommended deployment mode.
- Tokens remain static bearer values with comma-separated rotation and a deny
  list; there is no expiry, API-driven rotation or mTLS.
- The opt-in flag is process-wide, not per-route or per-run.
- Compose no longer supplies the legacy token, but an operator can still add
  `ASL_ALLOW_LEGACY_PAYMENT_BEARER=true` and the legacy value with an override
  file; that choice is visible in the environment.
