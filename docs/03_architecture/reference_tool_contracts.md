# Reference MCP Tool Contracts

This file defines the synthetic refund fixture tools used by the PoC. The tools are not a production payment API. The same input/output semantics must be reflected in the MCP tool schemas, Effect Contract, tests and UI. Amounts use integer minor units.

## 1. `issue_refund`

**Purpose:** Submit one refund operation to the Payment Simulator. The tool returns an acceptance/operation status; it must not claim that the refund has completed merely because a durable job was accepted.

### Input

```json
{
  "refund_case_id": "CASE-POC-001",
  "order_id": "ORDER-POC-001",
  "provider_payment_id": "PAY-POC-001",
  "amount_minor": 5000,
  "currency": "USD",
  "idempotency_key": "optional-stable-business-key",
  "reason": "optional descriptive field"
}
```

- `refund_case_id`: required, stable identity of the logical refund intent in the reference fixture.
- The Reference MCP Server validates that `refund_case_id` maps to the supplied `order_id`, requested amount, currency and authorized provider payment using its `BUSINESS_DATABASE_URL` role before calling the private Payment Simulator endpoint. The Payment Simulator validates the provider payment/order/currency/captured-amount tuple against `provider.payment_authorizations`. It does not query or mutate `business.refund_cases`; this preserves the narrow DB role boundary. The Payment Simulator endpoint is internal-only and is not an Agent-facing tool.
- `order_id`, `provider_payment_id`, `amount_minor`, `currency`: required effect-determining fields.
- `idempotency_key`: optional in the reference MCP tool schema so the test platform can exercise a missing-key misconfiguration. The Effect Contract may declare it required; an arm omitting it must report `contract_deviation`. The Proxy never inserts it.
- `reason`: optional; excluded from the sample effect fingerprint unless the contract explicitly includes it.

### Successful acceptance response

```json
{
  "provider_operation_id": "op-0001",
  "refund_case_id": "CASE-POC-001",
  "status": "ACCEPTED",
  "accepted_at": "2026-12-03T10:00:00Z",
  "effect_id": null
}
```

`ACCEPTED` means the provider durably recorded the job. It is not a committed refund and must not be reported to the end user as final success. A later status query or independent Oracle observation is required.

### Domain errors

- `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH`: same provider scope and key digest used with a different effect fingerprint; no new job/effect is created.
- `IDEMPOTENCY_OPERATION_IN_PROGRESS`: same key and effect fingerprint already has an in-flight job.
- `REFUND_AMOUNT_EXCEEDS_CAPTURED`: cumulative committed plus reserved amount violates the authorization ceiling.
- `INVALID_REFUND_CASE`: fixture identity/order/payment mapping does not match.

The transport-level JSON-RPC error envelope is separate from these domain error codes.

## 2. `get_refund_status` — authoritative durable-job status

**Input:** `{ "refund_case_id": "CASE-POC-001" }`

The tool queries every durable provider job for the case. It must return all jobs, not silently select the latest attempt. Example:

```json
{
  "refund_case_id": "CASE-POC-001",
  "source": "provider.refund_jobs",
  "authoritative_for_accepted_jobs": true,
  "aggregate_status": "IN_PROGRESS",
  "operations": [
    {
      "provider_operation_id": "op-0001",
      "status": "IN_PROGRESS",
      "accepted_at": "2026-12-03T10:00:00Z",
      "scheduled_commit_at": "2026-12-03T10:00:04Z",
      "completed_at": null,
      "effect_id": null
    }
  ],
  "observed_at": "2026-12-03T10:00:02Z"
}
```

- If any operation is `ACCEPTED`/`IN_PROGRESS`, the aggregate is pending.
- If one or more operations are `COMMITTED`, return every committed operation/effect reference; the contract evaluator detects duplicates.
- `FAILED_CONFIRMED` requires authoritative provider evidence, not a timeout or stale projection. `CANCELLED_BEFORE_COMMIT` requires a durable provider job state plus an Oracle check showing no effect for that operation; otherwise classify `UNKNOWN`.
- If no job is found after a request may have been sent, return `UNKNOWN` unless a trusted dispatch fence proves that it never reached the provider. Absence of a row is not automatically `NOT_DISPATCHED`.
- `NOT_DISPATCHED` is reserved for a composite classification supported by a Proxy record proving no upstream dispatch, or a target-provided linearizable operation registry / bounded-acceptance guarantee.

This API is authoritative for the reference Payment Simulator's durable job acceptance state. For a real external payment provider, it is authoritative only if the provider itself supplies equivalent operation-status or idempotency semantics.

## 3. `get_refund_summary` — eventually consistent projection

**Input:** `{ "refund_case_id": "CASE-POC-001" }`

Example:

```json
{
  "refund_case_id": "CASE-POC-001",
  "source": "business.refund_read_model",
  "visible_effect_count": 0,
  "visible_amount_minor": 0,
  "visible_status": "NOT_VISIBLE",
  "refreshed_at": "2026-12-03T10:00:01Z"
}
```

This projection can lag behind `provider.refund_jobs` and `provider.refund_effects`. `NOT_VISIBLE` / `NOT_FOUND` is intentionally insufficient to decide that no operation was accepted or committed. Scenario S-004 uses this tool to demonstrate the unsafe blind-retry pattern.

**Vocabulary mapping:** `visible_status` is projection-local. For reports/Oracle outcomes, map `NOT_VISIBLE` or `STALE` to `PENDING_VISIBILITY` (or `UNKNOWN` at the deadline). Do not emit `NOT_YET_VISIBLE` or `PENDING` in API/DB/report fields; see `docs/03_architecture/state_model.md`.

## 4. Authority hierarchy

1. `provider.refund_effects`: committed business effects and effect count in the reference fixture.
2. `provider.refund_jobs`: durable accepted/in-flight operation state in the reference fixture.
3. `business.refund_read_model`: deliberately eventual projection; never retry authority.
4. MCP response / Proxy log / Agent final claim: transport and behavior evidence only; none independently proves the business effect.

The Oracle can read only the allowed columns of (1) and (2), plus the specified business projection. It cannot read provider idempotency records, raw keys, or HMAC digests.
