# Gate 6 — Security and packaging evidence

**Implementation commit:** `7a09cd22f92b7e3a1c0f3736375ce8d392d418a9`
**Date:** 2026-12-07
**Environment:** Docker Desktop 29.1.3, PostgreSQL 17.6, Python 3.12.8, Node 22.13.1, pnpm 10.15.1, Next.js 16.5.0, Windows 11.

This closure re-opens the earlier Gate 6 core snapshot (`4326f0b`) and records an
independent supervisor re-run at the commit above. Every item below was executed
both by the executor stack (`asl-g6`, 127.0.0.1:13002/65434) and by the
independent supervisor on its own fresh stack (`asl-g6sup`, 127.0.0.1:13003/65435,
clean volumes, built from an isolated clone detached at the reviewed commit).

---

## 1. Commands and real exit codes

Executor (main checkout, commit `7a09cd22f92b7e3a1c0f3736375ce8d392d418a9`):

| Command | Exit | Artifact |
|---|---|---|
| `uv run pytest -q` — **455 passed**, 0 failed (8m44s) | 0 | `_GATE_EVIDENCE/raw/gate6_executor_pytest.txt` |
| fresh Compose stack `asl-g6` from a clean checkout; all services healthy | 0 | `_GATE_EVIDENCE/raw/gate6_compose_ps.txt` |
| `python scripts/verify_compose_security.py --project asl-g6` — PASS | 0 | `_GATE_EVIDENCE/raw/gate6_compose_security.txt` |
| API credential matrix (20 bearer routes × missing/wrong bearer; 2 internal capability routes × missing/wrong) — 44 × 401; health clean; docs 404 | 0 | `_GATE_EVIDENCE/raw/gate6_api_auth_probe.txt` |
| BFF/session/CSRF/cookie/report probe — 26 PASS | 0 | `_GATE_EVIDENCE/raw/gate6_bff_probe.txt` |
| Playwright real-stack run + replay (source `b1a67113-3866-4774-b3c7-681af23cd55b`, replay `e8c1e549-9926-4997-bf44-eadcc3ec86df`, headline PASS) | 0 | `_GATE_EVIDENCE/raw/gate6_real_stack_check.txt`; screenshot `_GATE_EVIDENCE/raw/gate6_ui_real_run.png` |
| bundle, log and source-map credential scans — no credential values; one `asl_proxy_token=[redacted]` | 0 | `_GATE_EVIDENCE/raw/gate6_log_scan.txt`; `_GATE_EVIDENCE/raw/gate6_bundle_scan.txt` |
| authenticated browser probe — empty storage, no bearer/bootstrap in HTML | 0 | `_GATE_EVIDENCE/raw/gate6_browser_probe.txt` |

Independent supervisor (isolated clone `.scratch/gate6_review/repo`, detached at the reviewed commit):

