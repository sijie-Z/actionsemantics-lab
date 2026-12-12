# Operator emergency capability revocation

**Date:** 2026-12-11
**Branch:** `feat/capability-revocation` (base `develop` `9d7e8c0`)
**Scope:** post-gate hardening follow-up from the external review (item 9).
Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## Problem

Component capabilities were revoked only by expiry (plus the 60-second
post-finalization grace for `mcp_server`). If a target or provider credential
was suspected compromised, there was no immediate operator action; the only
options were waiting up to the TTL or deleting the run.

## What changed

- Migration `0012_capability_revocation` adds `revoked_at`, `revoked_by` and
  `revoked_reason` to `control.component_capabilities`, with a partial index on
  revoked rows. `database/schema.sql` mirrors it.
- `RunStore.validate_component_capability` now requires `revoked_at IS NULL`.
- `RunStore.revoke_component_capabilities(run_id, producers, revoked_by,
  reason)` updates the selected producers and appends one
  `security.component_capability.revoked` audit event per newly revoked
  producer in the **same transaction**. A repeated call is idempotent: it
  reports `already_revoked` and appends no duplicate event. Missing producers
  are reported as `missing`. Token hashes are never returned or written into
  events.
- `POST /api/v1/runs/{run_id}/capabilities/revoke` (control bearer; public demo
  is read-only) accepts `producers` (omit for all), `revoked_by` and `reason`.
  Unknown producers, an empty list, and unknown runs are 404/422.
- The event catalog and event schema register
  `security.component_capability.revoked`; the OpenAPI spec includes the route.
- Revocation remains **operator-only**: it is never automatic at finalization,
  because late detached-commit and outbox evidence must remain deliverable.
- The run detail exposes the action behind an acknowledgement checkbox, with a
  reason field and a status message (`_GATE_EVIDENCE/capability_revocation_ui.md`).

## Verification

| Check | Result |
|---|---|
| `tests/integration/test_capability_revocation.py` | 3 passed: all producers revoked, ingest 401, three audit events, idempotent second call; one-producer revocation leaves payment/oracle valid; auth/404/422 cases |
| `tests/integration/test_openapi_route_sync.py` | passed with the new route |
| `tests/unit/test_event_vocabulary.py` | passed with the new event type |
| Combined run (revocation + route sync + vocabulary) | 10 passed in 44.31 s |
| `ruff` on changed services/tests/migration | clean |
| `mypy services tests packages` | clean |

## Limits

- The control API bearer is the operator authentication; the product is
  local-first and single-user. `revoked_by` is an operator-supplied label, not
  an independently authenticated identity.
- Revoked rows and their token hashes remain for audit; only validation
  changes. Deleting the run still cascades capabilities.
- The audit event's source is `orchestrator` (control-plane) with confidence
  UNKNOWN, because the actor identity is not cryptographically proven.
- There is no automatic revocation policy tied to finalization, repeated
  failures, or a dashboard.
