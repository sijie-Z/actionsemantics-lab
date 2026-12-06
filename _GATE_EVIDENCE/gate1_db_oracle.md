# Gate 1 — Independent truth evidence

**Supervisor-reviewed commit:** `71bc714676a5bbf39ec621e0df38b1d0a0d83e4c` (`test: harden Gate 1 independent-truth coverage`)
**Historical executor commit:** `59cdb2666b7da967218e5dbe071e7a80b51fc95c` (`feat(g1): implement refund sandbox, payment simulator and independent oracle`)
**Review date:** 2026-12-06
**Environment:** PostgreSQL 17.6 (portable Windows binaries, disposable cluster at `127.0.0.1:55432`, database `actionsemantics`, bootstrap user `asl_bootstrap`), Python 3.12.8, psycopg 3.3.9, Alembic 1.20.1, uv 0.12.13, Windows 11.

The Gate 1 PASS rests on the independent reviewer's re-run at `71bc714676a5bbf39ec621e0df38b1d0a0d83e4c`. The earlier executor evidence at `59cdb2666b7da967218e5dbe071e7a80b51fc95c` is kept as history; it covered 7 tests and is superseded by the 12-test coverage-hardened suite.

---

## 1. Reproduce

The reviewer uses a clean clone and its own virtual environment; the disposable database is provisioned by the executor and must never point at a real or production database.

```bash
git clone --no-hardlinks <pack-root> <scratch>/repo
cd <scratch>/repo
git checkout 71bc714676a5bbf39ec621e0df38b1d0a0d83e4c
git rev-parse HEAD          # must equal the 40-character SHA above
git status --porcelain      # must be empty
uv sync --frozen

uv run pytest tests/integration/test_gate1.py -v
uv run pytest tests/integration/test_gate6_security.py -v
uv run pytest tests/integration/test_compose_isolation.py -v
uv run pytest tests/integration/test_oracle_coverage.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy services tests
python -I scripts/validate_specs.py
python -I scripts/validate_specs.py --check-manifest
```

The integration fixture drops the `control`/`business`/`provider` schemas, runs Alembic to head, applies `database/roles.sql` and `database/seed/seed_gate1.sql`, and starts the MCP server and Payment Simulator in-process. It is a real PostgreSQL run, not a mocked database.

Raw outputs are the `_GATE_EVIDENCE/raw/gate1_supervisor_*.txt` artifacts listed in section 2. Historical executor output remains at `_GATE_EVIDENCE/raw/gate1_pytest.txt` and `_GATE_EVIDENCE/raw/gate1_db_checks.txt`.

---

## 2. Independent supervisor re-run

- **Reviewer:** Independent reviewer: fresh-context subagent; read-only verification, no edits to tracked files, no commits, no pushes.
- **Window (UTC):** 2026-12-06T16:43:19Z → 2026-12-06T16:51:53Z.
- **Clone:** isolated `--no-hardlinks` clone of the pack at the reviewed commit.
- **Commit:** `71bc714676a5bbf39ec621e0df38b1d0a0d83e4c`; `git rev-parse HEAD` matched exactly; `git status --porcelain` was empty before and after the gate commands.
- **Environmental prep:** `uv 0.12.13`; `uv sync --frozen` exit 0 (53 packages into the clone-local `.venv`). The clone's environment was used; the main checkout's `.venv` was not.
- **Database:** PostgreSQL 17.6 (x86_64-windows, msvc-19.44.35213, 64-bit) at `127.0.0.1:55432`, database `actionsemantics`, bootstrap user `asl_bootstrap`. The disposable cluster was pre-provisioned and was not started or stopped by the reviewer. `ASL_RUN_DB_PROFILE` was unset.

### Gate commands and results

