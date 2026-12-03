# Contract Freeze — 2026-12-03

**Version:** development pack 1.0.8-contract-freeze
**Scope:** docs/schemas/SQL reference only. No product source code was added.
**Trigger:** 10-agent reading found blocking contradictions; owner approved the recommended freeze (`01_问题清单与GPT提问包.md` §6).

This record is the decision log for the freeze. If a later document appears to contradict it, this file and `GATE_MAP.md` / `state_model.md` win until a newer ADR supersedes them.

---

## 1. Decisions

| # | Decision | Final choice |
|---|---|---|
| Q1 | Gate authority | `acceptance_gates.md` Gate 0–7 is the only acceptance language; `GATE_MAP.md` maps Gate ↔ Epic ↔ Milestone; START_HERE phases are implementation order only |
| Q2 | Gate 0 scope | SDK/protocol/SSE/cancel + no-fault transparent proxy spike (ASL-0008); strict Header/Body validation moves to Gate 2 |
| Q3 | Missing P0 owners | Add ASL-0006 (Project/Target CRUD + `GET /runs`), ASL-0406 (Contract Evaluator), ASL-0605 (Worker/Orchestrator); MVP may run Worker in-process with API |
| Q4 | P0/P1 | Gate 0–4 = Gate hard door; Gate 5–7 = P0 hard door + P1 evidence item. Replay/JUnit/Legacy promoted to P0; Real LLM not a gate; Locus P2 research-only; Before Dispatch is the fourth P0 fault family |
| Q5 | ID model | Row UUID is API resource ID; business `contract_id`/`scenario_id` inside JSON are human-stable keys; create responses return row ID + Location |
| Q6 | State model | Internal action states + external 7-value Oracle outcome; `PENDING_VISIBILITY` is the only visibility term; report result gains `CANCELLED` |
| Q7 | Effect Contract | Remove duplicate top-level `unknown_outcome_policy`; `key_field` required only when `idempotency.required=true`; add `idempotency_key`/`span_id` to ignored fields; make V-003 a real ignored-field vector |
| Q8 | Event/Fault | `event_type` enum + `custom.` pattern; `attempt_origin` no null; add `parent_attempt_id`; add `payment_simulator` layer; namespace fault IDs (PM-F / SC-F / FC); trigger pattern + `max_fires`; link_method aggregation = weakest edge |
| Q9 | OpenAPI | Create responses return IDs; add Run/Timeline/Error schemas, 401 responses, `GET /runs`; list/dry-run/SSE deferred to later gates |
| Q10 | Security | Oracle explicit column queries; 401 (not 403); protect `/docs`/`/redoc`/`/openapi.json`; Host allowlist; HMAC key version columns; per-service `.env` guidance; Payment Simulator removed from target allowlist; RLS/evidence-forgery recorded as local single-user limitations |
| Q11 | PoC vs roadmap | 7-day PoC is a pre-Gate compression track (Gate 0–2); Real LLM/UI/full report are not PoC exit criteria |
| Q12 | Competitor parity | Early probe after Gate 0 (ASL-0007); formal Gate 7 re-run; equal-fidelity coverage triggers reposition |
| Q13 | Git/CI | Git Flow practical variant; one issue → one PR; required checks: lint, typecheck, unit, integration, protocol, fault, e2e smoke, security, contract, CodeQL, dependency review, secret scan, AI review |
| Q14 | Environment | Host-run services + Postgres container during dev; full stack/CI on GitHub Actions; resource cleanup requires owner approval |
| Q15 | License | Private development now; Apache-2.0 is the target license at publication; add LICENSE/NOTICE/SBOM before release |
| Q16 | Real LLM | Not a gate; P1 observation lane after deterministic chain; budget cap, model/version recording, manual/nightly only |

---

## 2. Files changed

### New authoritative documents
- `docs/05_plan/GATE_MAP.md`
- `docs/03_architecture/state_model.md`
- `docs/05_plan/contract_freeze_2026-12-03.md` (this file)

