# Gate 5 UI / BFF evidence

> **Status note (2026-12-07):** this file is a point-in-time snapshot at
> `8beb15f`; gate status is now recorded in `gate5_e2e.md` at
> `e311e6889bf7537e7af8688f22d1061651cd227d` (supervisor-reviewed). Since this
> snapshot, the run page shows the contract result and a JSON export link, the
> real-stack Playwright check asserts three lanes, all export links and the
> `/runs` list, and the mock browser check's UNKNOWN regex was fixed and
> re-run.

**Commit:** `8beb15f9f93735357ca573fe230db4e83d690c41` (`feat(g5): add Next.js BFF and three-view UI`)
**Date:** 2026-12-03
**Environment:** Node 22.13.1, pnpm 10.15.1, Next.js 16.5.0, React 19.3.1, Windows 11.

---

## 1. Reproduce

```powershell
pnpm install --frozen-lockfile
pnpm lint
pnpm --filter @asl/web build
pnpm --filter @asl/web test
pnpm --filter @asl/web test:e2e
```

Observed:

```text
pnpm lint: all files formatted
next build: compiled successfully, routes /, /login, /runs, /runs/[id], /api/auth/*, /api/control/[...path]
BFF unit tests: 11 passed
BFF e2e (mock control API): 1 passed
```

Browser check (local cached Chromium, mock control API):

```text
login_screenshot: _GATE_EVIDENCE/raw/ui-login.png
dashboard_screenshot: _GATE_EVIDENCE/raw/ui-dashboard.png
run_screenshot: _GATE_EVIDENCE/raw/ui-run.png
localStorage_keys: []
sessionStorage_keys: []
control_token_in_html: false
```

Screenshots are committed under `_GATE_EVIDENCE/raw/`.

---

## 2. Acceptance checklist

| Gate 5 UI/BFF item | Result | Evidence |
|---|---|---|
| Login with bootstrap token; wrong token → 401 | PASS | `bff-e2e.mjs` |
| Session cookie HttpOnly/SameSite=Strict/Path=/; 8h; Secure under HTTPS | PASS | `session.test.ts`, cookie assertions in e2e |
| Missing/wrong Origin rejected | PASS | e2e + `http.test.ts` |
| Wrong/missing `Sec-Fetch-Site` rejected | PASS | `http.test.ts` |
| Missing/wrong CSRF rejected | PASS | e2e + `http.test.ts` |
| Host allowlist | PASS | `http.test.ts` |
| Fixed `/api/control/*` method/path allowlist; arbitrary path 404 | PASS | `allowlist.test.ts`, e2e `/admin` |
| Control API Bearer never reaches browser HTML/storage | PASS | browser check: no token in HTML; empty localStorage/sessionStorage |
| UI lists projects, shows run list and run detail | PASS | screenshots; browser check |
| Three-lane timeline renders Agent/MCP/Backend | PASS | `ui-run.png`; browser check waits for timeline |
| Report JSON/HTML/JUnit reachable through BFF session | PASS (API/BFF) | Gate 5 integration report tests; UI links use `/api/control/.../report` |
| UNKNOWN visually distinct, never PASS | PASS (rendering) | report unit tests; badge mapping uses warning style; no browser UNKNOWN run fixture |

---

## 3. What was implemented

- `apps/web/app/api/auth/*`: login, CSRF, logout; signed session, constant-time bootstrap compare, login rate limit.
- `apps/web/app/api/control/[...path]/route.ts`: fixed allowlist proxy, query filtering, server-side Bearer, no generic forwarding.
- `apps/web/lib/session.ts`: HMAC-SHA256 session, 8h TTL, CSRF binding.
- `apps/web/lib/http.ts`: Host/Origin/Fetch-Metadata/CSRF guards.
- `apps/web/app/page.tsx`: workspace (project/target/contract/scenario and run start).
- `apps/web/app/runs/page.tsx`, `apps/web/app/runs/[id]/page.tsx`: run list/detail; three-lane timeline; JSON/HTML/JUnit/Pytest links.
- `apps/web/tests/*`: 11 unit tests, BFF e2e with mock upstream, optional Chromium browser check.

---

## 4. Limitations / deferred

- Browser check uses a **mock control API**, not the full real stack; Gate 5 API integration tests separately cover the real API.
- Browser check is local-only (uses cached Chromium); CI runs build + BFF e2e but not the screenshot check.
- The browser test logs in and views the workspace/run detail; it does not click through a real run creation (mock only).
- Replay fresh-sandbox provisioning is implemented in the API (Gate 5 closure); UI Replay button uses it.
- No UI CSP header yet; Next config sets frame/nosniff/referrer only. Gate 6 must add CSP and browser negative tests.
- Stateless session cookie cannot be server-revoked before expiry; documented local limitation.
- No live SSE event push; run detail polls.
- No Playwright suite in CI yet; BFF e2e + build is the current automated gate.
