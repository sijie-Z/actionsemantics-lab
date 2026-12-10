# Provider pre-job rejection evidence

**Date:** 2026-12-11
**Branch:** `feat/provider-evidence-hardening` (base `develop` `0e10b02`)
**Scope:** post-gate hardening P1-11 from the external review. Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## Problem

The Payment Simulator rejected invalid refund requests (unknown payment,
currency/order mismatch, idempotency payload mismatch, captured-capacity
exceeded) with HTTP 422/409 and left no producer evidence. The MCP server
recorded `custom.server.downstream.rejected`, but the provider domain decision
itself was invisible: a run could not distinguish "the provider rejected the
request before creating a job" from a transport failure.

## What changed

- `services/payment_simulator/app.py`: authenticated business rejections call
  `_raise_pre_job_rejection`, which writes one
  `custom.provider.effect.rejected` outbox row and then raises the same HTTP
  error. The write uses a **separate connection and transaction** because the
  business transaction aborts when the handler raises; an in-transaction insert
  would roll back with the rejection.
- Event attributes: `rejection_phase="pre_job"`, `job_created=false`,
  `effect_created=false`, `rejection_code`, `retryable=false`, `http_status`,
  plus the safe business identifiers (`refund_case_id`,
  `provider_payment_id`, `amount_minor`, `currency`,
  `idempotency_key_present`). The raw idempotency key and capability tokens are
  not included.
- Correlation (`attempt_id`, `mcp_request_record_id`, `logical_action_id`) comes
  from the already-validated request body; the outbox row carries `run_id`.
- `client_event_id` is `rejection:<sha256>` over run/attempt/request/action,
  rejection code, payment/case/amount, payload hash and the HMAC key digest. A
  repeated identical rejection reuses one outbox row; a new attempt does not.
- Covered rejections: `INVALID_REFUND_CASE` (no authorization or
  currency/order mismatch), `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH` (early and
  concurrent paths), `REFUND_AMOUNT_EXCEEDS_CAPTURED`.
- Not covered, deliberately: Pydantic 422 and 401/403 responses (the request
  never entered the authenticated business boundary), `RUN_DB_REQUIRED`
  (infrastructure guard), and `IDEMPOTENCY_RECORD_LOST` (an internal insert
  race, not a business decision).

## Verification

| Check | Result |
|---|---|
| `test_capacity_rejection_emits_pre_job_provider_evidence` | passed; event delivered with correlation ids and rejection attributes |
| `test_evidence_outbox_policy` (stable id, no raw key) | 15 passed with the outbox policy tests |
| Existing provider outbox/component-ingest suites | 15 passed in 30.73 s |
| Provider hardening integration file | 3 passed in 9.53 s |
| Server-side event source map | `custom.provider.effect.rejected` already maps to `payment_simulator`; no vocabulary change |

## Limits

- The rejection event is best-effort: a failure to persist it is logged and
  never masks the business HTTP error.
- A rejection before channel registration or with component evidence disabled
  writes no row (`_enqueue_evidence` no-op), matching the existing opt-in
  evidence model.
- The provider still does not persist rejected attempts in
  `provider.idempotency_records`; capacity rejections are re-evaluated on retry.
- Evidence delivery remains at-least-once; ingest deduplicates by
  `(run_id, source_component, client_event_id)`.