### Gate / workflow documents
- `docs/05_plan/acceptance_gates.md`
- `START_HERE_FOR_AGENT.md`
- `docs/00_READ_FIRST.md`
- `prompts/initial_coding_agent_prompt.md`
- `prompts/milestone_execution_prompt.md`
- `prompts/full_project_execution_prompt.md`
- `docs/05_plan/engineering_workflow.md`
- `docs/05_plan/task_backlog.yaml`

### API / schemas / examples
- `docs/04_api/openapi.yaml`
- `docs/04_api/api_contract_notes.md`
- `docs/04_api/effect-contract.schema.json`
- `docs/04_api/event.schema.json`
- `docs/04_api/fault-plan.schema.json`
- `docs/04_api/report.schema.json`
- `docs/04_api/scenario.schema.json`
- `docs/04_api/scenario-catalog.schema.json`
- `docs/04_api/examples/late-commit.scenario.yaml`
- `docs/04_api/examples/refund.contract.yaml`
- `docs/04_api/examples/fingerprint-test-vectors.json`
- `docs/04_api/examples/run-report.json`
- `docs/04_api/examples/run-events.jsonl`
- `docs/06_testing/scenario_catalog.yaml`
- `docs/06_testing/test_strategy.md`

### Database / auth / ops
- `database/schema.sql`
- `database/roles.sql`
- `database/migrations/README.md`
- `docs/08_operations/local_authentication.md`
- `docs/08_operations/development_setup.md`
- `.env.example`

### Architecture / plans / hygiene
- `docs/03_architecture/data_model.md`
- `docs/03_architecture/event_and_id_model.md`
- `docs/03_architecture/event_catalog.md`
- `docs/03_architecture/security_threat_model.md`
- `docs/05_plan/7_day_poc.md`
- `docs/05_plan/benchmark_plan.md`
- `docs/IMPLEMENTATION_STATUS.md`
- `diagrams/README.md`
- `README.md`
- `GEMINI.md`
- `LICENSE_DECISION.md`
- `scripts/validate_specs.py`
- `MANIFEST.sha256` (regenerated)

---

## 3. Deferred items (explicitly not in this freeze)

| Item | Why deferred | Where tracked |
|---|---|---|
| Full OpenAPI response schemas for every endpoint | Core set only; list/dry-run/SSE need product decisions | Gate 5/7 implementation issues |
| Mermaid/DOT/SVG full re-render | No Graphviz/Mermaid CLI in packaging environment | Gate 5 docs task; Mermaid declared normative |
| RLS / multi-tenant isolation | Product is single-user local; adding RLS now would be dead complexity | Recorded limitation in `security_threat_model.md` |
| Evidence tamper-proofing (hash chain / scorer role) | Single-user local trust boundary accepted for MVP; must be recorded | `security_threat_model.md` known limitation |
| Full JCS implementation | Runtime must use a maintained RFC 8785 library; static vectors are fixtures only | Gate 3 implementation |
| Real LLM adapter | P1 observation lane, not a gate | ASL-0502 |
| Locus adapter | P2 research-only | ASL-0503 |
| Static demo hardening | Gate 6 checks design/config only; implementation at M7 | ASL-0902 |

---

## 4. Verification of the freeze

1. `python scripts/validate_specs.py` must pass.
2. `python scripts/validate_specs.py --check-manifest` must pass on Windows and Linux.
3. `GATE_MAP.md` must contain every Gate 0–7 and every Epic 00–09.
4. `task_backlog.yaml` must contain `acceptance_gates` for every Epic.
5. `event.schema.json` must reject an unknown event type (negative test).
6. `report.schema.json` must accept `CANCELLED` and reject an unknown result.
7. `effect-contract.schema.json` must accept `idempotency.required=false` without `key_field`, and reject `required=true` without `key_field`.
8. `fault-plan.schema.json` must accept `layer: payment_simulator` and reject an unknown trigger pattern.
9. `openapi.yaml` must parse and contain `GET /runs`, create-response IDs, and 401 responses.
10. The freeze must be committed as a docs-only PR before any product code branch.

> Verification evidence is recorded in `_orchestrate/_CHAIN_STATE.md` and `_orchestrate/_GATE_EVIDENCE/freeze_2026-12-03.md` (created when the freeze PR runs).
