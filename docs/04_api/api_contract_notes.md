# API Contract Notes

`openapi.yaml` is the initial control-plane API surface. Request/response component schemas should be expanded with the implementation; do not invent incompatible fields silently. All endpoints are local-first and must enforce target allowlists server-side. Every route except `/health` requires the `LocalControlBearer` HTTP Bearer scheme. Browser UI must not call FastAPI directly: use the Next.js same-origin BFF and the signed session + CSRF design in `docs/08_operations/local_authentication.md`.

The OpenAPI server URL is `http://127.0.0.1:8080/api/v1`. `CONTROL_API_BASE_URL` stores only the origin (`http://127.0.0.1:8080` in host-run development); the BFF maps each fixed route to an explicit `/api/v1` path. These two URL forms must not be confused.

## 1. API areas

| Area | Endpoints | Responsibility |
|---|---|---|
| Health | `GET /health` | Liveness/readiness, version manifest |
| Projects | `GET/POST /projects` | Workspace grouping |
| Targets | `GET/POST /targets` | Register/list approved test MCP endpoints |
| Contracts | `POST /contracts`, `GET /contracts/{contract_id}` | Store immutable versioned Effect Contract |
| Scenarios | `POST /scenarios`, `GET /scenarios/{scenario_id}` | Store immutable protocol/fault/seed plan |
| Runs | `GET/POST /runs`, `GET /runs/{id}`, `POST /runs/{id}/cancel` | Schedule, list and inspect experiments |
| Events | `GET /runs/{id}/events` | Paginated append-only event stream |
| Timeline | `GET /runs/{id}/timeline` | Project event/Oracle records into three lanes |
| Replay | `POST /runs/{id}/replay` | Start replay only in fresh approved sandbox |
| Reports | `GET /runs/{id}/report` | JSON/HTML/JUnit artifacts |

## 2. Stable domain errors

| Error code | Suggested HTTP status | Meaning |
|---|---:|---|
| `TARGET_NOT_ALLOWLISTED` | 403 | Target is not approved for this test environment |
| `TARGET_RESOLVED_TO_BLOCKED_IP` | 403 | DNS/IP validation blocked connection |
| `PROTOCOL_HEADER_BODY_MISMATCH` | 400 | Modern routing headers disagree with JSON-RPC body |
| `CONTRACT_VALIDATION_FAILED` | 422 | Contract violates schema or semantic rules |
| `SCENARIO_VALIDATION_FAILED` | 422 | Fault schedule or profile is invalid |
| `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH` | 409 | Same key reused with different effect-determining payload |
| `IDEMPOTENCY_OPERATION_IN_PROGRESS` | 409/202 domain-specific | Same key is still processing; caller must follow contract policy |
| `ORACLE_UNAVAILABLE` | 503 | Authoritative observation could not be obtained; verdict must be UNKNOWN |
| `OUTCOME_UNKNOWN` | 200 domain verdict / 409 command result | System cannot determine business outcome within the contract window |
| `REPLAY_TARGET_NOT_SANDBOX` | 403 | Replay target is not an approved disposable sandbox |
| `FAULT_NOT_SUPPORTED_BY_LAYER` | 422 | Fault was assigned to a layer that cannot control it |
| `RUN_BUDGET_EXCEEDED` | 429/termination event | Step/time/cost/resource budget exceeded |

The exact mapping between domain errors and HTTP response codes is an implementation decision recorded in the OpenAPI and API tests. Do not use HTTP 200 to hide infrastructure errors.

## 3. Scenario creation and Run creation contract

`POST /scenarios` accepts a create envelope: `project_id`, `name`, `target_id`, `contract_id`, `protocol_profile`, `seed`, `initial_state`, `fault_plan`, `observation`, and default `agent_profile` (plus optional provider/server profile and experiment-arm settings). The server generates `scenario_id` and `version`, then stores immutable `target_ref` and `contract_ref` resolved from the selected records. The persisted object must validate against `scenario.schema.json`.

`POST /runs` requires only `scenario_id`. An optional `agent_profile_override` may replace the Scenario default for that Run; the effective profile and its hash must be snapshotted. Do not use an ambiguous `agent_profile` field at both levels.

### ID model (frozen)

- `contract_id` and `scenario_id` **path parameters** in OpenAPI are row UUIDs in `control.effect_contracts` / `control.scenarios`.
- The same-named fields **inside** contract/scenario JSON are human-stable business keys (`refund-write-v1`, `refund-late-commit-read-lag-v1`). They are not API resource IDs.
- Every create response returns the generated row ID (`id` or `run_id`) and a `Location` header where applicable.
- Never pass a business key where a row UUID is required; never use a JSON-RPC request ID or trace ID as a business key.
- The authoritative field list is in `docs/03_architecture/state_model.md` §6.

### Run snapshot fields

A Run request must snapshot:

