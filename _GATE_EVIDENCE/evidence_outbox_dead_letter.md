# Evidence outbox: retry budget, dead letters and replay

**Date:** 2026-12-11
**Branch:** `feat/provider-evidence-hardening` (base `develop` `0e10b02`)
**Scope:** post-gate hardening P1-10 from the external review. Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## Problem

`provider.evidence_outbox` delivered at least once, but a permanently failing
channel left rows pending forever. Every sweep re-attempted poisoned rows with
a one-second timeout; there was no attempt cap, no backoff, no dead-letter state
and no operator replay. The outbox was also invisible operationally.

## What changed

- Migration `0011_evidence_outbox_dead_letter` adds `next_attempt_at`,
  `dead_lettered_at`, `dead_letter_reason`, `replay_count`,
  `last_replayed_at`, and a partial index on
  `(next_attempt_at, id) WHERE delivered_at IS NULL AND dead_lettered_at IS NULL`.
  `database/schema.sql` mirrors the change.
- `_flush_evidence_outbox` selects only due, undelivered, non-dead-lettered
  rows, ordered by `next_attempt_at, id`.
- `EvidenceDeliveryError` now carries `status_code` and `transport_error`.
  Classification:
  - transient: transport/timeout errors, 408, 429, 5xx;
  - permanent: 401/403/404/409/422 and other 4xx (except 408/429), malformed
    payloads and invalid evidence URLs.
- Backoff after the n-th failure: 1, 2, 4, 8, 16, 32, then 60 seconds, with
  ±20% jitter. Budget: at most 20 attempts or 30 minutes from `created_at`,
  whichever comes first. A permanent failure dead-letters immediately.
- Dead-letter reasons: `PERMANENT_HTTP_<status>`, `PERMANENT_ERROR`,
  `RETRY_BUDGET_EXHAUSTED`, `RETRY_WINDOW_EXPIRED`.
- `GET /internal/v1/evidence-outbox/status` (internal bearer) aggregates
  pending/dead-letter/delivered counts, the oldest pending age, and how many
  databases were scanned or failed across the primary and isolated run DBs.
- `POST /internal/v1/evidence-outbox/{event_id}/replay?run_id=...` (internal
  bearer) clears the dead-letter state, resets attempts and `next_attempt_at`,
  and increments `replay_count`. It never changes the payload or
  `client_event_id`, so control-plane ingest idempotency still applies.
- Dead letters are retained; nothing is deleted or moved to another store.

## Verification

| Check | Result |
|---|---|
| `test_evidence_outbox_policy` (backoff bounds, classification, stable rejection id) | 15 passed in 1.54 s |
| `test_transient_delivery_failure_backs_off_without_dead_letter` | passed; attempts ≥1, future `next_attempt_at`, no dead letter |
| `test_permanent_failure_dead_letters_and_manual_replay_delivers` | passed; `PERMANENT_HTTP_422`, status metric, replay resets, delivery after replay |
| Existing `test_provider_evidence_outbox` + component ingest | 15 passed in 30.73 s |
| `ruff` / `mypy` on changed services | clean |

## Limits

- Delivery is still at-least-once; a duplicate post is absorbed by ingest
  idempotency. There is no exactly-once claim.
- A dead letter is not retried automatically; an operator must call the replay
  endpoint. There is no background re-drive policy.
- The replay endpoint requires the internal Payment Simulator bearer and the
  run id (event ids are per database). It does not list dead letters; the
  status endpoint gives counts only.
- If the `provider.evidence_channels` row is deleted, pending rows are hidden
  by the inner join and remain undelivered; re-registering the channel restores
  them. This is unchanged.
- Multiple sweepers can still double-post; ingest deduplication absorbs it.
- The status endpoint scans every candidate run database; on a very large local
  fleet it is a diagnostic call, not a high-frequency metric scrape.
