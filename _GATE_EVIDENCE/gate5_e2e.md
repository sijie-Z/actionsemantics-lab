# Gate 5 — Product end-to-end evidence

**Gate 5 closure commit:** `aa6dc6e130a29ab3de58884c647e96fdbe165574` (merged `ae0200d`)
**Date:** 2026-12-03
**Environment:** PostgreSQL 17.6, Python 3.12.8, FastAPI, Next.js 16.5.0, Windows 11.

---

## 1. Reproduce

```bash
docker compose -f infra/compose.dev.yml up -d postgres
export MIGRATION_DATABASE_URL='postgresql+psycopg://asl_bootstrap:local-only-change-me@127.0.0.1:55432/actionsemantics'
export DATABASE_URL='postgresql+psycopg://asl_control_login:local-control-only-change-me@127.0.0.1:55432/actionsemantics'
export SANDBOX_DATABASE_URL='postgresql+psycopg://asl_sandbox_login:local-sandbox-only-change-me@127.0.0.1:55432/actionsemantics'
uv run pytest tests/integration/test_gate5.py -q
```

Raw output: `_GATE_EVIDENCE/raw/gate5_pytest.txt`. Full suite: **44 passed**.

---

## 2. Acceptance checklist

| Gate 5 item | Result | Evidence |
|---|---|---|
| User can create project/target/contract/scenario | PASS | `test_auth_health_docs_and_crud`; UI workspace screenshots |
| User can start a scripted run through Worker | PASS | `POST /runs` → 202; Worker COMPLETED/PASS |
| UI shows run lifecycle and events | PASS | Next.js run list/detail; polling while running; `gate5_ui.md` |
| Three-lane Agent/MCP/Backend timeline | PASS | API `/timeline` + UI `ui-run.png` |
| Reliability report shows contract verdict and effect count | PASS | report JSON schema-validated; `metrics.contract_result == "PASS"`; evaluator violations included |
| Replay runs only in a fresh registered sandbox | PASS | Replay provisions `CASE-REPLAY-*` / `ORDER-REPLAY-*` / `PAY-REPLAY-*`; replay PASS; original case still has 1 effect |
| HTML/JSON/JUnit export | PASS | `/report?format=json|html|junit` tests |
| Executable Pytest regression export | PASS | `/report?format=pytest`; generated file executed in subprocess and passed |
| `GET /runs` list used by run list | PASS | API test + UI runs page |
| `UNKNOWN` never rendered as PASS | PASS | evaluator; HTML/JUnit unit tests; UI warning badge |

Additional assertions:

- Contract Evaluator is wired into `build_report`; it can downgrade a run result, never upgrade UNKNOWN.
- Replay uses an INSERT-only sandbox role; it does not delete append-only effects (runtime negative test + validator append-only check).
- `provider.idempotency_records.refund_case_id` added via Alembic 0002 for scoped replay history.

---

## 3. What was implemented in this closure

- `database/migrations/versions/0002_idempotency_case_scope.py`: idempotency records carry `refund_case_id`.
- `database/roles.sql`: `asl_sandbox_writer`/`asl_sandbox_login` INSERT-only role for orders/refund cases/payment authorizations; no DELETE/UPDATE on the effect ledger.
- `services/sandbox/reset.py`: `provision_sandbox()` creates a fresh synthetic scope per replay.
- `services/api/app.py`: replay validates local registered target, terminal run, provisions fresh state, records `config_snapshot.sandbox`.
- `services/api/reporting.py`: builds result and violations from the Contract Evaluator.
- `services/api/export.py`: generates a standalone Pytest regression test (MCP call + Oracle effect delta; optional fresh sandbox provisioning).
- UI: Pytest download link.
- `tests/integration/test_gate5.py`: replay provisioning + original-effect preservation + executable export.

---

## 4. Limitations / deferred

- Browser evidence uses a mock control API for the screenshot check; the real API is covered by Python integration tests. A full real-stack Playwright suite remains a Gate 6/hardening item.
- Worker is in-process; crash/restart recovery is not exercised (Gate 6).
- Fresh sandbox provisioning uses the local synthetic business/provider schema; it is not a general multi-tenant sandbox service.
- No SSE event push; UI polls.
- Session revocation, CSP for UI pages, SSRF/DNS recheck and secret scanning remain Gate 6.