| # | Command | Exit | Key result | Artifact |
|---|---|---|---|---|
| 1 | `uv run pytest tests/integration/test_gate1.py -v` | 0 | 12 passed | `raw/gate1_supervisor_test_gate1.txt` |
| 2 | `uv run pytest tests/integration/test_gate6_security.py -v` | 0 | 9 passed | `raw/gate1_supervisor_test_gate6_security.txt` |
| 3 | `uv run pytest tests/integration/test_compose_isolation.py -v` | 0 | 3 passed | `raw/gate1_supervisor_test_compose_isolation.txt` |
| 4 | `uv run pytest tests/integration/test_oracle_coverage.py -v` | 0 | 5 passed | `raw/gate1_supervisor_test_oracle_coverage.txt` |
| 5 | `uv run ruff check .` | 0 | All checks passed | `raw/gate1_supervisor_ruff_check.txt` |
| 6 | `uv run ruff format --check .` | 0 | 190 files already formatted | `raw/gate1_supervisor_ruff_format.txt` |
| 7 | `uv run mypy services tests` | 0 | no issues in 98 source files | `raw/gate1_supervisor_mypy.txt` |
| 8 | `python -I scripts/validate_specs.py` | 0 | all static specification checks passed | `raw/gate1_supervisor_validate_specs.txt` |
| 9 | `python -I scripts/validate_specs.py --check-manifest` | 0 | PASS manifest: 480 files | `raw/gate1_supervisor_manifest.txt` |

No gate command was rerun; no test was skipped; warnings were the expected FastAPI `on_event` deprecations. There was no flake.

### Provenance artifacts and SHA-256 (committed bytes)

| Artifact | SHA-256 |
|---|---|
| `raw/gate1_supervisor_report.txt` | `eb2bf309898a6b9a54cbe796449df4661ea544b3c4d792ce24d32c9dc012f33c` |
| `raw/gate1_supervisor_exit_codes.txt` | `78ea2f62532e169531b8124c7c3ed60b4b42da20dde35e718394e2e51234aa37` |
| `raw/gate1_supervisor_db_version.txt` | `da5b55d281f00a64a270ba8d157e7f6ee2d26fcfbe94fb8eee9a2b0eafcda1e5` |
| `raw/gate1_supervisor_git_status_before.txt` | `d2b0c224ccc1dbc1edcd3c795344c400fe4b69ee161bf169e1be539d90380c30` |
| `raw/gate1_supervisor_git_status_after.txt` | `7f3bdc447263e5f6647a35c66139c70a8416a5189ec80dc3d369bdd5b46fb3aa` |
| `raw/gate1_supervisor_original_sha256sums.txt` | `09ef257aba8128163d4f5a714b832ed6bd953c6b466b3aefe34119b085ca72bd` |
| `raw/gate1_supervisor_uv_sync.txt` | `c699b5e371c3cd42a4b900cde698bd555f079ba981bcb031f0864ff0c4d2ed85` |
| `raw/gate1_supervisor_uv_version.txt` | `6212f188fd682f342d2a8b8ebfec807741678f0ac4f00875318e3666c64cd7d3` |
| `raw/gate1_supervisor_supplementary_integration.txt` | `184bf9ec328706df3e406dff2902f9231525c270e9671228b64e78248e59f982` |

The reviewer's original Windows logs contained CRLF; the committed copies are normalized to LF and the hashes above are of the committed bytes. `gate1_supervisor_original_sha256sums.txt` records the reviewer's hashes of the original bytes for cross-checking. The per-command artifacts have the same treatment and their hashes are recorded in `_GATE_EVIDENCE/GATE_EVIDENCE.json`.

### Semantic verification performed by the reviewer

The reviewer did not rely on exit codes alone: it read the committed test source at the reviewed SHA and confirmed each required assertion is encoded, then observed those tests pass against the real PostgreSQL fixture.

- `test_normal_refund_idempotency_and_mismatch`: one `COMMITTED` effect; same-key replay returns the same `effect_id`; changed amount returns `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH`; `get_refund_status` is authoritative for accepted jobs while `get_refund_summary` is not; a direct `provider.refund_effects` row (via `asl_payment_login`) matches the returned effect ID, amount 5000, USD and `provider_operation_id`; the Oracle snapshot reports `COMMITTED`, 1 effect, total 5000, `evidence_source=provider.refund_effects`.
- `test_duplicate_attempts_produce_two_authoritative_effects`: two distinct `effect_id` and `provider_operation_id` values, both jobs `COMMITTED`, Oracle 2 effects / total 10000, and the direct ledger rows match the same operation IDs.
- `test_oracle_reads_authoritative_ledger_not_stale_read_model`: with the read model forced to `STALE` / 0 effects / 0 amount, the Oracle still returns `COMMITTED`, 1 effect, total 5000, `evidence_source=provider.refund_effects`, with `visibility.status=PENDING_VISIBILITY`. This is the key anti-false-positive test.
- `test_stale_read_model_without_authoritative_state_is_unknown`: a real `STALE` read model with no jobs/effects yields Oracle `UNKNOWN` (never `FAILED`), confidence `UNKNOWN`, `evidence_source=provider.refund_jobs`, complete coverage; the contract evaluator also returns `UNKNOWN`.
- `test_runtime_login_role_negative_privileges`: 14 negative cases all return SQLSTATE 42501 (matrix in section 5).
- `test_compose_only_gives_oracle_credentials_to_the_oracle_service`: exactly `oracle_service` holds `ORACLE_DATABASE_URL`; `api`/`mcp`/`payment_simulator`/`proxy`/`web` do not receive `ORACLE_PROVIDER_DATABASE_URL`.

