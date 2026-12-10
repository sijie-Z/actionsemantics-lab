# PRD Traceability Matrix

This matrix links the PRD functional requirements to Gates, backlog tasks, current status and evidence. It is a delivery aid; `acceptance_gates.md` remains the only acceptance authority.

Status values: **DONE** = exercised by tests/evidence; **PARTIAL** = implemented but a named acceptance part is missing; **OPEN** = not implemented; **P1/P2** = explicitly outside the current Gate.

## 1. Workspace / Target

| FR | Gate | Task | Status | Evidence / gap |
|---|---|---|---|---|
| FR-001 Project create/list | 5 | ASL-0006 | DONE | `GET/POST /projects`; `test_gate5.py` |
| FR-002 Register MCP target (URL/profile/auth_ref/allowlist) | 5 | ASL-0006 | DONE | `POST /targets`; local allowlist test |
| FR-003 Target capability/version/last-seen | 5 | ASL-0006 | DONE | Explicit probe persists server name/version, negotiated protocol, capabilities, instructions, last_seen_at, probe_count and redacted error |
| FR-004 Default deny public/production | 5/6 | ASL-0006/0802 | PARTIAL | host allowlist implemented; SSRF/DNS recheck is Gate 6 |

## 2. MCP Proxy / Protocol Adapter

| FR | Gate | Task | Status | Evidence / gap |
|---|---|---|---|---|
| FR-010 POST JSON/SSE transparent | 0/2 | ASL-0101/0201 | DONE | Gate 0 tests; `services/proxy/app.py` |
| FR-011 Header/Body validation, Base64 sentinel | 2 | ASL-0202 | DONE | `test_gate2.py`; `-32020` |
| FR-012 Protocol version/JSON-RPC/method/timestamps | 2/4 | ASL-0201/0404 | DONE | run events + `control.mcp_requests` |
| FR-013 Modern request-scoped SSE cancel | 0 | ASL-0102 | DONE | Gate 0 cancel tests |
| FR-014 Legacy session/cancel | 0/2 | ASL-0204 | DONE (proxy limitation documented) | legacy client through proxy basic call + notifications/cancelled reach upstream; GET back-channel/DELETE not proxied (405) |
| FR-015 Transparent no-fault path | 2 | ASL-0201 | DONE | Gate 2 proxy tests; body hash compare |
| FR-016 Cancellation attempted/observed/effective/unknown | 0/2 | ASL-0203 | PARTIAL | Gate 2 cancel is provider-layer; full transport→provider chain is Gate 5/6 |

## 3. Fault Scheduler

| FR | Gate | Task | Status | Evidence / gap |
|---|---|---|---|---|
| FR-020 Seeded deterministic schedule | 2 | ASL-0301 | DONE | scheduler fingerprint 10/10 |
| FR-021 Fault layer separation | 2 | ASL-0301 | PARTIAL | worker-controlled product faults + Proxy reference faults exist; Proxy-originated evidence now streams from the standalone proxy when configured (X-ASL-Run-Id + evidence env); request-record correlation from proxy events is now implemented; unified scheduler process and request-record-level correlation still open |
| FR-022 Before dispatch/drop | 2 | ASL-0302 | DONE | zero effects test |
| FR-023 Gateway cancellation | 2 | ASL-0305 | PARTIAL | provider cancel + Gate 0 SSE cancel; combined chain open |
| FR-024 Post-commit response loss | 2 | ASL-0303 | DONE | 1 effect, caller 504 |
| FR-025 Detached late commit + read lag | 2 | ASL-0304 | DONE | ACCEPTED→IN_FLIGHT→COMMITTED; read lag |
| FR-026 Duplicate delivery | 2 | ASL-0306 | DONE | Same-key duplicate delivery / logical retry: one effect and PASS; distinct attempt/request IDs recorded |
| FR-027 Same-key/different payload | 3 | ASL-0403 | DONE | Gate 1 mismatch test |
| FR-028 Concurrent write/partial commit | 3 | ASL-0306 | DONE | Wall-clock concurrent attempts; `crash_after_backend_success_before_response_record` produces Oracle effect 1 but local ERROR/UNKNOWN, never PASS |
| FR-029 Fault plan dry-run | 2 | ASL-0301 | DONE | `POST /fault-plans/dry-run` validates and simulates firing without a target or DB write; `/faults` UI |

## 4. Effect Contract

| FR | Gate | Task | Status | Evidence / gap |
|---|---|---|---|---|
| FR-030 YAML/JSON contract + schema validation | 3 | ASL-0401 | DONE | Pydantic + JSON Schema |
| FR-031 Canonical payload fingerprint | 3 | ASL-0402 | DONE | RFC 8785 vectors |
| FR-032 Same key/same payload → original/in-progress | 1/3 | ASL-0403 | DONE | Gate 1 same-key replay |
| FR-033 Same key/different payload → conflict | 1/3 | ASL-0403 | DONE | `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH` |
| FR-034 Missing key behavior/contract violation | 3 | ASL-0401/0406 | PARTIAL | no silent key injection; contract evaluator lacks full missing-key evidence path |
| FR-035 Read lag → UNKNOWN/PENDING | 1/3 | ASL-0405/0406 | DONE | Gate 1 stale-read UNKNOWN; evaluator UNKNOWN |

