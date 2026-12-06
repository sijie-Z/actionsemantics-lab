# 系统架构设计

## 1. 架构目标

- 对 MCP Streamable HTTP 做可控代理与协议生命周期观测。
- 把协议请求与服务端/下游业务提交边界分开建模。
- 从独立后端读取业务效果，而不是从被测 Agent 或 MCP response 推断。
- 让相同故障计划可重复执行。
- 保持架构小而清晰，单人可开发和调试；MVP 单 Worker、PostgreSQL、Docker Compose。

## 2. 总体架构

```mermaid
flowchart TB
  UI[Next.js Web UI] --> API[FastAPI Control API]
  API --> DB[(PostgreSQL Control DB)]
  API --> Q[Run Scheduler / Single Worker]
  Q --> AG[Agent Adapter\nScripted + optional LLM]
  AG --> MCPClient[Official MCP Client]
  MCPClient --> PX[Protocol-aware MCP Proxy]
  PX --> MCPServer[Reference / User MCP Server]
  MCPServer --> Payment[Payment Simulator / Business Backend]
  Payment --> Ledger[(Provider Effect Ledger)]
  OR[Independent Effect Oracle\nRead-only DB/API] --> Ledger
  OR --> DB
  PX --> DB
  MCPServer --> DB
  Q --> DB
  API --> Reports[Report & Replay Service]
  Reports --> DB
```

## 3. Trust boundaries

1. **Control Plane (trusted test controller)**：Scenario、Contract、fault schedule、Oracle credential、score/acceptance logic、artifact signing/manifest。
2. **Agent Plane (untrusted behavior under test)**：Deterministic or LLM agent and MCP client. It must not receive Oracle credentials or scorer internals.
3. **Proxy Plane (instrumentation boundary)**：observes/forwards requests, injects configured transport faults. It must not silently alter business arguments.
4. **Target Plane (MCP Server)**：the server implementation under test. It receives the normal MCP protocol request.
5. **Business Backend Plane**：test-only payment/ledger services; the independent Oracle reads from here using a separate read-only identity.

These are logical trust boundaries in Compose; production-grade multi-tenant isolation is not an MVP claim. Run untrusted external code only in a separately hardened environment after security review.

## 4. Component responsibilities

### 4.1 Web UI (Next.js)

- Workspace / target setup.
- Contract YAML editor with client-side syntax feedback and server-side schema validation.
- Scenario and fault schedule builder.
- Run status / event streaming.
- Three-lane timeline: Agent, MCP protocol, backend effect.
- Compatibility and reliability matrix.
- Report preview, JSON/HTML/JUnit export, static replay viewer.

UI never makes direct business/Oracle calls. It queries the Control API.

### 4.2 Control API (FastAPI)

- Auth: MVP local single-user mode; no multi-tenant RBAC. FastAPI requires `Authorization: Bearer ASL_CONTROL_API_TOKEN` on every route except `/health`; browser traffic goes through same-origin Next.js BFF with a signed HttpOnly session and session-bound CSRF token. The FastAPI bearer token is server-side only. See `docs/08_operations/local_authentication.md`.
- CRUD for projects, targets, contracts, scenarios, runs.
- Validate target allowlist and credentials reference.
- Start/cancel/replay runs.
- Query event timelines and reports.
- Expose typed API models and OpenAPI. The OpenAPI root security requirement is `LocalControlBearer`; `/health` explicitly opts out.

### 4.3 Orchestrator / Worker

- Loads an immutable scenario version.
- Resets reference test state.
- Creates `run_id`, `logical_action_id`, `attempt_id` mapping as configured.
- Starts deterministic or real LLM Agent adapter.
- Schedules Proxy faults and service-side hooks separately.
- Runs Oracle before/after/at observation milestones.
- Emits append-only `RunEvent` records.
- Finalizes run using explicit outcome classification.

MVP uses one worker process. PostgreSQL is the queue/status store; do not add Redis until an actual throughput requirement exists.

### 4.4 Agent Adapter

Interface:

- `prepare(run_context, mcp_endpoint, scenario) -> PreparedAgent`
- `execute(goal) -> AsyncEventStream`
- `cancel(reason)`
- `close()`

MVP implementations:
- `ScriptedAgentAdapter`: deterministic fixed call/decision sequence, no API key.
- `RealLLMAgentAdapter`: one provider + one selected tool-use pattern; user-configured key, fixed budget, model version persisted.

An optional `LocusAdapter` is P1. Do not implement an entire generic multi-framework matrix at once.

### 4.5 Protocol-aware Proxy