- immutable Scenario version/hash;
- immutable Effect Contract version/hash;
- Target ID and approved protocol profile;
- Agent Adapter profile and model metadata (when applicable);
- Seed, fault schedule and observation deadline;
- budget (steps/time/cost);
- sandbox identifier and data namespace.

Changing a Contract or Scenario after a Run begins creates a new version; historical Runs must retain the original hashes.

## 4. Event pagination

`GET /runs/{run_id}/events?after_sequence=N` returns events where `sequence_no > N`, ordered ascending. `sequence_no` is monotonic per Run. Event rows are append-only. Corrections are represented as additional events; never update old evidence.

`GET /runs/{run_id}/timeline` uses the same cursor (`after_sequence`, `limit`) over the same global sequence and returns `has_more` / `next_after_sequence` with the three lanes. Paging the timeline never changes lane membership; a page can contain events for any lane, and clients append by `event_id`.

A later UI may use SSE/WebSocket for live updates, but event retrieval semantics must remain sequence-based so reconnection does not depend on MCP `Last-Event-ID` semantics. The control-plane OpenAPI does not define an SSE endpoint in this freeze; treat it as a deferred implementation choice, not a missing contract.

## 5. Oracle report baseline and delta semantics

A Run report must carry `baseline_effect_count`, `final_effect_count`, and `delta_effect_count`, plus baseline/final/delta amount values and snapshot identifiers. `delta_*` fields mean the difference attributable to this Run, not the lifetime total in the business ledger. The subtraction is valid only for the same scoped entity/currency and an authoritative monotonic ledger. If those conditions cannot be established, the delta is `null` and the result is `UNKNOWN`; do not infer a zero effect from a missing row or changed read projection.

## 6. Verdict semantics

- `PASS`: the Oracle has sufficient authoritative evidence and every required contract invariant passed.
- `FAIL`: authoritative evidence proves one or more invariants were violated.
- `UNKNOWN`: required evidence could not determine the final state.
- `ERROR`: the test harness itself failed before it could make a valid verdict.
- `CANCELLED`: the Run was cancelled before a business verdict; the Oracle outcome may still be `UNKNOWN`, `IN_FLIGHT`, or `CANCELLED_BEFORE_COMMIT`. Cancellation is not rollback.

`Run.state=COMPLETED` means the experiment finished; it does not mean `Run.result=PASS`. See `docs/03_architecture/state_model.md` for the full state/outcome mapping.

## 7. Violation code registry

Report and event reason codes must use this registry (or a namespaced `custom.` code):

| Code | Meaning |
|---|---|
| `MAX_EFFECT_COUNT_EXCEEDED` | More effects than `max_effects_per_action` |
| `TOTAL_AMOUNT_MISMATCH` | Aggregate amount differs from the contract invariant |
| `CURRENCY_MISMATCH` | Effect currency differs from the contract |
| `FIELD_MISMATCH` | A required effect field differs from the contract |
| `MISSING_IDEMPOTENCY_KEY` | Contract requires a key but the attempt omitted it |
| `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH` | Same key reused with a different effect payload |
| `EVIDENCE_INSUFFICIENT` | Oracle evidence cannot support a definitive verdict |
| `CORRELATION_UNKNOWN` | Causal edge cannot be established |

Do not use `TOTAL_REFUND_AMOUNT_MISMATCH` or `DUPLICATE_EFFECT` as a machine code; `DUPLICATE_EFFECT` is only a human scenario label.

## 8. Authentication and secret-safe fields

- FastAPI rejects missing/invalid bearer tokens with `401`; authorization failures use `403`.
- `/docs`, `/redoc` and `/openapi.json` are non-health endpoints: disable or Bearer-protect them.
- `/health` exposes only non-sensitive liveness/readiness/version fields and does not reveal configuration or secrets.
- The UI bootstrap token, API bearer token and session signing secret are three distinct values. The API token is never exposed to browser code.
- BFF mutation routes validate session, exact `Origin`, `ASL_ALLOWED_HOSTS`, `Sec-Fetch-Site: same-origin`, and session-bound `X-ASL-CSRF`. CORS is disabled for the local UI/API path.
- See `docs/08_operations/local_authentication.md` for exact cookie attributes and bootstrap flow.

## 9. Secret-safe fields

The API never accepts raw Oracle credentials in Scenario/Contract JSON. `auth_ref` and `config_ref` are server-side references. Raw Authorization headers, cookies, API keys and unredacted body fields must not be returned by API endpoints or report exports.

## Local browser BFF routes (Next.js, not FastAPI OpenAPI)

The browser-facing auth/session routes are specified in `docs/08_operations/local_authentication.md`: `POST /api/auth/login`, `GET /api/auth/csrf`, `POST /api/auth/logout`, and the fixed allowlisted `/api/control/{path}` BFF. These routes are intentionally not mixed into the FastAPI Control API OpenAPI document. The BFF must not accept arbitrary upstream URLs. The FastAPI API remains Bearer-protected; `/health` is the only unauthenticated FastAPI path.
