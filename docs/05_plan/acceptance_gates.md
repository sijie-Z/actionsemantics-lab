# Milestone Acceptance Gates

> **Scope checklist, not live verification.** Current evidence/status is in `docs/IMPLEMENTATION_STATUS.md` and `_GATE_EVIDENCE/`; unchecked boxes here describe planned acceptance scope and may predate post-RC implementation.


**Authority:** This file is the only acceptance language for the project. `START_HERE_FOR_AGENT.md` describes implementation phases; `task_backlog.yaml` describes work breakdown; `GATE_MAP.md` maps them. When they disagree, this file and `GATE_MAP.md` win.

**Rule:** A gate is VERIFIED only with evidence at the named path, a supervisor re-run of the read-only commands, and a read-back of the claimed commit. "Code generated" is not "verified". `_GATE_EVIDENCE/GATE_EVIDENCE.json` records commit/command/exit-code/artifact/hash and is schema-checked by `scripts/validate_specs.py`; it is a provenance aid, not a substitute for the supervisor re-run.

---

## Gate 0 — Protocol and SDK feasibility

Scope: SDK pin, modern/legacy paths, request-scoped SSE cancellation, and a **no-fault transparent proxy spike**. Strict Header/Body validation belongs to Gate 2.

- [ ] Exact SDK version pinned (`mcp==2.3.0`, or a newer stable version verified by ADR).
- [ ] Modern 2026-07-28 tool call passes; actual `client.protocol_version` recorded.
- [ ] Legacy 2025-11-25 client path passes, or an SDK limitation is documented with reproduction.
- [ ] Modern request-scoped SSE: `json_response=False`, `progress_callback` wired, `ctx.report_progress()` observed, response `Content-Type: text/event-stream`, stream close treated as cancel. A JSON response is `NOT_APPLICABLE`, never PASS.
- [ ] `json_response=True` negative control recorded (no handler cancellation).
- [ ] Client disconnect, upstream abort attempt, and server cancellation observation are three separate events.
- [ ] No-fault transparent proxy spike forwards JSON and SSE incrementally, does not rewrite JSON-RPC ID/business params, and records first-byte before completion.
- [ ] Header/Body strict consistency is **not** required here; it is Gate 2 (ASL-0202).

**Evidence:** `_GATE_EVIDENCE/gate0_protocol.md` + raw HTTP/SSE captures.
**Fail action:** do not build UI. Resolve SDK/proxy feasibility or narrow proxy scope; record the limitation in `IMPLEMENTATION_STATUS.md`.

---

## Gate 1 — Independent truth

- [ ] Reference refund service writes to the business ledger.
- [ ] Oracle reads the ledger through a read-only role, using explicit column lists (no `SELECT *`/ORM full-row reads).
- [ ] Agent/Proxy process environment does not contain `ORACLE_DATABASE_URL`.
- [ ] Oracle sees 1 effect after a normal refund.
- [ ] Oracle identifies 2 effects after a deterministic duplicate fixture using two distinct `provider_operation_id` values (ASL-0107).
- [ ] Oracle returns `PENDING_VISIBILITY` or `UNKNOWN` when the read model is stale and no authoritative state is available; it does not return `FAILED`.
- [ ] Runtime LOGIN-role negative tests pass for the Gate 1 tables.

**Evidence:** `_GATE_EVIDENCE/gate1_db_oracle.md` + psql/pytest output.
**Fail action:** stop; without an authoritative Oracle no PASS/FAIL anywhere is valid. Fix ledger/roles/seed before Gate 2.

---

## Gate 2 — Fault reproducibility

