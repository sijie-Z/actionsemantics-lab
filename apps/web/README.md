# Web UI and BFF

Next.js App Router UI for the local single-user ActionSemantics Lab.

## Run

```powershell
cd apps/web
Copy-Item .env.example .env.local
# edit the tokens; keep the control token server-side
pnpm install
pnpm --filter @asl/web build
pnpm --filter @asl/web start
```

Open `http://127.0.0.1:3000/login` and enter `ASL_UI_BOOTSTRAP_TOKEN`.

The control API must be running at `CONTROL_API_BASE_URL` (origin only, default
`http://127.0.0.1:8080`). The browser never receives `ASL_CONTROL_API_TOKEN`; the BFF
attaches it server-side.

## Security contract

- `HttpOnly`, `SameSite=Strict`, `Path=/`, 8-hour signed session cookie.
- Session-bound CSRF token; returned by login and `/api/auth/csrf`, kept in memory only.
- Mutations require exact `Origin`, `Sec-Fetch-Site: same-origin`, valid CSRF, and an
  allowlisted `Host`.
- `/api/control/*` is a fixed method/path allowlist, not a generic URL forwarder.
- `/health`-equivalent liveness is the control API's job; the UI has no secret-bearing
  health endpoint.

## Tests

```powershell
pnpm --filter @asl/web test        # BFF/session/allowlist unit tests
pnpm --filter @asl/web test:e2e    # login + CSRF + mock upstream
pnpm --filter @asl/web browser-check  # optional local Chromium screenshots
```

`browser-check` uses the cached Playwright Chromium on this machine; it is not a CI
requirement. The BFF e2e test starts its own Next server and mock control API.

## Known limitations

- Single-user local session; no server-side revocation registry.
- UI pages are client-rendered; no streaming event push yet (polling).
- Replay does not reset a fresh registered sandbox.
- Full SSRF/DNS-rebinding/container isolation and CSP hardening remain Gate 6 work.
