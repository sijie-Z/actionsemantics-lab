# Capability revocation in the run detail

**Date:** 2026-12-12
**Branch:** `feat/revocation-ui` (base `develop` `2b9e986`)
**Scope:** expose the operator revocation API (PR #128) in the local workbench.
Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `apps/web/app/runs/[id]/page.tsx`: a new **Capabilities** panel with:
  - a reason field (default `operator revocation`, max 500);
  - an explicit "I understand this cannot be undone" checkbox that gates the
    button;
  - a **Revoke capabilities** action that posts to
    `/runs/{run_id}/capabilities/revoke` with `revoked_by=ui_operator`;
  - a `role="status"` result reporting revoked, already-revoked and missing
    producers.
- `apps/web/lib/allowlist.ts`: the BFF allowlist now permits
  `POST /runs/{uuid}/capabilities/revoke`.
- `apps/web/tests/mock-api.mjs`: returns revoked `mcp_server`, already-revoked
  `payment_simulator` and missing `oracle` for the mock run.
- `apps/web/tests/browser-check.mjs`: asserts the button is disabled until the
  acknowledgement is checked, clicks it, waits for the status message, and
  includes the updated run detail in the axe scan.

## Verification

| Check | Result |
|---|---|
| `pnpm --filter @asl/web browser-check` | passed; acknowledgement gating, POST and status message asserted; axe scan clean |
| `pnpm --filter @asl/web build` | exit 0 |
| `pnpm lint` (prettier + eslint) | exit 0 |
| `pnpm --filter @asl/web test` | 27 passed |

## Limits

- The browser check uses the mock API; the real endpoint is covered by
  `tests/integration/test_capability_revocation.py` (#128).
- Revocation is irreversible in the UI; there is no undo or restore action.
- The action is shown for every run state, including terminal runs, because
  emergency revocation must remain available after finalization.
- `revoked_by=ui_operator` is an operator label, not an authenticated identity;
  the control bearer is the same local single-user token.
- The real-stack UI flow does not click Revoke; it is a destructive action and
  the integration test is the API authority.