## 5. Independent Oracle

| FR | Gate | Task | Status | Evidence / gap |
|---|---|---|---|---|
| FR-040 Reference Postgres Oracle, read-only role | 1 | ASL-0405 | DONE | Gate 1 role/column grants |
| FR-041 baseline/final scoped snapshot | 4 | ASL-0405 | DONE | RunStore snapshots; Gate 4 delta test |
| FR-042 actual count/status/amount | 1 | ASL-0405 | DONE | OracleReader |
| FR-043 evidence source/observed_at/confidence | 1 | ASL-0405 | DONE | snapshot fields |
| FR-044 generic Oracle Adapter | 3 | ASL-0405 | DONE | Pluggable `OracleAdapter`: default PostgreSQL reader + optional local-only HTTP adapter; run/order scope; unavailable -> UNKNOWN |
| FR-045 Oracle creds not exposed | 1 | ASL-0407 | DONE | subprocess import test; Gate 6 container test still needed |

## 6. Correlation

| FR | Gate | Task | Status | Evidence / gap |
|---|---|---|---|---|
| FR-050 six-level IDs | 4 | ASL-0404 | DONE | `test_gate4.py` |
| FR-051 deterministic context/business entity link | 4 | ASL-0404 | DONE | logical_action + refund_case_id |
| FR-052 protocol + business dual track | 4/5 | ASL-0404/0602 | DONE | `/runs/{id}/timeline` |
| FR-053 link_method/confidence labels | 4 | ASL-0404 | DONE | events; weakest aggregation in evaluator |
| FR-054 OTel trace/span optional, not identity | 4 | ASL-0404 | DONE | same trace/span across distinct actions stays separate; same action across traces stays one action; timeline/report use explicit fields |

## 7. Run / Report / Replay / CI

| FR | Gate | Task | Status | Evidence / gap |
|---|---|---|---|---|
| FR-060 run state lifecycle | 4/5 | ASL-0605 | DONE | worker + API; transition validators still light |
| FR-061 append-only events + sequence | 4 | ASL-0601 | DONE | `test_gate4.py`; UPDATE denied |
| FR-062 three-lane timeline | 5 | ASL-0602 | DONE | `/timeline`; minimal UI not built |
| FR-063 JSON/HTML report + redaction | 5 | ASL-0603 | DONE | evaluator-backed verdict/violations; schema validation; HTML CSP |
| FR-064 Replay fixed fault plan/fresh state | 5 | ASL-0604 | DONE | provisioning creates `CASE/ORDER/PAY-REPLAY-*` per replay; replay PASS; original effects immutable |
| FR-065 Replay prevents real side effects | 5 | ASL-0604 | DONE | local/docker target required; INSERT-only sandbox role; no production target |
| FR-066 JUnit / Pytest case export | 5 | ASL-0704 | DONE | JUnit XML + executable generated Pytest case (subprocess test) |
| FR-067 GitHub Actions example | 5 | ASL-0801 | DONE | Public repo, 9 required checks, real-stack job, CodeQL/secret scanning, branch protection |
| FR-068 static read-only demo | 5 | ASL-0804 / ASL-0902 | DONE | `/demo` renders bundled synthetic run data; no API key, Control API call, or target execution |

## 8. Agent Adapter

| FR | Gate | Task | Status | Evidence / gap |
|---|---|---|---|---|
| FR-070 deterministic adapter | 4/5 | ASL-0501 | DONE | scripted worker |
| FR-071 real LLM adapter | 5 | ASL-0502 | DONE (optional observation lane) | Anthropic Messages tool-call adapter, server-side key, finite budget/timeout, model/version/usage recorded; mocked tests only, no paid call in CI |
| FR-072 compare client/agent profiles | 5 | ASL-0703 | DONE | Reliability Matrix groups runs by protocol profile, agent adapter, contract and fault signature |
| FR-073 Locus adapter | 7 | ASL-0503 (P2) | OPEN | research-only |

## 9. Non-functional requirements (summary)

