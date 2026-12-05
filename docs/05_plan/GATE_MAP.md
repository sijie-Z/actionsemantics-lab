# Gate Map — Single Acceptance Language

> **Scope checklist, not live verification.** Current evidence/status is in `docs/IMPLEMENTATION_STATUS.md` and `_GATE_EVIDENCE/`; unchecked boxes here describe planned acceptance scope and may predate post-RC implementation.


**Status:** frozen 2026-12-03 (development pack 1.0.8-contract-freeze)
**Authority:** `docs/05_plan/acceptance_gates.md` is the **only** acceptance language for this project. `START_HERE_FOR_AGENT.md` phases describe implementation order; `task_backlog.yaml` EPICs are work breakdown. When they disagree, this map and `acceptance_gates.md` win.

## 1. Gate ↔ Epic ↔ Milestone

| Acceptance Gate | Scope | Primary EPICs / tasks | Milestone | Exit evidence |
|---|---|---|---|---|
| **Gate 0 — Protocol and SDK feasibility** | SDK pin, modern/legacy paths, request-scoped SSE cancel, no-fault transparent proxy spike | EPIC-00 (ASL-0001–0005, ASL-0007–0008) | M0 | `_GATE_EVIDENCE/gate0_protocol.md` + raw HTTP/SSE captures |
| **Gate 1 — Independent truth** | Refund sandbox, Payment Simulator, MCP tools, read-only Oracle, 1/2 effects, stale read = UNKNOWN | EPIC-01 (ASL-0101–0107) | M1 | `_GATE_EVIDENCE/gate1_db_oracle.md` + psql/pytest output |
| **Gate 2 — Fault reproducibility** | Proxy Header/Body, disconnect tracking, fault scheduler, four P0 fault families, 10/10 seed | EPIC-02, EPIC-03 | M2–M3 | `_GATE_EVIDENCE/gate2_faults.md` + 10-run comparison |
| **Gate 3 — Contract correctness** | Contract schema, JCS fingerprint, idempotency key behavior, amount/currency | EPIC-04 (ASL-0401–0403, ASL-0406) | M4 | `_GATE_EVIDENCE/gate3_contract.md` + vectors |
| **Gate 4 — Causal evidence** | 6-level IDs, retry grouping, link_method/confidence, SDK retry attribution, append-only events | EPIC-04 (ASL-0404/0405), EPIC-05 (ASL-0501 scripted lane), EPIC-06 (ASL-0601/0605) | M4–M5 | `_GATE_EVIDENCE/gate4_causal.md` + event assertions |
| **Gate 5 — Product end-to-end** | Project/Target/Contract/Scenario/Run CRUD, scripted run, UI, three lanes, report, Replay, JUnit | EPIC-05 (ASL-0501 scripted lane), EPIC-06, EPIC-07 | M5 | `_GATE_EVIDENCE/gate5_e2e.md` + Playwright/report artifacts |
| **Gate 6 — Security and packaging** | Full Compose, allowlist/SSRF, secrets, Oracle isolation, 401/BFF/CSRF, DB negative ACL, no Docker socket | EPIC-08 | M6 | `_GATE_EVIDENCE/gate6_security.md` + compose/curl/psql output |
| **Gate 7 — Competitive differentiation** | Agent Effects Testkit, CATT, MCP Failure Lab, AgentCheck quickstarts + exact workflow 1–6 | EPIC-09 (ASL-0901) | M7 | `_GATE_EVIDENCE/gate7_parity.md` + filled parity CSV |

> **Early parity probe:** Gate 0 closes with a *probe* task (ASL-0007) that runs the three nearest competitors' quickstarts and records exact-workflow coverage. Gate 7 is the formal, release-grade re-run. If the probe shows equal-fidelity coverage, stop and reposition before M1.

## 2. Gate 0 scope (frozen)

Gate 0 contains **protocol facts + a transparent proxy spike**, not full proxy engineering:

- [ ] Exact SDK version pinned (`mcp==2.3.0`, or a newer stable version verified by ADR).
- [ ] Modern `2026-07-28` tool call passes; actual `client.protocol_version` recorded.
- [ ] Legacy `2025-11-25` path passes, or a reproducible SDK limitation is documented.
- [ ] Modern request-scoped SSE: `json_response=False`, `progress_callback` wired, `ctx.report_progress()` observed, response `Content-Type: text/event-stream`, stream close treated as cancel; JSON response is `NOT_APPLICABLE`, never PASS.
- [ ] `json_response=True` negative control recorded (no handler cancellation).
- [ ] Client disconnect, upstream abort attempt, and server cancellation observation are three separate events.
- [ ] No-fault transparent proxy spike: forwards JSON and SSE incrementally, does not rewrite JSON-RPC ID/business params, records first-byte before completion.
- [ ] Header/Body **strict** validation is **not** a Gate 0 requirement; it belongs to Gate 2 (ASL-0202).

**Fail action:** do not build UI; resolve SDK/proxy feasibility or narrow proxy scope. Record the limitation in `IMPLEMENTATION_STATUS.md`.

## 3. Gate 1–7 fail actions