Independent static cross-checks: `ORACLE_DATABASE_URL` appears only in the `oracle_service` environment of `infra/compose.dev.yml`; `services/mcp_refund_server`, `services/payment_simulator`, `services/proxy` and `services/agent` contain neither Oracle URL variable; `services/oracle/reader.py` uses explicit column lists and no `SELECT *`.

### Verdict

**PASS (Gate 1, nine-command gate).** All nine gate commands exited 0 in the clean clone at `71bc714676a5bbf39ec621e0df38b1d0a0d83e4c`, with no skips, no reruns and empty git status before and after.

### Supplementary run excluded from the verdict

The broad `uv run pytest -m integration -v` sweep was started but stopped before completion by coordinator instruction so it would not delay or change the verdict. The partial run observed 84 passed, 1 failed and 1 in progress of 159 selected tests. The one observed failure was `tests/integration/test_batch4_scenarios.py::test_s004_blind_retry_creates_two_detached_effects` (a Gate 4 scenario, not one of the nine gate commands). Because the run was stopped before the failure summary, no traceback exists; the review makes no claim about its cause or flakiness. It is not counted in the Gate 1 verdict.

### Not covered by this review

- The supplemental broad integration sweep did not complete (see above).
- Docker images were not built and the Compose stack was not launched; compose isolation was verified by the committed static YAML test plus reviewer grep.
- The runtime behavior of `infra/compose.provider-isolated.yml` against a separate provider PostgreSQL instance was not exercised; it is parsed statically by a test.
- Web UI/browser flows, manual API end-to-end use and external proxy/MCP target traffic were not exercised.
- No production payment system, real Oracle database or production credential was accessed; only the disposable local PostgreSQL was used.
- The pre-provisioned cluster's configuration, durability and isolation from production were not audited; no repeat/stress runs for flakiness were performed.

---

## 3. Schema and migration

Executor evidence at `59cdb2666b7da967218e5dbe071e7a80b51fc95c`: `alembic upgrade head` created `alembic_version = 0001_initial_schema`.

- Tables: **control 13, business 3, provider 4 = 20**, matching `database/schema.sql`.
- Deterministic seed: 3 orders, 3 refund cases, 3 payment authorizations, 3 NOT_VISIBLE read-model rows.

```text
alembic: 0001_initial_schema
tables: [('business', 3), ('control', 13), ('provider', 4)]
authorizations: 3
refund_cases: 3
```

---

## 4. Acceptance checklist

| Gate 1 item | Result | Evidence at `71bc714` |
|---|---|---|
| Reference refund service writes to the business ledger | PASS | `test_normal_refund_idempotency_and_mismatch`: MCP `issue_refund` → Payment Simulator → `provider.refund_effects`, verified by direct ledger read as the payment login |
| Oracle reads the ledger through a read-only role | PASS | `services/oracle/reader.py` uses `ORACLE_DATABASE_URL` / `asl_oracle_login` with explicit column lists; `test_oracle_authorized_columns_are_readable`; 14-case negative matrix |
| Agent/Proxy cannot access Oracle credentials | PASS | `test_services_do_not_reference_oracle_credentials`; `test_agent_and_proxy_do_not_reference_oracle_credentials`; `test_mcp_and_payment_import_without_oracle_environment`; `test_compose_only_gives_oracle_credentials_to_the_oracle_service` |
| Oracle sees exactly 1 effect after a normal refund | PASS | normal test asserts `outcome=COMMITTED`, `effect_count=1`, `total_amount_minor=5000`, `evidence_source=provider.refund_effects` |
| Oracle identifies 2 effects after the deterministic duplicate fixture | PASS | duplicate test: two distinct `provider_operation_id` values, both jobs `COMMITTED`, Oracle `effect_count=2`, `total_amount_minor=10000`, read-model count 2, direct ledger matches |
| Oracle returns UNKNOWN when state is stale/not visible and no authoritative state exists | PASS | `test_stale_read_model_without_authoritative_state_is_unknown` (real `STALE`) and `test_not_visible_read_model_without_authoritative_state_is_unknown`; both yield Oracle `UNKNOWN` (not `FAILED`) and evaluator `UNKNOWN` |
| Runtime LOGIN-role negative tests | PASS | 14 negative cases; actual LOGIN roles; SQLSTATE 42501 for every case |