- [ ] Modern Header/Body strict validation: missing/mismatched `MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name` rejected with 400/`-32020` before forwarding; Base64 sentinel decoded; notification POST tested separately.
- [ ] Before-forward drop results in zero effects.
- [ ] Post-commit response loss shows the effect committed and the caller response absent.
- [ ] Detached late commit completes after the client-facing timeout; the fault owner is `payment_simulator`, not the proxy.
- [ ] Cancellation before commit is observed by the fixture server and stops the test operation.
- [ ] Same fault seed reproduces the same scheduler plan 10/10 times.
- [ ] Actual wall-clock timing may vary; the report shows scheduled vs actual time.
- [ ] Fault IDs are namespaced (`PM-F-*` protocol matrix, `SC-F-*` scenario catalog, `FC-*` scenario instance) and every event-gated fault declares `max_fires`/`attempt_numbers`.

**Evidence:** `_GATE_EVIDENCE/gate2_faults.md` + 10-run comparison.
**Fail action:** stop; do not claim commit-boundary behavior. Record which fault owner is missing and narrow the claim.

---

## Gate 3 — Contract correctness

- [ ] Same Key + same canonical effect payload does not create a second effect.
- [ ] Same Key + changed effect payload is rejected with `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH`.
- [ ] A different Key is a distinct logical operation only when the contract says it is; otherwise it is a contract violation.
- [ ] `ignored_fields` (including `reason`, `idempotency_key`, `span_id`) do not change the fingerprint.
- [ ] Fields that change the real business effect do change the fingerprint.
- [ ] Amount uses integer minor units / Decimal; float is rejected.
- [ ] Scenario, dry-run and replay seeds are bounded to the RFC 8785 JCS safe integer maximum in the API, and `control.scenarios.seed` / `control.runs.seed` enforce the same bound at the database layer.
- [ ] Contract evaluation (ASL-0406) produces PASS/FAIL/UNKNOWN and violations from Oracle snapshots; it never upgrades UNKNOWN to PASS/FAIL.

**Evidence:** `_GATE_EVIDENCE/gate3_contract.md` + fingerprint vectors + contract-evaluator tests.
**Fail action:** stop; contract/fingerprint errors invalidate every verdict. Fix vectors and schema before UI.

---

## Gate 4 — Causal evidence

- [ ] Run, Logical Action, Attempt, MCP Request, Server Execution and Effect IDs persisted.
- [ ] Request ID changes across retries without losing logical action grouping.
- [ ] Each causal edge has a `link_method` (EXPLICIT/CONTRACT/HEURISTIC/UNKNOWN) and separate evidence `confidence` (HIGH/MEDIUM/LOW/UNKNOWN).
- [ ] Report-level `link_method`/`confidence` use the weakest contributing edge (see `state_model.md`).
- [ ] SDK v2.3.0 HeaderMismatch tool re-list/retry is tagged `CLIENT_SDK`; the first rejected call has zero effect.
- [ ] `trace_id` is optional observation metadata only.
- [ ] Oracle evidence is separate from the Agent response.
- [ ] Append-only event API enforces monotonic `sequence_no` per Run; events are immutable.

**Evidence:** `_GATE_EVIDENCE/gate4_causal.md` + event assertions.
**Fail action:** downgrade unsupported edges to HEURISTIC/UNKNOWN; do not claim causal proof.

---

## Gate 5 — Product end-to-end

- [ ] User can create project/target/contract/scenario (ASL-0006 + ASL-0401).
- [ ] User can start a scripted run through the Worker/Orchestrator (ASL-0605).
- [ ] UI shows run lifecycle and live/near-live events.
- [ ] Three-lane timeline shows Agent, MCP and Backend events.
- [ ] Reliability report shows contract verdict and actual effect count.
- [ ] Replay runs only in a fresh registered sandbox (ASL-0604, P0).
- [ ] Normal run `config_snapshot` values are sealed at creation and resealed after later metadata is appended; `GET /runs/{id}` and replay reject a seal mismatch, and the replay manifest records whether the source snapshot was sealed.
- [ ] Replay restores the source configuration, including initial state, expected contract and (for LLM runs) the recorded model, sampling limits, pricing and budget; it records a canonical, SHA-256-verifiable replay manifest that also seals the replay snapshot body. Scenario-content or LLM code-identity drift is rejected with 409, and the API key is never sent to an endpoint other than the configured `ASL_LLM_BASE_URL`.
- [ ] HTML/JSON/JUnit artifacts export successfully (ASL-0704, P0).
- [ ] `GET /runs` list exists and is used by the Run list view.
- [ ] `UNKNOWN` is never rendered as PASS.

