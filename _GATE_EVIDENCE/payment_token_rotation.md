# Payment token rotation and revocation

**Date:** 2026-12-10
**Branch:** `feat/payment-token-rotation` (base `develop` `36c0825`)
**Scope:** close the static-token limitation of the payment caller identity
work. Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

**Superseded in part 2026-12-11:** the legacy shared token is disabled unless
`ASL_ALLOW_LEGACY_PAYMENT_BEARER=true`; rotation still applies to all configured
tokens. See `_GATE_EVIDENCE/legacy_payment_token_lockdown.md`.

## What changed

- `services/payment_simulator/app.py`: each caller token env
  (`ASL_PAYMENT_API_TOKEN`, `ASL_PAYMENT_MCP_TOKEN`,
  `ASL_PAYMENT_INTERNAL_TOKEN`) now accepts comma-separated values, enabling
  rotation (add the new token, deploy, remove the old). Ambiguity is detected
  per token value: a value shared across two callers still fails closed with
  `PAYMENT_AUTH_AMBIGUOUS`, while a repeated value within one caller is
  harmless. A new `ASL_PAYMENT_REVOKED_TOKENS` comma-separated deny list is
  checked (constant-time) before matching; a revoked token is 401 even if it is
  still configured.
- `.env.example`: documents rotation and the revoked list.
- `tests/unit/test_payment_caller_auth.py`: an autouse env cleanup plus tests
  for comma-separated rotation, revocation winning over configuration, and
  duplicates within one caller.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/unit/test_payment_caller_auth.py -q` | 6 passed in 3.07 s |
| `uv run pytest tests/integration/test_payment_internal_auth.py -q` | 4 passed in 8.42 s |
| `uv run pytest -q` | 531 passed, 5 warnings in 946.79 s |
| ruff / format / mypy | exit 0 |

## Limits

- Rotation is configuration-driven; there is no control-plane API to rotate or
  revoke tokens, and no expiry/rotation schedule.
- The revoked list is a static env deny list, not a persisted revocation feed.
- Tokens remain static bearer values; there is no mTLS, per-route identity
  beyond channel registration, and identity is not persisted in evidence rows.
- Comma-separated tokens must not contain commas; values are opaque strings.
