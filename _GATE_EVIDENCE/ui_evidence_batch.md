# UI evidence batch + DNS revalidation

> **Correction (2026-12-07):** the "no PASS/FAIL promotion" browser assertion
> described below used literal backspace bytes instead of `\b` and was
> therefore vacuous. The regex was fixed in `e311e68`, the mock browser check
> was re-run and passed, and Gate 5 status is now recorded from the
> supervisor-reviewed `gate5_e2e.md`.

**Branch:** `feature/ui-batch`
**Issue:** #33

## UI

- Run detail timeline now has lane/event-type/link-method filters, UTC
  timestamps, clickable event detail (append-only attributes), a bounded
  per-lane render cap with "show more", and report metrics/hashes plus the
  scenario fault schedule/observation window.
- Event cards are real buttons with keyboard focus/pressed styling.
- Real-stack browser check adds negative auth coverage: a wrong bootstrap token
  stays on `/login` with an error and no storage, and an unauthenticated run URL
  redirects to `/login`.
- Mock browser check is cross-platform (Linux/macOS/Windows Chromium lookup) and
  now verifies an `UNKNOWN` run fixture: headline `UNKNOWN`, `IN_FLIGHT`
  evidence, no PASS/FAIL promotion.

## DNS hardening

- The worker re-runs `validate_target_endpoint` at worker start and pins the
  validated addresses for the whole worker call through a process-local
  `socket.getaddrinfo` map (`services/security/dns_pin.py`). A second DNS answer
  cannot redirect that call; the pin is removed on exit.
- Remaining limitation: this is process-local resolver pinning for worker
  target calls, not a per-connection remote attestation or TLS pin.

## Verification

```text
uv run pytest -q
176 passed in 134.69s

uv run ruff check .
All checks passed!

uv run mypy services tests
Success: no issues found in 73 source files

pnpm --filter @asl/web exec tsc --noEmit
exit 0

pnpm --filter @asl/web test
exit 0

pnpm --filter @asl/web build
exit 0

pnpm lint
exit 0

UI_BASE_URL=http://localhost:3106 UI_BOOTSTRAP_TOKEN=test-bootstrap-token pnpm --filter @asl/web browser-check
exit 0 (UNKNOWN fixture verified)
```

## Still open

- ESLint/jsx-a11y (M12), broader UNKNOWN browser fixture, timeline
  virtualization beyond the bounded per-lane cap, and remaining M/L items.
MD
