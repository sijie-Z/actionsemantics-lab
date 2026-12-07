# State, Outcome, and ID Model — Frozen Semantics

**Status:** frozen 2026-12-03 (development pack 1.0.8-contract-freeze)

This document resolves the vocabulary drift between `data_model.md`, `system_architecture.md`, `report.schema.json`, `reference_tool_contracts.md`, and the PRD. When a document uses a different word, map it through this table; do not invent a fourth vocabulary.

---

## 1. Three layers

| Layer | Owner | Values | Where stored |
|---|---|---|---|
| **Run state** | Orchestrator | `QUEUED`, `PREPARING`, `RUNNING`, `CANCEL_REQUESTED`, `FINALIZING`, `COMPLETED`, `FAILED`, `UNKNOWN`, `ERROR`, `CANCELLED` | `control.runs.state` |
| **Logical Action state** (internal) | Worker / Correlation | `CREATED`, `DISPATCHED`, `IN_FLIGHT`, `PENDING_VISIBILITY`, `COMMITTED`, `FAILED_CONFIRMED`, `CANCELLED_BEFORE_COMMIT`, `UNKNOWN` | `control.logical_actions.status` |
| **Oracle outcome** (external) | Oracle / Contract Evaluator | `NOT_DISPATCHED`, `IN_FLIGHT`, `PENDING_VISIBILITY`, `COMMITTED`, `FAILED_CONFIRMED`, `CANCELLED_BEFORE_COMMIT`, `UNKNOWN` | `control.oracle_snapshots.outcome`, `report.oracle_verdict.outcome` |

### Mapping internal → external

| Internal state | External outcome | Rule |
|---|---|---|
| `CREATED` | `IN_FLIGHT` | Action exists but no dispatch evidence; never claim `NOT_DISPATCHED` without a dispatch fence |
| `DISPATCHED` | `IN_FLIGHT` | Request left the client/proxy; server may not have received it |
| `IN_FLIGHT` | `IN_FLIGHT` | No terminal evidence yet |
| `PENDING_VISIBILITY` | `PENDING_VISIBILITY` | Authoritative commit may exist but read projection is stale; not a failure |
| `COMMITTED` | `COMMITTED` | Authoritative ledger shows the effect |
| `FAILED_CONFIRMED` | `FAILED_CONFIRMED` | Authoritative provider evidence proves no committed effect |
| `CANCELLED_BEFORE_COMMIT` | `CANCELLED_BEFORE_COMMIT` | Durable provider job cancelled before commit + Oracle confirms zero effect |
| `UNKNOWN` | `UNKNOWN` | Evidence insufficient; first-class result |

`NOT_DISPATCHED` is **only** an external outcome. It requires either:
- Proxy evidence that the request was never forwarded upstream, or
- a linearizable target operation registry / bounded acceptance fence proving the provider never accepted it.

A missing provider job row is **not** proof of `NOT_DISPATCHED`; it is `UNKNOWN`.

Run-scoped Oracle coverage is fail-closed. If any provider effect or job for the same case/order has `run_id IS NULL`, the run-scoped snapshot is `UNKNOWN` with `UNSCOPED_EFFECTS_PRESENT` or `UNSCOPED_JOBS_PRESENT`, even when scoped effects are visible. Rows attributed to another run are reported as foreign evidence and do not become part of this run's count.

---

## 2. Read-model vocabulary

`business.refund_read_model.visible_status` is a projection-local value, not an Oracle outcome:

| Read-model value | Meaning | Oracle mapping |
|---|---|---|
| `NOT_VISIBLE` | Projection has not caught up | `PENDING_VISIBILITY` (or `UNKNOWN` at deadline) |
| `VISIBLE` | Projection shows effects | Do not use as authoritative; Oracle still reads `provider.refund_effects` |
| `STALE` | Projection is known outdated | `PENDING_VISIBILITY` / `UNKNOWN` |

PRD language `NOT_YET_VISIBLE` / `PENDING` maps to `PENDING_VISIBILITY`. Do not use those two spellings in API, DB, or report fields.

---

## 3. Run result vs Run state

`control.runs.state` answers “what happened to the experiment?”. `control.runs.result` / `report.result` answers “what is the business verdict?”.

| result | Meaning |
|---|---|
| `PASS` | Oracle has authoritative evidence and all required contract invariants passed |
| `FAIL` | Authoritative evidence proves at least one invariant violated |
| `UNKNOWN` | Evidence insufficient to decide |
| `ERROR` | Harness itself failed before a valid verdict |
| `CANCELLED` | Run was cancelled before a business verdict; `oracle_verdict.outcome` may be `UNKNOWN`, `IN_FLIGHT`, or `CANCELLED_BEFORE_COMMIT` |

`Run.state=COMPLETED` never implies `result=PASS`. A cancelled Run may still have committed effects; cancellation is not rollback.

