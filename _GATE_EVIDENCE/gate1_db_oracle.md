# Gate 1 — Independent truth evidence

**Commit:** `59cdb2666b7da967218e5dbe071e7a80b51fc95c` (`feat(g1): implement refund sandbox, payment simulator and independent oracle`)
**Date:** 2026-12-03
**Environment:** PostgreSQL 17.6 (`postgres:17.6` container), Python 3.12.8, psycopg 3.3.9, Alembic 1.20.1, Windows 11 / Docker Desktop.

---

## 1. Reproduce

```bash
docker compose -f infra/compose.dev.yml up -d postgres
export MIGRATION_DATABASE_URL='postgresql+psycopg://asl_bootstrap:local-only-change-me@127.0.0.1:55432/actionsemantics'
uv run alembic upgrade head
# roles.sql and seed_gate1.sql are applied by the integration fixture; to do it manually:
#   psql "$MIGRATION_DATABASE_URL" -f database/roles.sql
#   psql "$MIGRATION_DATABASE_URL" -f database/seed/seed_gate1.sql
uv run pytest -m integration -v
```

Raw output:

- `_GATE_EVIDENCE/raw/gate1_pytest.txt`
- `_GATE_EVIDENCE/raw/gate1_db_checks.txt`

Result: **7 integration tests passed**, and the full suite (protocol + integration) is **19 passed**.

---

## 2. Schema and migration

- `alembic upgrade head` created `alembic_version = 0001_initial_schema`.
- Tables: **control 13, business 3, provider 4 = 20**, matching `database/schema.sql`.
- Deterministic seed: 3 orders, 3 refund cases, 3 payment authorizations, 3 NOT_VISIBLE read-model rows.

Raw output:

```text
alembic: 0001_initial_schema
tables: [('business', 3), ('control', 13), ('provider', 4)]
authorizations: 3
refund_cases: 3
```

---

## 3. Acceptance checklist

| Gate 1 item | Result | Evidence |
|---|---|---|
| Reference refund service writes to the business ledger | PASS | `test_normal_refund_idempotency_and_mismatch`; MCP `issue_refund` → Payment Simulator → `provider.refund_effects` |
| Oracle reads ledger through a read-only role | PASS | `services/oracle/reader.py` uses `ORACLE_DATABASE_URL` / `asl_oracle_login`; explicit column lists; `test_oracle_authorized_columns_are_readable` |
| Agent/Proxy cannot access Oracle credentials | PASS (MCP + Payment scope) | `test_services_do_not_reference_oracle_credentials`; `test_mcp_and_payment_import_without_oracle_environment` |
| Oracle sees 1 effect after a normal refund | PASS | normal test asserts `outcome=COMMITTED`, `effect_count=1`, `total_amount_minor=5000` |
| Oracle identifies 2 effects after deterministic duplicate fixture | PASS | duplicate test issues two independent attempts for `CASE-G1-002`; Oracle `effect_count=2`, `total_amount_minor=10000`; status API returns 2 operations |
| Oracle returns UNKNOWN when read model is stale and no authoritative state exists | PASS | stale test: `CASE-G1-003`, `read_model=NOT_VISIBLE`, no jobs/effects → `outcome=UNKNOWN`, `confidence=UNKNOWN` |
| Runtime LOGIN-role negative tests | PASS | role matrix below; actual LOGIN roles, SQLSTATE 42501 |

Same-key behavior covered in the normal test:

- same key + same payload returns the original committed effect (no second effect);
- same key + changed amount returns `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH` and does not commit a second effect.

---

## 4. Runtime role matrix (actual LOGIN roles)

```text
asl_control_login DENIED 42501 UPDATE control.run_events SET event_type='x'
asl_control_login DENIED 42501 DELETE FROM control.run_events
asl_payment_login DENIED 42501 UPDATE provider.refund_effects SET amount_minor=1
asl_oracle_login  DENIED 42501 SELECT provider_idempotency_key_digest FROM provider.refund_effects
asl_oracle_login  DENIED 42501 SELECT * FROM provider.refund_effects LIMIT 1
asl_control_login DENIED 42501 SELECT * FROM business.orders LIMIT 1
```

Positive checks: Oracle can read the authorized `refund_effects` columns; Payment Simulator can read `payment_authorizations` and write jobs/idempotency/effects; Control role cannot cross schemas.

**Important:** Oracle column grants make `SELECT *` fail by design; the Oracle reader uses explicit column lists only.

---

## 5. What was implemented

- `alembic.ini`, `database/migrations/env.py`, `database/migrations/versions/0001_initial_schema.py` — Alembic owns schema creation; revision 0001 reconciles `database/schema.sql` into the executable migration.
- `database/seed/seed_gate1.sql` — deterministic synthetic refund fixtures.
- `services/payment_simulator/app.py` — FastAPI provider boundary:
  - HMAC-SHA256 idempotency-key digest (raw key never persisted);
  - payload hash + same-key/same-payload replay and same-key/different-payload rejection;
  - durable `provider.refund_jobs`, append-only `provider.refund_effects`;
  - `provider.idempotency_records` state transitions;
  - read-model update for the reference fixture;
  - internal status endpoint returning operation states and aggregate.
- `services/mcp_refund_server/app.py` — MCP tools:
  - `issue_refund` validates the business case/order mapping via the business role, then calls the private Payment Simulator;
  - `get_refund_status` returns the authoritative durable-job aggregate;
  - `get_refund_summary` returns the eventual read-model projection and never claims authority.
- `services/oracle/reader.py` — read-only Oracle with explicit columns, snapshot hash, evidence source/timestamp/confidence, and UNKNOWN when no authority exists.
- `tests/integration/test_gate1.py` — 7 acceptance tests.

---

## 6. Limitations / deferred

- The MVP uses one local PostgreSQL instance; `business`/`provider` are different schemas/roles/transactions, not physical failure domains. Do not claim cross-database failure isolation.
- The reference read model is updated inline for Gate 1. Detached late commit and read-lag hooks belong to Gate 2.
- No Proxy exists yet; the credential-isolation test covers MCP Server and Payment Simulator. Proxy isolation must be re-checked when the Proxy is built (Gate 2).
- Credential isolation is proven by source scan + subprocess import without `ORACLE_DATABASE_URL`; container/network-level isolation is Gate 6 hardening.
- MCP Server business validation checks case/order/amount/currency/state; provider authorization validation stays in Payment Simulator by design.
- `provider.refund_jobs` accepts `ACCEPTED`/`IN_PROGRESS`; Gate 2 will add detached commits and read-lag.