| Gate | Fail action |
|---|---|
| Gate 1 | Stop; no authoritative Oracle means no PASS/FAIL anywhere. Fix the ledger/role/seed before Gate 2. |
| Gate 2 | Stop; do not claim commit-boundary behavior. Record which fault owner is missing and narrow the claim. |
| Gate 3 | Stop; contract/fingerprint errors invalidate every verdict. Fix vectors and schema before UI. |
| Gate 4 | Downgrade unsupported edges to HEURISTIC/UNKNOWN; do not claim causal proof. |
| Gate 5 | Do not call the product end-to-end; fix the missing CRUD/Worker/report/replay slice. |
| Gate 6 | Do not publish or demo; fix security/packaging first. |
| Gate 7 | If no unique workflow, stop standalone-platform claims and reposition as adapter/upstream contribution. |

## 4. START_HERE phase mapping

`START_HERE_FOR_AGENT.md` uses “实施阶段” (implementation phases), not acceptance gates:

| START_HERE phase | Acceptance Gate(s) |
|---|---|
| 阶段 0 — Architecture/Protocol Spike | Gate 0 |
| 阶段 1 — Refund Reference Environment | Gate 1 |
| 阶段 2 — Protocol-aware Proxy | Gate 0 (spike) → Gate 2 (full) |
| 阶段 3 — Controlled Commit Faults | Gate 2 |
| 阶段 4 — Effect Contract + Oracle + Correlation | Gate 3 + Gate 4 |
| 阶段 5 — Deterministic + Real LLM lanes | Gate 4/5 (deterministic); Real LLM is **not** a gate |
| 阶段 6 — Web UI / Reports / CI | Gate 5 + Gate 6 |

## 5. P0/P1 rule (frozen)

- **Gate 0–4:** “Gate hard door”. Any task required by the gate is P0. P1 tasks in an epic may run in parallel but cannot be counted as gate evidence until complete.
- **Gate 5–7:** “P0 hard door + P1 evidence item”. P1 items (e.g. Reliability Matrix, static demo hardening) may slip, but the gate must record them as deferred limitations.
- **Always P0:** Legacy profile spike (documented limitation allowed), Replay (Gate 5), JUnit (Gate 5), before-forward drop (fourth P0 fault family), Worker/Orchestrator, Contract Evaluator, Project/Target CRUD, `GET /runs`.
- **Always not a gate:** Real LLM observation lane (P1, manual/nightly), Locus adapter (P2 research only).

## 6. Task ownership gaps fixed in this freeze

| Component | Task | Why |
|---|---|---|
| Worker/Orchestrator | ASL-0605 | Run lifecycle, state reset, fault scheduling, Oracle checkpoints, finalize, crash recovery |
| Contract Evaluator | ASL-0406 | Apply invariants to Oracle snapshot → PASS/FAIL/UNKNOWN, violations, evidence IDs |
| Project/Target CRUD + `GET /runs` | ASL-0006 | Gate 5 cannot start without create/list APIs; OpenAPI already exposes them |
| Gate 1 duplicate fixture | ASL-0107 | Gate 1 needs 2-effects proof before M3 duplicate scenarios exist |
| Gate 1 credential isolation | ASL-0106 | Gate 1 cannot depend on M6 hardening |
| Early parity probe | ASL-0007 | Product kill gate must run before M1 |

## 7. Verification rule

A gate is **VERIFIED** only when:

1. The checkbox evidence exists at the named path;
2. The supervisor re-ran the read-only command(s) and got the same result;
3. `git ls-remote` / `gh pr view` / test output confirm the claimed commit;
4. `docs/IMPLEMENTATION_STATUS.md` links the evidence.

“Code generated”, “tests written”, or “executor says done” is **NOT VERIFIED**.

`_GATE_EVIDENCE/GATE_EVIDENCE.json` is the machine-checked provenance layer:
each gate records its commit, commands, exit codes, artifact paths and SHA-256,
and `scripts/validate_specs.py` rejects a `PASS` without `supervisor_verified`
and clean commands. The manifest proves current artifact bytes and recorded
commands; it does **not** replace the independent supervisor re-run above.

## 8. Seven runtime verification items (from the handoff brief)

These are mandatory runtime gates, not documentation claims:

| # | Item | Gate | Minimum evidence |
|---|---|---|---|
| 1 | PostgreSQL DDL, roles, privilege negative tests | Gate 1 + Gate 6 | `alembic upgrade head`, `roles.sql`, psql negative matrix at `_GATE_EVIDENCE/gate1_db_oracle.md` |
| 2 | Docker Compose full startup | Gate 6 (postgres-only smoke at Gate 1) | clean checkout `compose up`, all healthy, e2e smoke at `_GATE_EVIDENCE/gate6_security.md` |
| 3 | Python MCP SDK v2 actual protocol interaction | Gate 0 | pinned install, modern/legacy calls, raw HTTP captures at `_GATE_EVIDENCE/gate0_protocol.md` |
| 4 | SSE disconnect/cancel and Late Commit | Gate 0 (SSE/cancel) + Gate 2 (late commit) | `Content-Type`/progress/close assertions + 10-run seed comparison |
| 5 | Next.js BFF authentication and CSRF | Gate 6 | 401/403, Origin/Fetch/CSRF, cookie, token-leak scan, Playwright at `_GATE_EVIDENCE/gate6_security.md` |
| 6 | Real model behavior experiment | not a gate | P1 observation lane, model/version/budget/prompt/tool-schema recorded, manual/nightly |
| 7 | Competitor parity | early probe after Gate 0 + Gate 7 | three quickstarts + exact workflow 1–6 + filled parity CSV |

A gate can pass only when the corresponding evidence file exists and the supervisor re-ran the command. Static validator success does not substitute for any of these.
