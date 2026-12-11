# Canonical Event Catalog

**Purpose:** Fault plans, the event store, and the three-lane timeline must use the same event vocabulary. Event names below are domain events, not OpenTelemetry semantic conventions. They may be exported as OTel span events, but the ActionSemantics event schema remains the source of truth.

## Canonical event types

| Event | Producer | Lane | Trust / notes |
|---|---|---|---|
| `agent.action.created` | Agent Adapter / Test Driver | Agent | Explicit logical action identity; does not prove dispatch |
| `agent.model.decision` | Real LLM Agent Adapter | Agent | Model/tool decision metadata (provider, model, version, usage, budget, prompt/schema hashes); never contains keys or raw responses, and is not proof of execution |
| `agent.model.error` | Real LLM Agent Adapter | Agent | LLM call or preflight failed; no MCP call is made for this attempt |
| `agent.tool_call.proposed` | Agent Adapter | Agent | Proposed call; may not reach MCP |
| `agent.retry.decision` | Agent Adapter | Agent | Record policy and attempt origin; redact prompt content |
| `agent.final_claim` | Agent Adapter | Agent | User-facing claim; never treated as business truth |
| `client.timeout.observed` | MCP Client Adapter | Agent/Client | Client-side observation only |
| `client_sdk.header_mismatch` | MCP SDK observer / test driver | MCP | SDK-internal re-list/retry observed on the wire; a rejected call must be verified to have zero effects before the retry. The product does not automatically instrument SDK internals. |
| `proxy.request.received` | Proxy | MCP | Request received at proxy |
| `proxy.request.rejected` | Proxy | MCP | Request rejected before forwarding with a JSON-RPC error (for example `-32602` invalid params); carries `reason` |
| `proxy.headers.validated` | Proxy | MCP | Header syntax and profile validated |
| `proxy.body.parsed` | Proxy | MCP | JSON-RPC envelope parsed |
| `proxy.header_body.mismatch` | Proxy | MCP | Strict-mode rejection; no upstream dispatch |
| `proxy.upstream.request.started` | Proxy | MCP | Upstream forwarding begins |
| `proxy.client_stream.closed` | Proxy | MCP | Client-facing stream closed |
| `proxy.upstream.abort.requested` | Proxy | MCP | Abort attempted, not proof the server stopped |
| `proxy.upstream.connection.closed` | Proxy | MCP | Transport observation only |
| `proxy.response.first_byte` | Proxy | MCP | First response bytes forwarded |
| `proxy.response.completed` | Proxy | MCP | Response stream completed |
| `proxy.response.dropped` | Proxy | MCP | Response intentionally suppressed by fault plan |
| `proxy.fault.scheduled` | Fault Scheduler / Control API | MCP | One event per inserted `control.fault_executions` row; carries fault id/type, injection layer, route, trigger, max_fires and seed |
| `proxy.fault.fired` | Fault Scheduler / Proxy | MCP | Actual injection after the ledger claim; carries `route`, `fire_index` and `trigger_observed` |
| `server.execution.accepted` | Reference MCP Server | Server | Handler began; not proof of business commit. In component mode the server emits it at handler start; the worker emits a labelled fallback only if no producer event exists and the server did not acknowledge it. |
| `server.execution.cancel_observed` | Reference MCP Server | Server | Handler observed cancellation; not proof of rollback. Emitted with a bounded synchronous post before the cancellation is re-raised; when the provider operation is known it carries `provider_cancel_status`, `post_commit` and `cancellation_is_not_rollback`. A failed or timed-out provider cancel leaves the status and `post_commit` null. |
| `server.downstream.accepted` | Reference MCP Server | Server | Downstream operation accepted; exact semantics documented by fixture. In component mode it is written by the MCP server through the per-run evidence capability; a worker fallback is attempt-scoped and only used when no producer event exists. |
| `provider.job.cancelled_before_commit` | Payment Simulator | Backend | Durable provider job was cancelled before any effect commit; enqueued in the same transaction as the cancel and delivered by the provider outbox. |
| `read_model.query.completed` | Read Model Simulator / MCP Server | Backend | Eventual projection query completed; never authoritative for commit or retry safety. The MCP `get_refund_summary` handler emits it when given a component capability. |
| `server.commit.started` | Reference MCP Server / Provider Simulator | Server/Backend | Phase marker only |
| `server.commit.completed` | Reference MCP Server / Provider Simulator | Server/Backend | Must be emitted after transaction commit |
| `server.response.started` | Reference MCP Server | Server | Response begins. The MCP server emits it before returning a tool result in component mode. |
| `provider.effect.accepted` | Payment Simulator | Backend | Provider operation accepted. Enqueued in the same transaction as the durable job. |
| `provider.effect.committed` | Payment Simulator | Backend | Authoritative durable effect exists. Enqueued in the same transaction as the effect and delivered at least once from `provider.evidence_outbox`; crash/recovery fallbacks carry `provenance=oracle_derived` and `producer_evidence=false`. |
| `provider.effect.rejected` | Payment Simulator | Backend | Authoritative rejection |
| `read_model.effect.visible` | Read Model Simulator | Backend | Projection visibility only; not authoritative commit. Enqueued in the read-model refresh transaction. |
| `oracle.snapshot.completed` | Effect Oracle | Oracle | Scoped query completed, includes source and hash. Emitted by the Oracle service, or by the in-process adapter wrapper in postgres mode. |
| `oracle.outcome.classified` | Effect Oracle | Oracle | COMMITTED/FAILED/CANCELLED_BEFORE_COMMIT/UNKNOWN classification with evidence level. Emitted with the snapshot event. |
| `custom.server.downstream.rejected` | Reference MCP Server | Server | Tool response reported a non-accepted status; not a commit |
| `custom.status.query.completed` | Reference MCP Server | Backend | Authoritative durable-job status query completed. When emitted by the MCP server it carries a component capability; a worker fallback is labelled `producer_evidence=false`. |
| `custom.client.sse.closed` | Test Driver | Client | The test driver deliberately closed a request-scoped SSE response after the declared progress trigger. A client action only; it does not prove the server observed cancellation. |
| `custom.cancellation.evidence_missing` | Orchestrator | Control | A stream close was executed but the server's cancellation observation was missing or did not determine an outcome (null provider status/`post_commit`, or a committed-trigger close without `post_commit=true`); the verdict is UNKNOWN, never PASS/FAIL. |
| `custom.provider.effect.accepted` | Payment Simulator | Backend | Provider accepted a detached operation; commit not yet proven |
| `custom.provider.effect.rejected` | Payment Simulator | Backend | Provider rejected the operation |
| `custom.evidence.producer_missing` | Orchestrator | Control | A required producer event was not observed after the bounded wait; the worker did not fabricate it. |
| `custom.fault.trigger_unmatched` | Fault Scheduler | Control | A declared trigger was not observed; no injection happened and the ledger row is SKIPPED |
| `custom.observation.deadline_exceeded` | Worker | Control | Observation deadline exceeded before terminal evidence; the verdict stays UNKNOWN |
| `custom.provider.effect.unknown` | Worker | Backend | Provider effect visibility could not be determined after the bounded wait |
| `custom.response.lost` | Worker | Control | The client-facing response was lost (proxy fault) while the outcome is observed separately |
| `custom.run.cancel.observed` | Worker | Control | Cancellation was observed during the run and recorded as evidence |
| `custom.run.error` | Worker | Control | The run failed with a source-level error code; not a user-facing taxonomy |
| `custom.run.result_reconciled` | Control API | Control | A terminal result was reconciled from provider effects |
| `custom.run.timeout` | Control API | Control | The run exceeded its allowed duration or deadline |
| `custom.run.unsupported_fault_plan` | Worker | Control | The compiled fault plan is unsupported for this execution path |
| `custom.worker.crash_after_backend_success` | Worker | Control | Backend success was observed but the worker did not complete (crash/recovery evidence) |
| `custom.run.verdict_downgraded` | Orchestrator | Control | A requested PASS lacked an authoritative final Oracle snapshot and was recorded as UNKNOWN |
| `run.finalized` | Orchestrator | Control | Run terminal result; must not equate COMPLETED with PASS |
| `security.component_capability.revoked` | Control API | Control | Operator revoked one or more run-scoped producer capabilities; carries producer, revoked_by, reason and revoked_at, never a token or hash. Validation rejects the capability immediately. |

