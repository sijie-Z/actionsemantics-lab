# Gate 4 — Causal evidence / ID lineage evidence

**Commit:** `44edc8066239a2ebc834a598c0c87ac530f7d058` (`feat(g4): add causal evidence store, worker and lineage tests`)
**Date:** 2026-12-03
**Environment:** PostgreSQL 17.6, Python 3.12.8, control role `asl_control_login`.

---

## 1. Reproduce

```bash
docker compose -f infra/compose.dev.yml up -d postgres
export MIGRATION_DATABASE_URL='postgresql+psycopg://asl_bootstrap:local-only-change-me@127.0.0.1:55432/actionsemantics'
export DATABASE_URL='postgresql+psycopg://asl_control_login:local-control-only-change-me@127.0.0.1:55432/actionsemantics'
uv run pytest tests/integration/test_gate4.py -v
```

Raw output: `_GATE_EVIDENCE/raw/gate4_pytest.txt`. Full suite: **39 passed** (12 protocol + 20 integration + 7 unit) — 3 Gate 4 tests added.

---

## 2. Acceptance checklist

| Gate 4 item | Result | Evidence |
|---|---|---|
| Run / LogicalAction / Attempt / Request / Execution / Effect IDs persisted | PASS | `test_id_lineage_request_id_change_and_append_only`: 6 IDs written to control schema; effect ID from real Oracle effect |
| JSON-RPC request ID changes across retries without losing logical-action grouping | PASS | attempt 1 `req-001`, attempt 2 `req-002`; both under the same `logical_action_id` |
| Each causal edge carries `link_method` + `confidence` | PASS | events: `server.downstream.accepted` EXPLICIT/HIGH; `client_sdk.header_mismatch` EXPLICIT/HIGH; `provider.effect.committed` CONTRACT/HIGH |
| SDK retry attribution (`CLIENT_SDK` + parent attempt) | PARTIAL | store test records `attempt_origin=CLIENT_SDK`, `parent_attempt_id=first_attempt`, event `client_sdk.header_mismatch`; this is **simulated** attribution, not a real SDK v2.3.0 HeaderMismatch round trip (see open question Q2) |
| `trace_id` optional observation only, not identity | PARTIAL | schema/store support `trace_id`/`span_id`; no dedicated test that trace equality cannot group actions |
| Oracle baseline/final snapshots separate from Agent response | PASS | `test_oracle_snapshots_and_delta`: baseline + final rows; delta computed only for authoritative snapshots |
| Worker executes a scripted run and finalizes | PASS | `test_worker_scripted_refund`: run COMPLETED/PASS; 4 append-only events; real effect ID |

---

## 3. What was implemented

- `services/worker/store.py` (`RunStore`):
  - creates fixture project/target/contract/scenario/run rows;
  - `logical_actions`, `attempts` (including `parent_attempt_id`), `mcp_requests`, `server_executions`;
  - append-only `run_events` with atomic per-run `sequence_no` via `runs.last_sequence`;
  - `oracle_snapshots` baseline/final;
  - `delta_effect_count` returns `None` for UNKNOWN snapshots (never upgrades to a delta).
- `services/worker/runner.py`:
  - one scripted refund run: creates run/action/attempt/request, records `agent.action.created`, baseline snapshot, MCP call, `server.downstream.accepted`, final snapshot, `provider.effect.committed`, `run.finalized`, finalizes run.
- `tests/integration/test_gate4.py`: 3 tests.
- conftest now sets `DATABASE_URL` control role for integration tests.

---

## 4. Limitations / deferred

- **Real SDK `HeaderMismatch` retry attribution is not yet tested.** The Gate 4 store test simulates `attempt_origin=CLIENT_SDK` and `parent_attempt_id`. A real test needs a fixture tool with an `x-mcp-header` annotation, raw header/body mismatch, automatic re-list + one retry, and proof that the first rejected request produced zero effects. Tracked in Q2.
- No append-only event **API** yet; `RunStore` is an internal Python API. FastAPI `/runs/{id}/events` streaming is Gate 5.
- The Oracle delta test uses a synthetic authoritative baseline plus a real Oracle final snapshot; a real pre-dispatch baseline with an authoritative dispatch fence remains future work.
- Worker is single-run, scripted only; concurrency, lease/claim, crash recovery and LLM lane are Gate 5/6.
- No UI/Report/Replay consumption of these IDs yet.
- `trace_id` is not explicitly tested as non-identity; add a dedicated test when trace propagation lands.
