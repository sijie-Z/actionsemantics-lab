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
| `client_sdk.header_mismatch` | MCP SDK instrumentation | MCP | A rejected call must be verified to have zero effects before SDK retry |
| `proxy.request.received` | Proxy | MCP | Request received at proxy |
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
| `server.execution.accepted` | Reference MCP Server | Server | Handler began; not proof of business commit |
| `server.execution.cancel_observed` | Reference MCP Server | Server | Handler observed cancellation; not proof of rollback |
| `server.downstream.accepted` | Reference MCP Server | Server | Downstream operation accepted; exact semantics documented by fixture. With `ASL_COMPONENT_EVIDENCE=1` it is written by the MCP server through the per-run evidence capability; otherwise the worker records it with `provenance=worker_observed_tool_response`. |
| `provider.job.cancelled_before_commit` | Payment Simulator | Backend | Durable provider job was cancelled before any effect commit; requires persisted terminal job state |
| `read_model.query.completed` | Read Model Simulator / MCP Server | Backend | Eventual projection query completed; never authoritative for commit or retry safety |
| `server.commit.started` | Reference MCP Server / Provider Simulator | Server/Backend | Phase marker only |
| `server.commit.completed` | Reference MCP Server / Provider Simulator | Server/Backend | Must be emitted after transaction commit |
| `server.response.started` | Reference MCP Server | Server | Response begins |
| `provider.effect.accepted` | Payment Simulator | Backend | Provider operation accepted |
| `provider.effect.committed` | Payment Simulator | Backend | Authoritative durable effect exists. Component mode writes it from the Payment Simulator; crash/recovery paths may carry `provenance=oracle_derived`. |
| `provider.effect.rejected` | Payment Simulator | Backend | Authoritative rejection |
| `read_model.effect.visible` | Read Model Simulator | Backend | Projection visibility only; not authoritative commit |
| `oracle.snapshot.completed` | Effect Oracle | Oracle | Scoped query completed, includes source and hash |
| `oracle.outcome.classified` | Effect Oracle | Oracle | COMMITTED/FAILED/CANCELLED_BEFORE_COMMIT/UNKNOWN classification with evidence level |
| `custom.server.downstream.rejected` | Reference MCP Server | Server | Tool response reported a non-accepted status; not a commit |
| `custom.provider.effect.accepted` | Payment Simulator | Backend | Provider accepted a detached operation; commit not yet proven |
| `custom.provider.effect.rejected` | Payment Simulator | Backend | Provider rejected the operation |
| `custom.fault.trigger_unmatched` | Fault Scheduler | Control | A declared trigger was not observed; no injection happened and the ledger row is SKIPPED |
| `custom.run.verdict_downgraded` | Orchestrator | Control | A requested PASS lacked an authoritative final Oracle snapshot and was recorded as UNKNOWN |
| `run.finalized` | Orchestrator | Control | Run terminal result; must not equate COMPLETED with PASS |

## Fault trigger rules

- Fault IDs are namespaced: `PM-F-*` (protocol matrix), `SC-F-*` (scenario catalog), `FC-*` (concrete scenario instance). A bare `F-###` is not a valid fault ID.
- `fault_plan.trigger` must reference a canonical event above or a namespaced custom event `custom.<owner>.<event>` registered by a fixture.
- `custom.run.result_reconciled` is emitted by the orchestrator when the contract report disagrees with the worker's count/amount verdict; `run.finalized` remains the worker event and the correction is append-only.
- `custom.run.verdict_downgraded` is emitted when a writer requests PASS without an authoritative final Oracle snapshot; the effective result is UNKNOWN and a new verdict version records the correction.
- `control.run_verdicts` is append-only. `control.runs.result` is the projection of the latest verdict version; do not treat an older version as current.
- `at_ms` is a delay after the matching trigger event; `delay_ms` is the induced delay applied by the fault. They are not interchangeable.
- A fault must define its event match cardinality when more than one matching event can occur. Use `params.attempt_numbers`, `params.attempt_no`, or an explicit `max_fires`; do not let an event-gated fault fire an undocumented number of times.
- Event `occurred_at` is the producer's time; `observed_at` is when the collector received it. Store both. Cross-process clocks are not assumed perfectly synchronized; use monotonic durations within each process and show clock uncertainty where relevant.
- A Proxy event never asserts a backend commit. A backend `provider.effect.committed` event must originate from the Payment Simulator after its DB transaction commits.
- Component evidence is appended through `POST /internal/run-events/{run_id}` with a per-run capability token. Accepted event types are limited to `server.downstream.accepted`, `custom.server.downstream.rejected`, `provider.effect.committed`, `custom.provider.effect.accepted` and `custom.provider.effect.rejected`; the API maps the event type to its allowed producer.
- Retry/duplicate faults whose trigger is `server.downstream.accepted` only execute attempt 2+ when that event was observed; otherwise `custom.fault.trigger_unmatched` is appended and the run is observed without the retry.
- `custom.fault.trigger_unmatched` records a declared trigger that never occurred; it is not a fault injection.
- Every executable fault has one `control.fault_executions` row per run. The unique `(run_id, fault_id)` index is the injection idempotency boundary: `SCHEDULED -> FIRED -> COMPLETED`, or `SCHEDULED -> SKIPPED` when the trigger was not observed. A second worker or proxy claim returns no row and must not inject again.
- `proxy.fault.scheduled` is appended once when the ledger row is inserted (normally at run creation). `proxy.fault.fired` is appended only after a successful claim; its `trigger_observed` attribute is `false` when the injection is armed before the trigger but the trigger was not directly observed (for example, read-model delay armed on an `ACCEPTED` detached commit).
- The fault capability matrix in `docs/03_architecture/fault_capability_matrix.md` is the readable view of `services/faults/compiler.py`; `GET /api/v1/fault-plans/support` exposes the same data.

## Required event envelope

Every serialized event contains: `event_id`, `run_id`, `sequence_no`, `event_type`, `occurred_at`, `observed_at`, `source_component`, `link_method`, `confidence`, `redacted`, `attempt_origin`, and `attributes`. Optional linkage fields include `parent_attempt_id` for SDK-internal retries. Nullable values are explicit `null`; secrets and full raw request bodies are not stored.

| `run.recovered` | Orchestrator | Control | Startup reconciliation marked an orphaned run terminal; UNKNOWN evidence, never PASS/FAIL |
