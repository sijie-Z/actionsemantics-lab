# Local Authentication and Browser Request Security

## Scope

The MVP is single-user and local-first. It does not implement multi-tenant identity, team membership, SSO, or enterprise RBAC. “Single-user” does **not** mean unauthenticated: the control API and browser mutation routes are protected.

## Trust boundary

- FastAPI Control API is reachable only from the private Compose network by default. Do not publish its container port to the host in the default Compose profile.
- Every non-health Control API endpoint requires `Authorization: Bearer <ASL_CONTROL_API_TOKEN>`.
- Missing or invalid credentials return **401**, not 403. Authorization failures (authenticated but not allowed) use 403.
- FastAPI's automatic `/docs`, `/redoc` and `/openapi.json` routes are also non-health endpoints. Disable them in production/local-default mode or protect them with the same Bearer dependency; never leave them anonymously reachable.
- The control token is server-side only. The Next.js server-side BFF reads it from the environment and forwards it to FastAPI. Never expose it through `NEXT_PUBLIC_*`, browser JavaScript, HTML, source maps, logs, or localStorage.
- The browser talks to same-origin Next.js BFF routes, not directly to FastAPI. A developer CLI may call the loopback-bound API directly with the bearer token.

## Same-origin BFF route contract

The Next.js BFF exposes only these fixed routes; do not implement a generic URL-forwarding proxy:

| Route | Method | Required protection | Behavior |
|---|---|---|---|
| `/api/auth/login` | POST | Exact Origin, `Sec-Fetch-Site: same-origin`, rate limit | Accepts `bootstrap_token`; constant-time compare; sets signed session cookie; returns CSRF token once |
| `/api/auth/csrf` | GET | Valid signed session | Returns the session-bound CSRF token; does not rotate it within the session |
| `/api/auth/logout` | POST | Valid session + exact Origin + same-origin Fetch Metadata + CSRF | Clears the browser cookie and returns 204 |
| `/api/control/{fixed-path}` | Allowlisted API methods | Valid session; mutation protections below | Forwards only known Control API paths to `CONTROL_API_BASE_URL`, attaching the server-side Bearer token |

The BFF must not accept an arbitrary upstream URL, path traversal, arbitrary Host, or caller-supplied Authorization header. Maintain an explicit method/path allowlist that mirrors the FastAPI OpenAPI surface.

`CONTROL_API_BASE_URL` is the FastAPI origin only (for the host-run profile, `http://127.0.0.1:8080`). The FastAPI OpenAPI base path is `/api/v1`; each fixed BFF route maps an explicit browser path to one explicit upstream `/api/v1/...` path. Do not concatenate a caller-supplied path or treat the environment variable as a complete endpoint URL.

## Bootstrap/session flow

1. Generate independent random secrets for `ASL_CONTROL_API_TOKEN`, `ASL_UI_BOOTSTRAP_TOKEN`, and `ASL_SESSION_SECRET` (at least 32 random bytes each; use distinct values).
2. The user enters `ASL_UI_BOOTSTRAP_TOKEN` into the local UI login screen. The BFF compares it in constant time, applies a local rate limit, and never logs the submitted value.
3. On success, the BFF issues a signed session cookie named `__Host-asl_session` (when served over HTTPS; use a local-only name under plain HTTP): `HttpOnly`, `SameSite=Strict`, `Path=/`, short-lived (8 hours maximum), and `Secure` when served over HTTPS. The signing key is `ASL_SESSION_SECRET`. Set `Cache-Control: no-store` on login/CSRF responses so the token is not cached.
4. The BFF returns a session-bound CSRF token to the UI. Keep it in memory only (not localStorage/sessionStorage) and send it in `X-ASL-CSRF` for every mutation. The signed session binds the CSRF token to the session ID; compare in constant time.
5. On page reload, authenticated same-origin `GET /api/auth/csrf` returns the same session-bound token until the session expires. Logout clears the browser cookie. Because the MVP session is stateless, a copied cookie cannot be server-revoked before its expiry; keep its lifetime short (maximum 8 hours) and document server-side revocation as a future session-registry improvement.

## Required checks on every browser BFF request

- Require a valid signed, unexpired session for protected routes.
- For all state-changing methods, require an exact `Origin` match in `ASL_ALLOWED_ORIGINS`; reject missing or untrusted Origin.
- Require `Sec-Fetch-Site: same-origin` for browser mutations. Do not accept `cross-site` or `same-site` as equivalent.
- Require `X-ASL-CSRF` to match the session-bound token.
- Validate `Host` against the configured local host allowlist (`ASL_ALLOWED_HOSTS`, a comma-separated set of exact hosts); defend against DNS rebinding. `ASL_ALLOWED_ORIGINS` is for Origin, not Host.
- Never enable wildcard CORS. Prefer no CORS because the browser only uses same-origin BFF routes.
- Apply request body size limits and rate limits to login and mutation routes. The MVP may use a bounded in-process limiter because it is single-user/single-instance; multi-instance deployment must replace it with a shared limiter before exposure.

## FastAPI OpenAPI security

The FastAPI API uses an HTTP Bearer scheme named `LocalControlBearer` for all paths except `/health`. `/health` must return only non-sensitive liveness/readiness/version metadata. The API bearer token is independent of the UI bootstrap token and session signing key.

## Payment Simulator internal auth

- Every Payment Simulator `/internal/*` route (refund create, cancel, job status,
  evidence-channel registration) requires a per-caller bearer:
  `ASL_PAYMENT_API_TOKEN` for the Control API or `ASL_PAYMENT_MCP_TOKEN` for the
  MCP server.
- The legacy shared `ASL_PAYMENT_INTERNAL_TOKEN` is ignored unless
  `ASL_ALLOW_LEGACY_PAYMENT_BEARER=true`. Even when enabled, it may create,
  cancel and query jobs but cannot register evidence channels.
- A blank token set fails closed with 503 `PAYMENT_AUTH_NOT_CONFIGURED`;
  missing, wrong or non-Bearer credentials return 401 with
  `WWW-Authenticate: Bearer`.
- The tokens are static bearer values; rotation uses comma-separated values and
  a revoked-token deny list. There is no expiry, API-driven rotation or mTLS.
- The evidence-channel route keeps its required second factor
  `x-asl-internal-token` (`ASL_PAYMENT_EVIDENCE_TOKEN`; 503 when either the
  bearer or this token is unconfigured) and rejects any path other than
  `/internal/run-events/{run_id}`. Only the API caller may register.
- Never log either token or include it in evidence/reports.

## HTML report and untrusted content

Reports contain tool outputs and agent traces, which are untrusted data. The report renderer must HTML-escape untrusted values and set a restrictive `Content-Security-Policy` plus `X-Frame-Options`/`frame-ancestors`. Report downloads should use `Content-Disposition: attachment` where practical. If CSP is deferred, record it as a known limitation in the report's `limitations` array.

## Local-only limitations

- Default networking is localhost / internal Compose network only. The default deployment is not a public multi-user service.
- If exposing the UI/API beyond localhost, add TLS, a production identity provider, per-user authorization, audit controls, secret manager integration and a formal security review first.
- Never enable arbitrary public MCP targets or production payment credentials in the demo profile.
- **Known local single-user limitations:** there is no RLS, so `project_id` is not a security boundary; `asl_control_rw` can update `control.runs.result` and insert evidence rows, so the local database is not tamper-proof. These are accepted only for a single-user local MVP and must be revisited before shared deployment.
