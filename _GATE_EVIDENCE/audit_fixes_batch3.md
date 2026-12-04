# Post-v0.1.0 audit fixes — batch 3

**Branch:** `fix/audit-batch3`
**Issue:** #33
**Date:** 2026-12-04

## Fixed

- **Oracle auth fails closed:** an unset/blank `ASL_ORACLE_SERVICE_TOKEN` returns
  `503 ORACLE_AUTH_NOT_CONFIGURED`; the old open behavior requires the explicit
  loopback-only `ASL_ORACLE_ALLOW_INSECURE=1`.
- **Oracle network isolation:** `oracle_service` is alone on `asl-oracle`;
  `mcp`, `payment_simulator` and `proxy` stay on `asl-local` and cannot reach it.
  Only `api` and `postgres` join both networks; a Compose topology test guards it.
- **Detached commit restart recovery:** detached jobs persist
  `scheduled_commit_at`; a daemon sweeper commits due `ACCEPTED` jobs after a
  restart. A direct integration test forces a due job and recovers it.
- **Event pagination:** `GET /runs/{id}/events` accepts `limit` (1–5000,
  default 1000) and the repository applies `LIMIT`; timeline still uses the
  bounded default.
- **Blocking DB calls:** public Control API DB routes are synchronous FastAPI
  handlers, so FastAPI runs them in its threadpool instead of blocking the
  asyncio event loop. Async-only routes (internal proxy, MCP probe, lifespan and
  background worker) remain async.
- **H4 replay report consistency:** replay reports rewrite `field_equals`
  invariants for the run's fresh sandbox identifiers before evaluation. A valid
  replay no longer turns FAIL merely because its case/order/payment IDs differ
  from the stored contract's original scope.
- **Unique-version races:** contract creation uses
  `ON CONFLICT (...) DO NOTHING` and re-reads the immutable row; scenario
  creation retries `max(version)+1` on `UniqueViolation`, returning 409 after
  bounded retries.

## Verification

```text
uv run pytest -q
176 passed in 114.27s

uv run ruff check .
All checks passed!

uv run mypy services tests
Success: no issues found in 73 source files
```

## Still open

- DNS rebinding is mitigated by allowlisting/revalidation but the connection is
  not pinned to the validated address (MCP client header limitations).
- The physical provider database remains shared; run scoping is logical.
- Exact S-004 multi-attempt blind-retry and the remaining batch-1 items are
  tracked in issue #33.
MD