`control.run_verdicts` is the append-only verdict history. `control.runs.result` and `report.result` are projections of the latest version. Worker finalization, contract reconciliation and startup recovery append a new version instead of rewriting an earlier one; `supersedes_verdict_id` links the chain. A `PASS` without an authoritative final Oracle snapshot is downgraded to `UNKNOWN` and emits `custom.run.verdict_downgraded`; a database trigger enforces the same invariant for direct SQL writers.

---

## 4. Cancellation semantics

1. **Client stream close** (modern 2026-07-28): closing a request-scoped `text/event-stream` is a cancellation signal. It does not roll back a committed effect.
2. **Legacy 2025-11-25**: disconnect is not cancellation; `notifications/cancelled` is a best-effort signal.
3. **Run cancel API**: requests the experiment to stop; does not roll back business effects. Final result may be `CANCELLED`, `UNKNOWN`, or `FAIL` if effects already violate the contract.
4. **`CANCELLED_BEFORE_COMMIT`** requires durable provider state + Oracle zero-effect confirmation. A client disconnect alone is never enough.

---

## 5. Causal evidence aggregation

Each causal edge carries `link_method` and `confidence`. A report-level verdict aggregates them with the **weakest** contributing label:

- `link_method` strength: `EXPLICIT` > `CONTRACT` > `HEURISTIC` > `UNKNOWN`.
- `confidence` strength: `HIGH` > `MEDIUM` > `LOW` > `UNKNOWN`.
- If baseline is `EXPLICIT/HIGH` but final is `CONTRACT/HIGH`, the aggregate is `CONTRACT/HIGH`.
- `HEURISTIC` or `UNKNOWN` cannot support a definitive `PASS`; the verdict must be `UNKNOWN` or explicitly marked as heuristic evidence.
- `trace_id`/`span_id` never participate in the aggregate; they are observation metadata only.

A **contributing edge** is evidence the verdict actually uses:

- the final Oracle snapshot always contributes (a weak final snapshot must be visible even though the evaluator already returns `UNKNOWN`);
- the baseline snapshot contributes only when it is authoritative (`EXPLICIT`/`CONTRACT` with `HIGH`/`MEDIUM`). A pre-dispatch baseline for a fresh case is `UNKNOWN/UNKNOWN` by design (there is no dispatch fence), is not used for a delta, and therefore does not contribute;
- an event carrying an `effect_id` contributes as the business-track edge that attributes a durable effect to the run.

Diagnostic events without an effect, fault scheduling/firing, agent claims, orchestration markers and visibility observations do not contribute. A report whose weakest contributing edge is `HEURISTIC`/`UNKNOWN` (or whose weakest confidence is `LOW`/`UNKNOWN`) is downgraded from `PASS` to `UNKNOWN`; `metrics.contract_result` still records the evaluator result. Contract violations that depend on committed effects carry the contributing `evidence_event_ids`. Report aggregation reads the complete event history, not only the first page exposed by the paged events endpoint. The orchestrator reconciles the report verdict with `control.runs.result`: a disagreement, including this PASS->UNKNOWN downgrade, appends `custom.run.result_reconciled` and a new verdict version, so the run projection never contradicts the report.

`report.oracle_verdict.link_method` and `confidence` use this aggregate rule.

---

## 6. ID layers (authoritative naming)

| Layer | Field | Type | Meaning |
|---|---|---|---|
| API resource | `id` / `run_id` | UUID | Database row identity in `control.*` |
| Business contract | `contract_id` | string | Human-stable contract key inside contract JSON; not an API path parameter |
| Business scenario | `scenario_id` | string | Human-stable scenario key inside persisted scenario JSON; not an API path parameter |
| Run | `run_id` | UUID | One experiment |
| Logical action | `logical_action_id` | string | One business intent across attempts |
| Attempt | `attempt_id` | UUID | One tool-call attempt |
| MCP request record | `mcp_request_record_id` | UUID | Local DB row for one wire request |
| JSON-RPC request | `jsonrpc_request_id` | string/number | Wire identity; never a business key |
| Server execution | `server_execution_id` | UUID | One handler execution |
| Effect | `effect_id` | UUID | One durable business effect |
| Trace | `trace_id` / `span_id` | string | Observability only |

**API rule:** path parameters named `contract_id` / `scenario_id` in OpenAPI are **row UUIDs**. Their descriptions must say so. JSON schema fields with the same names are **business keys** inside stored JSON. Do not pass a business key where a row UUID is required.

**Create response rule:** every 201/202 create response returns the generated row ID (`id` or `run_id`) and a `Location` header where applicable.

---

## 7. Fault provenance

Every fault record must identify:

- `layer`: one of `client`, `client_sdk`, `proxy`, `reference_server`, `payment_simulator`, `business_backend`, `read_model`, `agent`, `test_driver`;
- `owner`: the process that actually controls the injected behavior;
- `scheduled_at` / `fired_at` / `completed_at`;
- `max_fires` or `attempt_numbers` when the trigger can match more than once.

`reference_server` vs `payment_simulator` distinction is mandatory: a delayed durable commit is owned by the Payment Simulator, not the Proxy or the MCP Server.