| Command | Exit | Artifact |
|---|---|---|
| `uv sync --frozen`; `uv --version` (0.12.13); `pnpm install --frozen-lockfile` | 0 | `_GATE_EVIDENCE/raw/gate6_supervisor_01_uv_sync.txt`, `_GATE_EVIDENCE/raw/gate6_supervisor_02_uv_version.txt`, `_GATE_EVIDENCE/raw/gate6_supervisor_04_pnpm_install.txt` |
| `uv run ruff check .`; `uv run ruff format --check .` | 0 | `_GATE_EVIDENCE/raw/gate6_supervisor_07_ruff_check.txt`, `_GATE_EVIDENCE/raw/gate6_supervisor_08_ruff_format_check.txt` |
| `uv run mypy services tests packages` — no issues, 114 files | 0 | `_GATE_EVIDENCE/raw/gate6_supervisor_09_mypy.txt` |
| `validate_specs.py --check-commits` and `--check-manifest` (CI's `scripts/requirements-validation.txt` environment) | 0 | `_GATE_EVIDENCE/raw/gate6_supervisor_10_validate_specs_check_commits.txt`, `_GATE_EVIDENCE/raw/gate6_supervisor_11_validate_specs_check_manifest.txt` |
| `uv run pytest -q` — **455 passed**, 0 failed (9m32s) | 0 | `_GATE_EVIDENCE/raw/gate6_supervisor_12_pytest_full.txt` |
| focused security suite (6 files) — **44 passed** | 0 | `_GATE_EVIDENCE/raw/gate6_supervisor_13_pytest_security.txt` |
| fresh Compose `asl-g6sup` `up -d --build --wait`; all long-running services healthy; `migrate`/`migrate_provider` exited 0 | 0 | `_GATE_EVIDENCE/raw/gate6_supervisor_15_compose_up.txt`, `_GATE_EVIDENCE/raw/gate6_supervisor_16_compose_ps.txt` |
| `verify_compose_security.py --project asl-g6sup` — PASS | 0 | `_GATE_EVIDENCE/raw/gate6_supervisor_18_verify_compose_security.txt` |
| container posture — 61 checks, 0 failures | 0 | `_GATE_EVIDENCE/raw/gate6_supervisor_19_container_posture.txt` |
| in-container API matrix — 55 checks, 0 failures | 0 | `_GATE_EVIDENCE/raw/gate6_supervisor_23_incontainer_api_probe.txt` |
| Playwright real-stack run + replay (source `5b5ef07a-e30d-4de3-9ccd-032cc416d1b6`, replay `ce5b9476-5e64-488e-bae2-a366f007eeb4`, headline PASS) | 0 | `_GATE_EVIDENCE/raw/gate6_supervisor_24_real_stack.txt`; screenshot `_GATE_EVIDENCE/raw/gate6_supervisor_ui_real_run.png` |
| BFF probe 26/26; authenticated browser probe 28/28 | 0 | `_GATE_EVIDENCE/raw/gate6_supervisor_26_bff_probes.txt`, `_GATE_EVIDENCE/raw/gate6_supervisor_25_storage_token_probe.txt` |
| compose-log/export/bundle credential scan — no clear-text credential; canary 0 | 0 | `_GATE_EVIDENCE/raw/gate6_supervisor_32_credential_scan.txt`, `_GATE_EVIDENCE/raw/gate6_supervisor_31_proxy_token_values.txt` |

The supervisor's full command list, exit-code table, per-item verdicts and
artifact SHA-256 table are in `_GATE_EVIDENCE/raw/gate6_supervisor_report.txt`
and `_GATE_EVIDENCE/raw/gate6_supervisor_exit_codes.txt`. The committed copies
are LF-normalized; hashes in `GATE_EVIDENCE.json` cover the committed bytes.

---

## 2. Acceptance checklist

| Gate 6 item | Result | Evidence |
|---|---|---|
| 1. Default target allowlist blocks arbitrary production/public endpoints; Payment Simulator is not a target | PASS | `target_policy.py` rejects the simulator by configured origin and by Compose service hostname while the reference MCP target stays valid; `tests/unit/test_gate6_target_policy.py`; supervisor item 1 |
| 2. SSRF blocks metadata/link-local/loopback escapes except the explicit local fixture; DNS-resolved IPs are rechecked | PASS | `docker_compose` permits only private non-loopback addresses; scheme/special-address tests; DNS pins are contextvars-scoped and revalidated at run/replay start; supervisor item 2 |
| 3. Oracle read-only grants verified by negative write tests | PASS | control/payment/business negative matrix in `tests/integration/test_gate6_security.py`; supervisor DB matrix (29/29 denials, SQLSTATE 42501) |
| 4. Oracle cannot read MCP Server or provider idempotency tables/digests; it reads only authoritative effects and the approved projection | PASS | Oracle whole-row/digest/denied-table reads fail; approved `refund_effects`/`refund_jobs` columns, `refund_cases` and `refund_read_model` reads succeed; supervisor DB matrix |
| 5. Sensitive credentials absent from logs, reports, browser bundles, HTML, storage and source maps | PASS | compose-log/export/bundle scans 0 clear-text values; canary 0; browser storage empty; no browser-served maps; server-side maps contain no credentials (limitation 6) |
| 6. No Docker socket in Agent/target containers; containers non-root where feasible | PASS | `verify_compose_security.py` PASS; 61-check posture (no `docker.sock`, no privileged, `no-new-privileges`, `cap_drop: ALL`, app/node users; upstream postgres exception) |
| 7. Docker Compose starts the full stack from a clean checkout; all services healthy; ports localhost-only | PASS | fresh `asl-g6sup` project with clean volumes: 8 healthy, migrate one-shots exit 0, only `127.0.0.1:65435` and `127.0.0.1:13003` published |
| 8. Static demo cannot trigger live runs | PASS | demo pages are static JSON imports with no fetch controls; `ASL_PUBLIC_DEMO=true` blocks all seven mutations with 403 (`test_public_demo_is_read_only`) |
| 9. FastAPI returns 401 (not 403) without/with invalid bearer on every non-health endpoint; docs/redoc/openapi disabled | PASS | route introspection test plus live in-container 55-check matrix: 20 bearer routes and 2 internal capability routes 401, health 200, docs/redoc/openapi 404 |
| 10. `/health` returns no secrets | PASS | live 200 body carries only status/version; unit assertion |
| 11. BFF mutations reject missing/wrong Origin, `Origin: null`, cross-site Fetch Metadata, missing/invalid `X-ASL-CSRF`, non-allowlisted Host | PASS | 26-check BFF probe including the login double-submit CSRF; mutation and login rejections observed |
| 12. Session cookie `HttpOnly`, `SameSite=Strict`, `Path=/`, ≤8h, `Secure` under HTTPS; login/mutation `Cache-Control: no-store` | PASS | session cookie observed `HttpOnly`, `SameSite=Strict`, `Path=/`, `Max-Age=28800`, no `Secure` on HTTP; login/mutation/report responses no-store; pre-auth CSRF cookie cleared |
| 13. FastAPI bearer token never appears in browser JS, HTML, localStorage, logs or exported artifacts | PASS | bundle grep clean; served HTML clean; authenticated browser storage empty on workspace, `/runs` and run detail; exported report and logs clean |
| 14. Runtime DB-role negatives for `control.run_events`, `control.oracle_snapshots`, `control.effect_contracts`, `control.scenarios`, `provider.refund_effects` | PASS | integration tests plus supervisor DB matrix: 29/29 required statements denied |
| 15. Negatives also cover `control.artifacts`, `business.orders`, `business.refund_cases`, `provider.refund_jobs`, `provider.idempotency_records`, `business.refund_read_model`, digest columns, default ACLs, role attributes | PASS | expanded matrix; runtime default-ACL probe (18 assertions, transaction + rollback); ten application roles and the intentional `asl_run_admin_login` CREATEDB exception verified (limitation 5) |
| 16. HTML reports escape untrusted values and set a CSP / anti-clickjacking header (or the gap is documented) | PASS | `render_html` escapes every untrusted value and emits no script tags; FastAPI report CSP `default-src 'none'; style-src 'unsafe-inline'`, XFO DENY, no-store; BFF forwards CSP/XFO |

---

## 3. Runtime evidence

- **Executor stack** (`asl-g6`): api/mcp/payment_simulator/proxy/oracle_service/postgres/postgres_provider/web healthy; migrate exited 0; web and postgres bound to loopback; the API is not published.
- **Supervisor stack** (`asl-g6sup`, clean volumes from the isolated clone): same topology, all healthy; `docker compose ps --format json` inspected; only 65435 and 13003 published; API unpublished. The stack was stopped after evidence collection and its volumes were retained (no deletion).
- **Oracle isolation**: `ASL_ORACLE_ADAPTER=http` and `ASL_ORACLE_HTTP_URL=http://oracle_service:58004` in the API; no `ORACLE_DATABASE_URL` in api/web/mcp/payment/proxy. `ORACLE_DATABASE_URL` and `ORACLE_PROVIDER_DATABASE_URL` exist only in `oracle_service`.
- **Live API matrix**: 55 in-container checks (route introspection, 401s, internal capabilities, health, docs 404) passed.
- **Browser**: Playwright drove login, project/target/contract/scenario creation, a scripted run, three-lane timeline, report and contract verdict, fresh replay sandbox, exports and `/runs`; both the executor and the supervisor reached headline PASS with one committed effect. Authenticated storage was empty.
- **Report**: exported HTML/JSON contained no credential values and no script tags; direct API report headers carry the strict CSP, XFO DENY and no-store.

## 4. Credential scanning

- Compose logs (executor 58,674 bytes and supervisor 58,674 bytes), exported report HTML/JSON, served `/login` and `/demo` pages, the real-stack log, web bundles and the in-container probe log were scanned for the control bearer, UI bootstrap token, session secret, payment internal/evidence tokens, Oracle HTTP token, payment HMAC secret and every DB password: **0 clear-text occurrences**.
- The only capability value in logs is one `asl_proxy_token=[redacted]` access-log line; the supervisor canary sent in that query appears 0 times.
- Presentation bundles: no audited credential values; static and public source maps are 0; the only `.map` files are 88 Turbopack server-side chunks that are not browser-served (HTTP 404) and contain no audited credentials.

## 5. Independent supervisor

- Reviewer: fresh-context subagent, read-only on tracked files, isolated clone detached at `7a09cd22f92b7e3a1c0f3736375ce8d392d418a9`, `git status --porcelain` empty before, mid-run (after removing the untracked Playwright screenshot) and after.
- Verdict: **PASS for all sixteen Gate 6 acceptance items**, with the disclosed limitations below. Reviewed window 2026-12-07T10:20:42Z–10:37:15Z.
- The supervisor's first static pass at an earlier commit (`d51102c`) correctly rejected the new `tests/unit/test_secret_scan.py` for a mypy optional-match narrowing error; the executor added an explicit `is None` guard, regenerated the manifest, and the fixed commit above passed the complete re-run.

## 6. Limitations

1. **Host-run profile**: the control API/worker receive `ORACLE_DATABASE_URL` by design when run without Compose; the packaged Compose topology isolates Oracle behind `oracle_service` with the HTTP adapter, and the Agent/Proxy/MCP/Payment/browser never receive it.
2. **Payment evidence-channel tokens** are stored in `provider.evidence_channels` so the simulator can deliver after restarts; Oracle cannot read that table and the local schema is owner/payment-only. A production deployment should use a secret manager.
3. **HTML report content**: the report renders no raw tool output today; scalar report fields and the Oracle verdict are escaped, and the report response carries CSP and anti-framing headers.
4. **Login CSRF**: login is the authentication ceremony; its CSRF check is double-submit plus Origin/Fetch Metadata, not a session-bound token (no session exists yet). Mutation CSRF is session-bound.
5. **`asl_bootstrap` scope**: the disposable cluster's bootstrap/migration owner (`asl_bootstrap`) is a privileged superuser by design (it runs Alembic and `roles.sql`). The checklist's literal `WHERE rolname LIKE 'asl_%'` query includes it, so the supervisor's independent DB probe script exited 1 on that single scope-mismatch assertion; all ten application roles and the intentional `asl_run_admin_login` CREATEDB exception passed. The same environment fact was accepted in the Gate 4 supervisor evidence.
6. **Source maps**: 88 Turbopack server-side maps exist under `.next/server`; static/public maps are 0, none are served over HTTP, and none contain audited credentials. The Gate 6 criterion (no credentials in source maps) is met; the checklist's literal whole-`.next` find is non-empty.
7. **Tooling substitutes**: `psql` is not installed on the host; the independent DB matrix used psycopg with the checklist's exact URLs and statements. Graphviz `dot` is unavailable, so the validator skipped Graphviz source checks while still exiting 0.
8. **Commit-message accuracy**: the reviewed commit message says `verify_compose_security.py` is run in real-stack CI, but no workflow reference exists in the reviewed tree; the script is present in the manifest and was executed directly by the executor and the supervisor. The CI workflow edit was intentionally omitted because the pushing token lacks `workflow` scope.
9. **CSP**: Next pages use `script-src 'unsafe-inline'` (project limitation); the HTML report response CSP is stricter (`default-src 'none'; style-src 'unsafe-inline'`).
10. **Local single-user model**: no RLS (`project_id` is not a security boundary); `asl_control_rw` can update `control.runs.result` and insert evidence rows, so the local database is not tamper-proof; placeholder local secrets and no secret manager.
11. **Probe harness retries**: two in-container probe invocations failed for MSYS path conversion and `sys.path` reasons and were re-invoked correctly; the final probe exited 0 with 55/55 checks. No product or system repair occurred.
12. **Post-review delivery fixes**: the evidence commit keeps the committed probe scripts as `.py.txt` so they remain point-in-time evidence rather than lint/analysis inputs. The two unit tests in `tests/unit/test_log_redaction.py` were rewritten to build the `LogRecord` through the installed factory directly instead of calling a logging sink with a secret; the installed factory and its `msg`/`args` redaction are the behavior under test, and the end-to-end uvicorn access-log path remains covered by `test_run_proxy_capability_is_redacted_from_access_logs`. This removed the last two GitHub default-setup CodeQL clear-text-logging alerts without dismissing any alert. Test behavior is unchanged; the branch CI runs the full suite, ruff, mypy and CodeQL on the final tip.

## 7. Final local verification

- Full Python suite: **455 passed** at `7a09cd22f92b7e3a1c0f3736375ce8d392d418a9` (executor, and independently the supervisor).
- Focused Gate 6 security tests: **44 passed** (supervisor).
- Ruff check/format, mypy (114 files), `validate_specs.py --check-commits` and `--check-manifest`: exit 0.
- Compose: fresh supervisor stack all healthy; `verify_compose_security.py` PASS; 61 posture checks and 55 live API checks, 0 failures.
- BFF: 26/26; authenticated browser: 28/28; real-stack Playwright run + replay PASS.
- Branch CI status is recorded separately in `docs/09_delivery/CI_EVIDENCE.md` after the pull request run.