## Fault trigger rules

- Fault IDs are namespaced: `PM-F-*` (protocol matrix), `SC-F-*` (scenario catalog), `FC-*` (concrete scenario instance). A bare `F-###` is not a valid fault ID.
- `fault_plan.trigger` must reference a canonical event above or a namespaced custom event `custom.<owner>.<event>` registered by a fixture.
- `custom.run.result_reconciled` is emitted by the orchestrator when the contract report disagrees with the worker's count/amount verdict, including a report-level PASS->UNKNOWN weakest-link downgrade; `run.finalized` remains the worker event and the correction is append-only. The corrected result is persisted as a new verdict version, never by rewriting the original.
- `custom.run.verdict_downgraded` is emitted when a writer requests PASS without an authoritative final Oracle snapshot; the effective result is UNKNOWN and a new verdict version records the correction.
- `security.component_capability.revoked` is appended in the same transaction as the operator revocation (`revoked_at`, `revoked_by`, `revoked_reason`). Revocation is not automatic at finalization: late detached-commit and outbox evidence must remain deliverable until expiry or an explicit operator action. The event carries producer/actor/reason/time only; token hashes are never exposed.
- `control.run_verdicts` is append-only. `control.runs.result` is the projection of the latest verdict version; do not treat an older version as current.
- `at_ms` is a delay after the matching trigger event; `delay_ms` is the induced delay applied by the fault. They are not interchangeable.
- A fault must define its event match cardinality when more than one matching event can occur. Use `params.attempt_numbers`, `params.attempt_no`, or an explicit `max_fires`; do not let an event-gated fault fire an undocumented number of times.
- Event `occurred_at` is the producer's time; `observed_at` is when the collector received it. Store both. Cross-process clocks are not assumed perfectly synchronized; use monotonic durations within each process and show clock uncertainty where relevant.
- A Proxy event never asserts a backend commit. A backend `provider.effect.committed` event must originate from the Payment Simulator after its DB transaction commits.
- Component evidence is appended through `POST /internal/run-events/{run_id}` with a run-scoped producer capability. The event type selects exactly one of `mcp_server`, `payment_simulator` or `oracle`; a token for one producer cannot append another producer's event. Accepted message kinds are the Server, Backend and Oracle rows above plus the compatibility aliases `custom.server.downstream.rejected`, `custom.provider.effect.accepted` and `custom.provider.effect.rejected`.
- Capabilities are stored only as SHA-256 hashes in `control.component_capabilities`, survive API restarts and multiple API processes, and expire after `ASL_COMPONENT_CAPABILITY_TTL_SECONDS` (default 24h). They are not removed when a run finalizes, so late detached-commit and outbox evidence is not silently rejected.
- A producer may supply `client_event_id`; the unique `(run_id, source_component, client_event_id)` index makes retries idempotent. A duplicate returns the original event id with `duplicate=true` and does not allocate a second sequence number. `occurred_at` is preserved as producer time; `observed_at` is collection time. Producer-supplied attempt, logical-action and request-record links are checked against the run; a stale or foreign link is recorded as `unlinked_*` and not applied, so evidence is preserved without cross-run linkage.
- The Payment Simulator writes accepted/committed/cancelled/read-model events into `provider.evidence_outbox` in the same transaction as the business change, then delivers them at least once. A crash between commit and POST therefore loses no evidence, and recovery uses the same path. Provider event payloads carry `provenance=component_reported` when appended by the ingest API.
- The provider evidence channel (`provider.evidence_channels`) is installed by the control plane before dispatch. The provider token is never placed in an MCP tool argument, so the target server cannot forge provider evidence; the MCP server receives only the `mcp_server` capability. Registration requires `ASL_PAYMENT_EVIDENCE_TOKEN` when the payment simulator is used for component evidence, fails closed when it is unset, and accepts only the exact `/internal/run-events/{run_id}` URL. Every `/internal/*` payment route additionally requires the shared `Authorization: Bearer <ASL_PAYMENT_INTERNAL_TOKEN>` service bearer; the MCP server and API send it, and a blank server value fails closed. The MCP capability is rejected 60 seconds after run finalization in addition to expiry.
- The MCP server emits `server.execution.accepted`, `server.downstream.accepted` or `custom.server.downstream.rejected`, `server.response.started`, and `server.execution.cancel_observed`. On cancellation it uses a shielded, short delivery attempt and re-raises.
- Server fallbacks are attempt-scoped and are emitted only when no matching producer event exists in the database; the worker does not trust a target's self-report to suppress its own observation. In component mode, a missing final provider event after a bounded wait produces `custom.evidence.producer_missing` rather than a fabricated `provider.effect.committed`; the same applies to the crash-after-backend-success path, so a late outbox delivery cannot create a duplicate provider commit event. The provider final check is run-scoped for the logical action, not attempt-scoped. The non-component crash fallback remains Oracle-derived and is explicitly labelled `producer_evidence=false`.
- Oracle evidence is emitted by the component that executed the scoped query: the Oracle service in Compose, or the in-process adapter wrapper in postgres mode. This does not change the Oracle database role, which remains read-only; the evidence capability only authorizes control-plane event appends.
- Retry/duplicate faults whose trigger is `server.downstream.accepted` only execute attempt 2+ when that event was observed; otherwise `custom.fault.trigger_unmatched` is appended and the run is observed without the retry.
- `custom.fault.trigger_unmatched` records a declared trigger that never occurred; it is not a fault injection.
- Every executable fault has one `control.fault_executions` row per run. The unique `(run_id, fault_id)` index is the injection idempotency boundary: `SCHEDULED -> FIRED -> COMPLETED`, or `SCHEDULED -> SKIPPED` when the trigger was not observed. A second worker or proxy claim returns no row and must not inject again.
- `proxy.fault.scheduled` is appended once when the ledger row is inserted (normally at run creation). `proxy.fault.fired` is appended only after a successful claim; its `trigger_observed` attribute is `false` when the injection is armed before the trigger but the trigger was not directly observed (for example, read-model delay armed on an `ACCEPTED` detached commit).
- The fault capability matrix in `docs/03_architecture/fault_capability_matrix.md` is the readable view of `services/faults/compiler.py`; `GET /api/v1/fault-plans/support` exposes the same data.

## Required event envelope

Every serialized event contains: `event_id`, `run_id`, `sequence_no`, `event_type`, `occurred_at`, `observed_at`, `source_component`, `link_method`, `confidence`, `redacted`, `attempt_origin`, and `attributes`. Optional linkage fields include `parent_attempt_id` for SDK-internal retries. Nullable values are explicit `null`; secrets and full raw request bodies are not stored.

| `run.recovered` | Orchestrator | Control | Startup reconciliation marked an orphaned run terminal; UNKNOWN evidence, never PASS/FAIL |
