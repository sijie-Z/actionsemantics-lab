# Gate 6 — Security and packaging evidence

**Implementation commit:** `4326f0b9ba4871ec8509f2f0704da95a35b902da`
**Date:** 2026-12-03
**Environment:** Docker Desktop, PostgreSQL 17.6, Python 3.12, Node 22.13.1, Next.js 16.5.0, Windows 11.

---

## 1. Commands

```powershell
uv run pytest tests/integration/test_gate6_security.py `
  tests/unit/test_gate6_target_policy.py tests/unit/test_gate6_report.py -v

docker compose -f infra/compose.dev.yml config --quiet
docker compose -f infra/compose.dev.yml up -d --build --wait

# clean-volume verification (separate project/volume; no deletion of the main volume)
$env:ASL_PG_PUBLISH_PORT="65432"; $env:ASL_WEB_PUBLISH_PORT="13000"
$env:ASL_WEB_ORIGINS="http://127.0.0.1:13000,http://localhost:13000"
docker compose -p asl-cleantest -f infra/compose.dev.yml up -d --build --wait
UI_BASE_URL=http://127.0.0.1:13000 pnpm --filter @asl/web real-stack-check
```

Raw output: `_GATE_EVIDENCE/raw/gate6_pytest.txt`, `_GATE_EVIDENCE/raw/gate6_compose.txt`.

---

## 2. Acceptance checklist

| Gate 6 item | Result | Evidence |
|---|---|---|
| Target allowlist blocks public/production; Payment Simulator not a target | PASS | `test_api_rejects_metadata_and_public_targets`; compose API allowlist excludes `payment_simulator` |
| SSRF blocks metadata/link-local/loopback escapes except explicit local fixture | PASS | `test_gate6_target_policy.py` (8.8.8.8, 169.254.169.254, fd00:ec2::254, fe80::1, mixed DNS) |
| DNS-resolved IPs rechecked | PASS | resolver validation at target create **and** run/replay start |
| Oracle read-only grants verified by negative write | PASS | `test_control_login_cannot_mutate_evidence_or_contracts`; `test_payment_login_cannot_mutate_effect_ledger` |
| Oracle cannot read MCP/provider idempotency tables/digests | PASS | `test_oracle_cannot_read_digests_or_whole_rows`; authorized columns pass |
| Credentials absent from logs/reports/browser/storage/source maps | PASS | bundle/log grep empty; browser check no token in HTML/localStorage/sessionStorage |
| No Docker socket; non-root where feasible | PASS | `gate6_compose.txt`: api/mcp/payment/proxy `uid=10001(app)`, web `uid=1000(node)`, no `docker.sock` |
| Full Compose from clean checkout | PASS | `asl-cleantest` project created new volume/networks and reached all-healthy; UI real-stack run at `:13000` |
| Ports localhost-only | PASS | web `127.0.0.1:3000`, postgres `127.0.0.1:55432`; API/MCP/payment/proxy not published |
| Static demo cannot trigger live runs | PASS | `ASL_PUBLIC_DEMO=true` blocks `POST /runs` and replay with 403 |
| Every non-health API endpoint returns 401 without/invalid bearer | PASS | `test_every_non_health_api_endpoint_requires_401` (16 routes); docs/redoc/openapi 404 |
| `/health` no secrets | PASS | health assertion; compose healthcheck |
| BFF mutations reject Origin null/missing/wrong, cross-site Fetch Metadata, CSRF, bad Host | PASS | `http.test.ts` + BFF e2e; login wrong token 401 |
| Session cookie HttpOnly/SameSite=Strict/Path=/≤8h/Secure under HTTPS | PASS | `session.test.ts`; e2e cookie assertions |
| Login/mutation Cache-Control no-store | PASS | BFF e2e |
| FastAPI bearer never in browser JS/HTML/storage/logs/artifacts | PASS | bundle/log scans; browser check |
| Runtime DB-role negative matrix (events/snapshots/contracts/scenarios/artifacts/orders/cases/jobs/idempotency/read model) | PASS | 8 security integration tests |
| Role attributes no superuser/createdb/createrole/bypassrls | PASS | `test_login_roles_have_no_escalation_attributes` |
| HTML report escaping + CSP/anti-clickjacking | PASS | `test_gate6_report.py`; Next CSP `frame-ancestors 'none'`; report CSP header |

---

## 3. Runtime evidence

- Main stack: api/mcp/payment_simulator/proxy/web all healthy; web and postgres bound to `127.0.0.1`.
- Clean-volume stack (`asl-cleantest`): new volume `asl-cleantest_asl_pgdata`, new networks; migrate/roles/seed completed; all services healthy; real browser run completed PASS with 1 committed effect and three-lane timeline. Screenshot: `_GATE_EVIDENCE/raw/ui-real-run.png`.
- Token scans over the running web image and compose logs found no control/bootstrap/Oracle passwords.
- Oracle env absent from web/mcp/payment/proxy; present only in the control API/worker (documented limitation).

## 4. Limitations

- The control API/worker container still holds `ORACLE_DATABASE_URL`; the Agent/Proxy/MCP/Payment/browser do not. A separate Oracle HTTP service/container is future hardening.
- CSP uses `script-src 'unsafe-inline'` for Next.js inline bootstrap; a nonce/hash CSP is future work.
- Clean-volume verification left the `asl-cleantest` containers/volume stopped (no deletion was requested). It does not remove data.
- No secret manager; local placeholder secrets only.
- GitHub: private `sijie-Z/actionsemantics-lab` created; `main`, `develop` and the feature branch pushed over SSH; issue #1, PR #2 merged at `2f12d2d`; all **7 GitHub Actions jobs green** on the PR and on `develop` (raw: `_GATE_EVIDENCE/raw/github_ci.txt`). This is a historical 2026-12-03 snapshot: the workflow later grew to eight and then nine jobs; job count is delivery evidence, not a Gate 6 criteria item.
- Branch protection/required checks are **enabled** on `develop` and `main`: strict status checks `lint,typecheck,test,integration,contract,compose,node`; PR required; force-push/deletion disabled. Repository is now public to enable this on the free plan.
- One full-suite run under heavy Docker build load produced a transient legacy-stateless cancellation flake; the test passed alone and the full 59-test suite passed with application containers stopped.

## 5. Final local verification

- Full Python suite: **59 passed** locally; GitHub integration/security jobs green.
- Gate 6 tests: **15 passed**.
- BFF unit: **12 passed**; BFF e2e: **1 passed**.
- Ruff, format, mypy clean; compose config valid.