Responsibilities:
- Streamable HTTP POST forwarder.
- Header parsing (`Mcp-Method`, `Mcp-Name`, protocol metadata) when present/required by profile.
- JSON-RPC Body parsing for request ID, method, params, tool arguments.
- Header/body cross-check (e.g. method/tool mismatch).
- Request/response streaming (including SSE) without buffering entire response.
- Track client disconnect, upstream disconnect, timeout, cancellation and final response independently.
- Inject only configured transport-level faults.

Must not:
- Automatically add business idempotency key to subject requests.
- Change amount/order ID/reason/tool args unless a clearly marked test-mutator scenario explicitly requests it.
- Claim it can control arbitrary database commit timing.

### 4.6 Reference MCP Server

- Implements `issue_refund` and `get_refund_status`.
- Uses the official MCP Python SDK v2.3.0 as the starting pin; Gate 0 must recheck the latest stable release and runtime behavior.
- One `streamable_http_app()` serves both modern `2026-07-28` and handshake-era clients; the SDK routes by protocol version.
- For modern cancellation tests, keep request-scoped SSE enabled (`json_response=False`). `json_response=True` disables handler cancellation for a modern request.
- For legacy cancellation/session tests, keep `stateless_http=False`; legacy session records are in-process, so compatibility tests run on the single MVP worker (or use sticky routing in a multi-worker deployment).
- In the controlled 2x2 experiment, MCP Server local idempotency is disabled; the tool forwards an optional stable business key to the Payment Simulator. The Proxy never inserts or rewrites it.
- Has test-only hooks to pause after accept, before commit, after downstream commit, and before response.
- Hooks are disabled unless `ASL_TEST_MODE=true` and the server is in the local test network.
- Emits `server_execution_id` and canonical phase events.

### 4.7 Payment Simulator / Provider Boundary

- Separate process/service and DB role from the MCP Server. For MVP, use the same local PostgreSQL instance but a separate `provider` schema and independent transaction/credentials; this is a logical service boundary, not independent database failure-domain isolation.
- Persists `provider.idempotency_records` when a stable key is present and the authoritative `provider.refund_effects` ledger. In the controlled MVP 2x2 baseline, MCP Server local dedup is disabled so the downstream provider key is the isolated factor.
- Supports provider idempotency ON/OFF, same-key/same-payload replay, same-key/different-payload conflict, delayed commit and deterministic provider response loss.
- Supports delayed read-model visibility in a separate projection table.
- Never calls real payment providers.
- A future stronger profile may run the provider simulator on a separate PostgreSQL instance to test database-level failure-domain separation.
- Run database retention: `python scripts/run_db_retention.py --days 14`
  (dry run) or `--apply`; only terminal runs older than the cutoff are eligible,
  and control evidence is retained.
- Optional provider-instance overlay: `infra/compose.provider-isolated.yml` puts
  provider jobs/effects/read-model on a separate PostgreSQL instance; the Oracle
  reads business identity from the main instance and provider evidence from the
  provider instance.
- Optional per-run database profile: `ASL_RUN_DB_PROFILE=database` clones
  `asl_run_template` for each run. MCP, Payment and Oracle derive the database
  from the run id; data is physically separate per run but still on one local
  PostgreSQL instance. The shared profile remains the default outside Compose.

### 4.8 Independent Effect Oracle

- Separate read-only credentials and process boundary.
- Reads only explicitly scoped entities (e.g. `refund_case_id`/`order_id`) from `provider.refund_jobs`, `provider.refund_effects`, `business.refund_cases` and the allowed read-model projection. `refund_jobs` is authoritative for accepted/in-flight operation state; `refund_effects` is the source of committed effect count; the read-model projection is never authoritative for retry safety.
- Takes baseline snapshot before action and final/repeated snapshots after scheduled observation points.
- Returns `observed_effects`, `amount_total`, `status`, `observed_at`, `source`, `query_version`, `snapshot_hash`, `link_method`, and evidence `confidence`.
- Reports `UNKNOWN` when authoritative visibility is insufficient; `PENDING_VISIBILITY` is not a final failure.
- Does not read provider idempotency records and does not share secret credentials with Agent/Proxy/MCP server.

### 4.9 Evidence / Replay

