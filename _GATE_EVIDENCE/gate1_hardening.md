# Gate 1 — post-PASS hardening

**Status:** additional evidence, not a new Gate 1 verdict.
**Gate 1 PASS remains anchored at the supervisor-reviewed commit `71bc714676a5bbf39ec621e0df38b1d0a0d83e4c`** (evidence merged in PR #74, `59fe076`).
**Hardening test commit:** `e15807394d040e188064124bb578ec073d0117bb`.
**Date:** 2026-12-07.
**Trigger:** external independent review of the Gate 1 evidence set (2026-12-07); all nine questions answered "A", with three concrete follow-ups.

This file does not replace, extend or reopen the signed Gate 1 evidence in `gate1_db_oracle.md`. It records what was strengthened after that PASS, at a different commit, and explicitly separates the two.

---

## 1. Commit roles

| Role | Commit | Note |
|---|---|---|
| Tested code commit (supervisor re-run) | `71bc714676a5bbf39ec621e0df38b1d0a0d83e4c` | The nine gate commands ran in an isolated clone at this commit |
| Code merge (PR #73) | `72c7671b17b3c4524ad364213b0e793c3a5bcae6` | Merge of the coverage-hardened Gate 1 tests |
| Evidence record merge (PR #74) | `59fe076b663fc0dd7335e496187492f2d79f7675` | Supervisor evidence and PASS recorded |
| Flake fix merge (PR #75) | `cbcdf5850316d8efea691a3afdba94583c6e6e8d` | S-004 and short-deadline timing races removed |
| This hardening test commit | `e15807394d040e188064124bb578ec073d0117bb` | Q3/Q5/Q9 follow-ups below |

A later change to Gate 1 code or tests requires a new review; the `71bc714` PASS is not extensible to unrelated commits.

---

## 2. Review dispositions

| Question | Disposition | Action taken |
|---|---|---|
| Q1 acceptance commit | Accepted | Commit roles recorded above; PASS stays at `71bc714` |
| Q2 ledger and service naming | Accepted | `provider.refund_effects` is the reference business-effect ledger; Payment Simulator is the reference execution service; MCP `issue_refund` is the entrypoint. No schema change. |
| Q3 Agent/Proxy credential isolation | Accepted with one correction | See section 3. The review's proposed "spawn a process and inspect its environment" is circular: a subprocess inherits the launcher's environment and the test itself would set or strip the variable. The meaningful test is that agent/proxy modules start with both Oracle URL variables absent, plus the static Compose check. Container-runtime isolation remains Gate 6. |
| Q4 STALE / PENDING_VISIBILITY / FAILED_CONFIRMED | Accepted | Existing behavior matches: `STALE` with no authoritative job/effect is `UNKNOWN`; `STALE` with a ledger effect is `COMMITTED` + `PENDING_VISIBILITY`; `FAILED_CONFIRMED` is an authoritative terminal result; bare `FAILED` is not inferred from missing read-model rows. |
| Q5 Oracle DML negative matrix | Accepted | Expanded to all four Gate 1 tables × INSERT/UPDATE/DELETE (12 combinations), plus `CREATE TABLE`, existing `SELECT *`/digest denial, authorized-column read, and payment UPDATE/DELETE denial. |
| Q6 ASL-0105 | Accepted, without inventing history | ASL-0105 is absent from the current backlog. It is recorded as unassigned/not currently defined; this file does not claim it was deprecated or renumbered. Gate 1 acceptance continues to come only from `docs/05_plan/acceptance_gates.md`. |
| Q7 single PostgreSQL instance | Accepted | Logical isolation only; no physical failure-domain or cross-database claim. |
| Q8 evidence commands and "19 passed" | Accepted | The nine supervisor commands and their own artifacts are the record; no aggregate "19 passed" claim remains. |
| Q9 Oracle HTTP real-effect test | Accepted as service-level hardening | Added below. It is not one of the seven formal Gate 1 acceptance items and is not part of the `71bc714` supervisor evidence. |

---

## 3. What changed at `e158073`

### 3.1 Complete Oracle DML denial matrix

`test_runtime_login_role_negative_privileges` now covers `provider.refund_effects`, `provider.refund_jobs`, `business.refund_cases` and `business.refund_read_model`, each with INSERT, UPDATE and DELETE denied at SQLSTATE 42501, plus `CREATE TABLE` denied. It keeps the existing `SELECT *` and idempotency-digest denials and the authorized-column positive read. Payment Simulator UPDATE/DELETE on `provider.refund_effects` stay denied; INSERT is exercised by the normal refund test.

### 3.2 Agent/Proxy process-start boundary

`test_agent_and_proxy_import_without_oracle_environment` starts subprocesses with `ORACLE_DATABASE_URL` and `ORACLE_PROVIDER_DATABASE_URL` removed and imports `services.agent.llm` and `services.proxy`. It complements the existing source scan and the Compose environment-key test. It does not claim container-runtime isolation; that is Gate 6.

### 3.3 Oracle HTTP real-effect path

`test_snapshot_after_real_refund_reports_authoritative_effect` issues a real refund through the MCP server, then reads `GET /snapshot` from the running Oracle HTTP service against real PostgreSQL. It asserts `COMMITTED`, `effect_count=1`, `total_amount_minor=5000`, `evidence_source=provider.refund_effects`, `refund_case_exists=true` and complete coverage. This closes the gap between `OracleReader` and the deployed HTTP read path without changing the signed Gate 1 verdict.

---

## 4. Local evidence at `e158073`

Environment: disposable PostgreSQL 17.6 at `127.0.0.1:55432`, Windows 11, uv 0.12.13.

```text
uv run pytest tests/integration/test_gate1.py tests/integration/test_oracle_service.py -q
26 passed, 4 warnings in 99.98s
```

- `tests/integration/test_gate1.py`: 13 tests collected.
- `tests/integration/test_oracle_service.py`: 13 tests collected.
- `uv run ruff check .`: pass.
- `uv run ruff format --check .`: 190 files already formatted.
- `uv run mypy services tests`: no issues in 98 source files.

CI on the hardening PR is the published verification for this commit; the GitHub Actions run and required checks are linked from that PR.

---

## 5. What this file does not claim

- It does not extend the Gate 1 PASS beyond `71bc714`.
- It does not show container-runtime isolation, Docker/Compose stack behavior, Web UI or external-target behavior.
- It does not make `GET /snapshot` a formal Gate 1 acceptance item.
- It does not assert that ASL-0105 once existed or was deprecated.
- It does not claim physical database isolation.