Same-key behavior covered in the normal test:

- same key + same payload returns the original committed effect (no second effect);
- same key + changed amount returns `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH` and does not commit a second effect.

Anti-false-positive coverage: `test_oracle_reads_authoritative_ledger_not_stale_read_model` forces the read model to `STALE` with zero effects and confirms the Oracle still reports the authoritative ledger state (`COMMITTED`, 1 effect, `provider.refund_effects`, `PENDING_VISIBILITY`).

---

## 5. Runtime role matrix (actual LOGIN roles, SQLSTATE 42501)

```text
asl_control_login UPDATE control.run_events SET event_type='x'
asl_control_login DELETE FROM control.run_events
asl_payment_login UPDATE provider.refund_effects SET amount_minor=1
asl_oracle_login  SELECT provider_idempotency_key_digest FROM provider.refund_effects
asl_oracle_login  SELECT * FROM provider.refund_effects
asl_control_login SELECT * FROM business.orders
asl_oracle_login  INSERT INTO provider.refund_effects (effect_id) VALUES (gen_random_uuid())
asl_oracle_login  UPDATE provider.refund_effects SET amount_minor = 1
asl_oracle_login  DELETE FROM provider.refund_effects
asl_oracle_login  INSERT INTO provider.refund_jobs (provider_operation_id) VALUES ('oracle-write-probe')
asl_oracle_login  UPDATE business.refund_cases SET state = 'x'
asl_oracle_login  DELETE FROM business.refund_read_model
asl_oracle_login  CREATE TABLE provider.oracle_write_probe (id integer)
asl_payment_login DELETE FROM provider.refund_effects
```

Every case returns SQLSTATE 42501. Positive checks: the Oracle login can read the authorized `refund_effects` columns; the Payment Simulator can read `payment_authorizations` and write jobs/idempotency/effects; the Control role cannot cross schemas.

**Important:** Oracle column grants make `SELECT *` fail by design; the Oracle reader uses explicit column lists only.

---

## 6. What was implemented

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
- `tests/integration/test_gate1.py` — 12 acceptance tests, including direct ledger reads, distinct operation IDs, real `STALE` visibility, ledger-vs-read-model divergence, Oracle write denial, payment DELETE denial, Compose/Agent/Proxy credential isolation and snapshot provenance.
- `tests/integration/test_compose_isolation.py` — 3 tests, including the `oracle_service`-only credential holder check.

---

## 7. Limitations / deferred

- The MVP uses one local PostgreSQL instance; `business`/`provider` are different schemas/roles/transactions, not physical failure domains. Do not claim cross-database failure isolation.
- The reference read model is updated inline for Gate 1. Detached late commit and read-lag hooks belong to Gate 2.
- Credential isolation is proven by source scan, subprocess import without `ORACLE_DATABASE_URL`, and static Compose checks. Container/network-level isolation is exercised at Gate 6; the provider-isolated Compose overlay is parsed statically, not launched against a separate instance.
- MCP Server business validation checks case/order/amount/currency/state; provider authorization validation stays in Payment Simulator by design.
- `provider.refund_jobs` accepts `ACCEPTED`/`IN_PROGRESS`; Gate 2 adds detached commits and read-lag.
- The HTTP Oracle service path is covered by separate oracle-service tests; Gate 1's real-effect assertions use the in-process `OracleReader`. Real-effect verification through the HTTP adapter is covered by Gate 6/7 evidence, not this file.
- The supplementary broad integration sweep did not complete; its one observed Gate 4 failure has no captured traceback and is tracked as an open item outside Gate 1.