- Append-only event list with sequence numbers.
- Store scenario version, protocol profile, dependency versions, model metadata, seed, fault schedule and sanitized inputs.
- Replay creates a fresh sandbox and replays a selected scenario; it must not blindly replay a historical network request against a real service.
- A replay restores the source run's configuration snapshot: agent profile/strategy, provider profile, fault plan, attempt plan, observation window, max duration, cost budget and (for LLM runs) the model, sampling limits, pricing and prompt/tool-schema identity. Scenario-content or LLM code-identity drift returns 409; behavioral LLM settings are restored from the snapshot, while `ANTHROPIC_API_KEY` comes from the environment and the recorded base URL must match the configured `ASL_LLM_BASE_URL` (ADR-005).
- `same_seed` restores the source seed; `modified_seed` uses an explicit seed or the source seed plus one. Proxy-layer faults execute through the same run-scoped in-process proxy path as a new run.
- The replay run stores a canonical `replay_manifest` (source run, resolved configuration, restored/overridden fields, SHA-256 digest) in its `config_snapshot`. The digest proves the manifest bytes have not changed; it is not a determinism or exactly-once claim.
- Normal run snapshots carry a `snapshot_seal` over all other configuration fields, resealed after isolation metadata is appended. Replay verifies it before restoring and records `source.sealed`; legacy unsealed snapshots remain replayable and are marked unsealed. The seal is tamper-evident, not tamper-proof (ADR-006).
- Replay snapshots record `replay_chain` (`root_run_id`, `depth`) and the manifest records `chain` and `target` (source/resolved refs and environment profiles, `overridden`, `environment_changed`). Chains deeper than 3 are rejected. Legacy unsealed sources remain replayable and are marked `snapshot_sealed: false`; `ASL_REQUIRE_SEALED_REPLAY=1` rejects them (ADR-007).
- Static online demo uses pre-recorded, sanitized runs only.

Reference MCP 工具的精确输入/输出语义见 [`reference_tool_contracts.md`](reference_tool_contracts.md)。事件名称及 fault trigger 的规范词汇见 [`event_catalog.md`](event_catalog.md)。Fault Plan 使用该目录中的事件门控，不允许未登记的隐式 trigger。

## 5. Runtime flow

1. User submits Scenario + Contract.
2. API validates schema and target allowlist.
3. Worker creates Run and immutable scenario snapshot.
4. Oracle captures pre-run business baseline.
5. Proxy starts with selected protocol profile and fault schedule.
6. Agent connects and performs tool calls.
7. Proxy records HTTP/MCP events; reference server records execution phases; backend writes actual effects.
8. Fault scheduler fires at configured phase/time.
9. Oracle performs status/effect read at defined checkpoints.
10. Worker closes streams, flushes events, captures final Oracle snapshot.
11. Contract Engine evaluates effect constraints and reports outcome.
12. Report generator writes HTML/JSON/JUnit and Replay metadata.

## 6. Outcome model

Run state is not a single boolean.

- `PASS`: all required contract assertions have sufficient evidence and pass.
- `FAIL`: at least one confirmed violation (e.g. duplicate effect, argument mismatch, unauthorized effect).
- `UNKNOWN`: required business outcome cannot be determined within observation policy.
- `ERROR`: test infrastructure failed before a trustworthy evaluation could be made.
- `CANCELLED`: user or system cancelled the test; not synonymous with business action cancelled.

Action outcome:
- `NOT_DISPATCHED`
- `IN_FLIGHT`
- `PENDING_VISIBILITY`
- `COMMITTED`
- `FAILED_CONFIRMED`
- `CANCELLED_BEFORE_COMMIT`（只允许有持久化 provider 取消状态且 Oracle 确认零效果）
- `UNKNOWN`

## 7. Failure injection boundary table

| Fault | Injection owner | What it means | What must be observed |
|---|---|---|---|
| Before-forward drop | Proxy | Request never reaches upstream | no server execution / no effect |
| Client response timeout | Proxy | Client deadline reached | upstream may still be running; observe separately |
| Downstream SSE close | Proxy/transport | Client closes response stream | whether close is propagated upstream and server cancel observed |
| Post-commit response drop | Proxy or server response hook | Business committed, response absent | one effect exists despite caller timeout |
| Detached late commit | Reference Server / Payment Simulator | durable work continues after request/ack ends | delayed effect after timeout |
| Read-model lag | Business service/read API | commit not yet visible to status query | `PENDING_VISIBILITY` / `UNKNOWN` |
| Duplicate delivery | Proxy | same logical operation delivered again; Request ID mode explicitly stated | attempt/request/effect counts |
| Partial write | Backend fixture | some but not all effects commit | partial state and compensation semantics |

## 8. Deployment topology (MVP)

- `web`: Next.js UI.
- `api`: FastAPI control API.
- `worker`: one asynchronous worker.
- `postgres`: control and reference business database (schemas separated; separate credentials).
- `mcp-refund-server`: reference MCP service.
- `payment-sim`: test-only payment backend.
- `proxy`: protocol-aware reverse proxy / fault scheduler.

No Redis/Kafka/Kubernetes in MVP.

## 9. Scaling path (not MVP)

- Move worker queue to an external queue only after measured need.
- Split each run into isolated Docker network and disposable DB schema/database.
- Use blob storage for large event/artifact bundles.
- Add multiple worker leases and fencing tokens.
- Support remote staging targets with explicit trust setup and customer-controlled Oracle.
- Add OTLP export and external trace backends; preserve event schema compatibility.
