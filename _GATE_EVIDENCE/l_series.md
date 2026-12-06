# L-series UI/evidence polish

**Branch:** `feature/l-series`
**Issue:** #33 (M9/L-series)

## Fixed

- **Logout:** a client `LogoutButton` in the top bar calls the CSRF-protected
  logout route, returns to `/login`, and reports failures; nav wraps on narrow
  screens.
- **Login errors:** the login page now surfaces the BFF `ApiError.message`
  instead of a generic failure.
- **Session strictness:** `verifySession` requires exactly two base64url parts,
  non-empty sid/csrf of minimum length, and an integer unexpired `exp`; tests
  cover extra segments/whitespace.
- **Evidence headers:** HTML/JUnit/Pytest downloads carry `nosniff`,
  `no-referrer`, `no-store`, `X-Frame-Options: DENY`; HTML also keeps its CSP.
  JSON reports are `no-store`.
- **Loading/error boundaries:** root `loading.tsx` and `error.tsx` give a
  retryable error state and an explicit “evidence survives” message.
- **Static demo index:** `/demo` now includes a dataset index (one bundled
  synthetic failure) and an in-page replay anchor; lane/source mapping remains
  explicit.

## Verification

```text
uv run pytest -q
178 passed in 147.25s

uv run ruff check .
All checks passed!

uv run mypy services tests
Success: no issues found in 75 source files

pnpm --filter @asl/web test
exit 0

pnpm --filter @asl/web exec tsc --noEmit
exit 0

pnpm --filter @asl/web build
exit 0

pnpm lint
exit 0 (Prettier + ESLint/jsx-a11y)
```

## Still open

- Deeper multi-dataset demo fixtures (M9 content depth), matrix dimension
  expansion beyond protocol/adapter/contract/fault signature, and any remaining
  L-series visual/theme polish. Physical DB-per-run isolation remains a documented
  architectural limitation.
MD