**Evidence:** `_GATE_EVIDENCE/gate5_e2e.md` + Playwright/report artifacts.
**Fail action:** do not call the product end-to-end; fix the missing CRUD/Worker/report/replay slice.

---

## Gate 6 — Security and packaging

- [ ] Default target allowlist blocks arbitrary production/public endpoints; Payment Simulator is **not** a target.
- [ ] SSRF tests block cloud metadata/link-local/loopback escapes except an explicit local fixture route; DNS-resolved IPs are rechecked.
- [ ] Oracle read-only grants verified by negative write test.
- [ ] Oracle cannot read MCP Server or provider idempotency tables/digests; it reads only authoritative provider effects and approved read projection.
- [ ] Sensitive credentials absent from logs, reports, browser bundles, HTML, storage and source maps.
- [ ] No Docker socket in Agent/target container; containers run non-root where feasible.
- [ ] Docker Compose starts the full stack from a clean checkout; all services healthy; ports localhost-only.
- [ ] Static demo cannot trigger live runs (design/config check; implementation may remain M7).
- [ ] FastAPI returns `401` (not `403`) without/with invalid `ASL_CONTROL_API_TOKEN` on every non-health endpoint, including `/docs`, `/redoc` and `/openapi.json` (which must be disabled or protected).
- [ ] `/health` returns no secrets or sensitive configuration.
- [ ] Browser BFF mutations reject missing/wrong Origin, `Origin: null`, cross-site Fetch Metadata, missing/invalid `X-ASL-CSRF`, and non-allowlisted Host.
- [ ] Session cookie is `HttpOnly`, `SameSite=Strict`, `Path=/`, ≤8h, `Secure` under HTTPS; login/mutation responses use `Cache-Control: no-store`.
- [ ] FastAPI bearer token never appears in browser JS, HTML, localStorage, logs or exported artifacts.
- [ ] Runtime DB-role negative tests prove `asl_control_login` cannot UPDATE/DELETE `control.run_events`, `control.oracle_snapshots`, `control.effect_contracts`, `control.scenarios`, and `asl_payment_login` cannot UPDATE/DELETE `provider.refund_effects`.
- [ ] Negative tests also cover `control.artifacts`, `business.orders`, `business.refund_cases`, `provider.refund_jobs`, `provider.idempotency_records`, `business.refund_read_model`, column-level digest access, default ACLs and role attributes (no superuser/createdb/createrole/bypassrls).
- [ ] HTML reports escape untrusted tool output/agent traces and set a CSP / anti-clickjacking header, or the gap is explicitly recorded in `limitations`.

**Evidence:** `_GATE_EVIDENCE/gate6_security.md` + compose/curl/psql output.
**Fail action:** do not publish or demo; fix security/packaging first.

---

## Gate 7 — Competitive differentiation

- [ ] Compare current versions of Agent Effects Testkit, CATT, MCP Failure Lab and AgentCheck (plus LIMBO/IdempotencyBench public tasks where feasible).
- [ ] For each exact workflow, record tested commit/release, license, command and output.
- [ ] Run all six exact-workflow steps: profile-scoped write; request-level stream close/cancel observation; post-commit response drop; late commit under read lag; independent Oracle durable effect; unified protocol+backend causal timeline.
- [ ] Identify at least one material protocol lifecycle + business effect workflow not directly covered at equal fidelity by the nearest projects.
- [ ] If none, stop claiming standalone novelty; reposition as an interoperability extension or upstream contribution.
- [ ] Early probe (ASL-0007) result is recorded before M1; Gate 7 is the formal re-run.

**Evidence:** `_GATE_EVIDENCE/gate7_parity.md` + filled `competitor_parity_template.csv`.
**Fail action:** if no unique workflow, stop standalone-platform claims and reposition as adapter/upstream contribution.
