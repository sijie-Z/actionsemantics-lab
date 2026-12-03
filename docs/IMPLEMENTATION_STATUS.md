# Implementation Status

Initial status at pack creation (2026-12-03): documentation and design baseline only; no product source implementation is included in this pack.

Contract freeze (2026-12-03): docs/schemas/SQL-reference contradictions resolved; see `docs/05_plan/contract_freeze_2026-12-03.md`. No product source code was added.

| Gate / Epic | Status | Evidence | Owner | Notes |
|---|---|---|---|---|
| Contract freeze (docs-only) | DONE (docs) | `docs/05_plan/contract_freeze_2026-12-03.md`; `GATE_MAP.md`; `state_model.md` | Coding Agent + Supervisor | No runtime verification; validator must pass |
| Gate 0 / EPIC-00 | PARTIAL (Gate 0 protocol/SDK/proxy + early parity probe DONE; ASL-0005 BFF open) | `_GATE_EVIDENCE/gate0_protocol.md`; `_GATE_EVIDENCE/raw/`; `_GATE_EVIDENCE/parity_probe_2026-12-03.md` | Coding Agent | Gate 0 protocol/SDK checklist evidenced: `mcp==2.3.0` pinned; modern `2026-07-28` + legacy `2025-11-25` observed; `json_response=True` and `stateless_http=True` negative controls; transparent proxy spike. Supervisor independent re-run passed at `e5f68fd`. ASL-0007 early parity probe completed 2026-12-03: GO (conditional); CATT nearest (e covered, b/c/f partial, d absent); no competitor covers all six. ASL-0005 (Control API/BFF auth) remains open. |
| Gate 1 / EPIC-01 Refund Sandbox | DONE (Gate 1 core) | `_GATE_EVIDENCE/gate1_db_oracle.md`; `_GATE_EVIDENCE/raw/gate1_pytest.txt`; `_GATE_EVIDENCE/raw/gate1_db_checks.txt`; commit `59cdb26` | Coding Agent | Alembic 0001 applied to PG17.6 (20 tables); 7 integration tests + 19 total passed. 1 effect / same-key replay / mismatch rejection / duplicate 2 effects / stale-read UNKNOWN / LOGIN-role negative matrix / Oracle column grants / credential-isolated imports. Limitations: single PostgreSQL instance, inline read-model update (late commit is Gate 2), Proxy isolation re-check at Gate 2. |
| Gate 2 / EPIC-02 Protocol Proxy | DONE (Gate 2 core) | `_GATE_EVIDENCE/gate2_faults.md`; `_GATE_EVIDENCE/raw/gate2_pytest.txt`; commit `d56d665` | Coding Agent | Modern Header/Body validation (400/-32020), SSE streaming, method-scoped proxy faults, disconnect events, legacy client through proxy. POST /mcp only; GET back-channel later. |
| Gate 2 / EPIC-03 Fault Scheduler | DONE (Gate 2 core) | `_GATE_EVIDENCE/gate2_faults.md`; commit `d56d665` | Coding Agent | before-forward drop 0 effects; post-commit response loss 1 effect; detached late commit + read lag; cancel-before-commit 0 effects; deterministic scheduler 10/10 fingerprint. ASL-0306 duplicate/concurrency P1 remains open; 10/10 is scheduler-level, full network replay is Gate 5. |
| Gate 3/4 / EPIC-04 Contract / Oracle / IDs | PARTIAL (Gate 3 + Gate 4 core DONE; real SDK retry attribution + event API open) | `_GATE_EVIDENCE/gate3_contract.md`; `_GATE_EVIDENCE/gate4_causal.md`; commits `a02b39b`, `44edc80` | Coding Agent | Contract models/JSON Schema/Pydantic, immutable registry, RFC 8785 fingerprint, evaluator PASS/FAIL/UNKNOWN; RunStore persists run/action/attempt/request/execution/effect IDs + append-only events + baseline/final Oracle snapshots; scripted worker completes run. 39 tests passed. Open: real SDK HeaderMismatch retry, event API, trace non-identity test, persistence of contract registry. |
| Gate 4/5 / EPIC-05 Agent Lanes | NOT STARTED | — | Coding Agent | Deterministic first; LLM optional and not a gate |
| Gate 4/5 / EPIC-06 Timeline / Evidence | NOT STARTED | — | Coding Agent | Three-lane visualization; add Worker/Orchestrator |
| Gate 5 / EPIC-07 Scenario / Benchmark UI | NOT STARTED | — | Coding Agent | No generic agent studio; add Project/Target CRUD |
| Gate 6 / EPIC-08 Security / CI / Packaging | NOT STARTED | — | Coding Agent | No production target; full Compose + BFF |
| Gate 7 / EPIC-09 Competitor / Release | NOT STARTED | — | Coding Agent | Early probe after Gate 0; formal re-run here |

Every implementation change must update this table and link to test output or commit hash. Do not mark a gate complete based only on generated code.