| NFR | Status | Note |
|---|---|---|
| NFR-001 loopback/internal default | DONE | target allowlist; Compose localhost binding |
| NFR-002 Oracle isolation | DONE (Compose) | only standalone `oracle_service` receives Oracle DB URL; API/worker use scoped HTTP adapter with token/allowlist. Host-run local profile may still use direct DB adapter |
| NFR-003 log redaction | DONE (2026-12-09) | A logging record factory redacts every record before handlers format it; installed in the API, Payment Simulator, MCP refund server, Oracle service and Compose proxy. Patterns cover proxy/component capability query tokens, ASL_*TOKEN env dumps, Bearer values and DB URL passwords; 8 unit tests. See `_GATE_EVIDENCE/log_redaction_services.md`. Pattern-based, not a secret manager. |
| NFR-004 synthetic payment only | DONE | Payment Simulator only |
| NFR-005 seeded reproducibility | DONE | seed + scheduler fingerprint; wall-clock report pending |
| NFR-006 append-only audit | DONE | control role grants + negative test |
| NFR-007 protocol revision labeling | DONE | events/snapshots carry revision |
| NFR-008 single-process modular MVP | DONE | in-process API/worker boundary |
| NFR-009 scripted no-key demo | DONE | scripted run tests |
| NFR-010 static demo safety | DONE | `ASL_PUBLIC_DEMO=true` blocks run/replay |
| NFR-011 proxy p95 <50ms | DONE (local benchmark, 2026-12-09) | `scripts/benchmark_proxy.py`: 200 requests x 3 runs on loopback. Production strict proxy with modern validation: p95 14.3-19.0 ms. Gate 0 transparent proxy: p95 10.9-14.0 ms. Both under the 50 ms target; see `_GATE_EVIDENCE/proxy_p95_benchmark.md`. Local measurement, not a CI SLO gate. |
| NFR-012 integer minor units | DONE | contract/canonical tests reject float |
| NFR-013 event times + sequence | DONE | occurred_at/observed_at/sequence_no |


## 10. Gate 5 status (2026-12-03)

- Backend product slice: **DONE** — CRUD, scripted Worker run, events/timeline, JSON/HTML/JUnit, GET /runs, replay endpoint.
- UI/BFF: **DONE for the local single-user slice** — Next.js workspace/run views, session/CSRF, fixed allowlist proxy, browser screenshots.
- Gate 5 closure: fresh sandbox provisioning, executable Pytest export and evaluator-backed report are DONE. The real-stack Compose smoke now drives S-005/S-006 SSE close (2026-12-08, `_GATE_EVIDENCE/real_stack_sse.md`); worker crash/restart is now covered by a real API-process kill test
(`_GATE_EVIDENCE/worker_process_crash.md`); the close scenarios are also
driven through the workspace UI now (`_GATE_EVIDENCE/ui_close_scenarios.md`).
- Gate 6 is DONE for the implemented baseline: SSRF/DNS policy, full Compose, CSP baseline, secret scanning and Oracle service isolation are covered; missing-header/negative-browser cases remain in the audit backlog (issue #33).


## 11. Gate 6 status (2026-12-03)

- Target allowlist/SSRF/DNS recheck: **DONE** (unit + API tests).
- API 401 matrix, docs disabled, health no secrets: **DONE**.
- DB role negative matrix and Oracle digest isolation: **DONE**.
- BFF Origin/Fetch-Metadata/CSRF/Host/cookie/CSP: **DONE** (CSP allows inline Next bootstrap; nonce/hash later).
- Full Compose stack: **DONE** locally, including an isolated clean-volume stack and real-stack browser run.
- Non-root, no Docker socket, loopback ports, token/log scans: **DONE**.
- **GitHub-hosted CI: DONE as delivery evidence** — PR #2 merged at `2f12d2d`; its stored raw artifact (`_GATE_EVIDENCE/raw/github_ci.txt`) records seven successful jobs. The workflow later grew to eight and nine jobs; later runs are tracked in issue #33 and have no per-PR raw artifact in this pack. Branch protection uses nine required checks. Job count is CI delivery evidence, not the Gate 6 acceptance checklist.
- Compose isolates Oracle in `oracle_service`; only that container receives `ORACLE_DATABASE_URL`. Host-run development can still use the direct PostgreSQL adapter.


## 12. Gate 7 parity (2026-12-03)

- Primary competitors re-pinned and re-run: Agent Effects Testkit (`1dcdc34`, 1/6), CATT (`1c2abbe`, 2/6), MCP Failure Lab (`e8f525e`, 0/6), AgentCheck (`2b89d2c`, 0/6).
- ActionSemantics Lab formal six-step self-check: **6/6** (`scripts/gate7_self_check.py`, commit `b48037f`).
- Material workflow not directly covered at equal fidelity: profile-scoped write → post-commit response loss → detached late commit under **read-model lag** → independent Oracle delta → unified protocol/backend timeline. CATT covers the first four pieces except read-lag; nobody covers the integrated read-lag + timeline workflow.
- Conclusion: **narrow GO**; no standalone novelty for individual capabilities (Oracle, post-commit loss, protocol faults, reports). Position as an extension/interoperability workbench.
- LIMBO not assessed (no public code/data/harness link). IdempotencyBench scripted harness run (46 tests, 320-task grid); real-model pilot not run (API key/budget).
