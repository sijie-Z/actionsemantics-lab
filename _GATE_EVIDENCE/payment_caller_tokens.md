# Payment per-caller identity (gap register #7)

**Date:** 2026-12-09
**Branch:** `feat/payment-caller-tokens` (base `develop` `680ac30`)
**Scope:** narrow the payment-boundary gap where one shared static bearer was
used by the Control API and the MCP server with no caller identity. Not a Gate;
Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

**Superseded in part 2026-12-11:** the legacy shared token is now disabled
unless `ASL_ALLOW_LEGACY_PAYMENT_BEARER=true`, Compose no longer supplies it,
and only the API caller may register evidence channels. See
`_GATE_EVIDENCE/legacy_payment_token_lockdown.md`.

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
| `uv run pytest tests/unit/test_payment_caller_auth.py tests/integration/test_payment_internal_auth.py -q` | 7 passed (caller identification, wrong 401, unconfigured 503, duplicate-token ambiguity, both tokens on refund creation, MCP channel rejection) |
| `uv run pytest -q` | 471 passed, 5 warnings in 1116.32 s (exclusive rerun) |
| `ruff` / `format` / `mypy` | exit 0 (117 files) |
| `pnpm lint` / `prettier --check` | exit 0 |

**Disclosed intermediate suite failure.** The first exclusive run passed all
471 tests but ended with two **teardown** errors: in-process fixture uvicorn
servers did not stop within the 5 s shutdown timeout while a payment read-model
sweeper was still running. This batch raises the test-server shutdown timeout to
30 s; the rerun is recorded above. No test assertion failed.

## Independent review

**Verdict: PASS** at `d80dba7af9175bab896e00e023c9e5348e1113de`, from a fresh
SSH clone (clean before/after; composite diff 12 files). The reviewer ran
manifest-first validators (1045 files), the targeted auth tests (6 passed then),
62 adversarial live-HTTP probes (missing/Basic/bare/unknown bearers, all three
tokens on create/jobs, MCP 403 and API/legacy pass on channel registration,
capability still required, no token in logs), pnpm lint/web tests/build/BFF e2e,
and an exclusive full suite: **471 passed, 5 warnings in 665.13 s**; ruff/format/
mypy exit 0. It confirmed the client precedence/fallback and Compose env wiring
statically.

Its two findings are fixed in this commit:

- **Duplicate token values** made the caller depend on order (api==mcp →
  mcp; legacy==any → unrestricted legacy). The auth now fails closed with
  `PAYMENT_AUTH_AMBIGUOUS` when configured values are not distinct; a unit test
  covers it, and `.env.example` requires distinct values.
- **Whitespace-only per-service tokens** suppressed the legacy fallback in both
  clients; the clients now strip before deciding to fall back.

The baseline unconfigured-503 test now deletes all three token variables. A
delta re-check of these fixes runs after this commit.

## Limits

- Tokens remain static bearer values and must be distinct; duplicate values fail closed. There is no rotation, revocation list,
  per-route identity beyond channel registration, or mTLS. A holder of one
  service token can still call the shared refund/job routes.
- The legacy shared token is accepted by design for compatibility and has no
  scope restriction; deployments should leave it blank.
- Caller identity is used for authorization and request state; it is not
  persisted in provider evidence rows.
- Compose separates services by network, but that is not cryptographic
  identity.
