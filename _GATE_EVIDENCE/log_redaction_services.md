# Component-service log redaction (NFR-003)

**Date:** 2026-12-09
**Branch:** `feat/log-redaction-services` (base `develop` `307cf5c`)
**Scope:** close the NFR-003 gap ("runtime token/log scans clean; no structured
redaction middleware"). Not a Gate; Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## What changed

`services/security/log_redaction.py` installs a logging record factory that
redacts every record before any handler formats it. Previously only the Control
API installed it; the Payment Simulator, MCP refund server, Oracle service and
standalone Compose proxy logged through the default factory.

- Installed the factory at import in `services/payment_simulator/app.py`,
  `services/mcp_refund_server/app.py`, `services/oracle_service/app.py` and
  `services/proxy/main.py` (the API already installed it).
- Extended the redaction patterns to cover:
  - `asl_proxy_token=` (existing),
  - `asl_component_token=` query capabilities,
  - `ASL_*TOKEN=` environment-value dumps,
  - `Authorization: Bearer <token>` values (case-insensitive),
  - database URL passwords (existing).

The factory rewrites `record.msg` and every string in tuple/dict `record.args`,
so access-log formatting (`%s` placeholders) cannot bypass it.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/unit/test_log_redaction.py -q` | 8 passed (existing + component/env token, bearer token, and one source assertion per service) |
| Runtime import check (payment, MCP, Oracle, proxy) | `logging.getLogRecordFactory().__module__ == "services.security.log_redaction"`; a component-token record renders `asl_component_token=[redacted]` |
| `uv run ruff check .` / `ruff format --check .` | exit 0 (213 files) |
| `uv run mypy services tests packages` | exit 0 (116 files) |
| `pnpm lint` | exit 0 |
| `uv run pytest -q` | 464 passed, 5 warnings in 750.80 s |

**Disclosed intermediate failure.** The first full-suite run ended 463 passed
with one setup **error**: the integration fixture's TRUNCATE hit
`DeadlockDetected` against another session holding an AccessShareLock (shared
test database). The errored test passed alone in 20.44 s, and the suite re-ran
alone on the idle host: 464 passed in 750.80 s. No redaction or DB code is
involved in that deadlock.

## Limits

- Redaction is pattern-based and applied to log records, not to structured
  fields inside JSON payloads or to `repr()` of non-string arguments.
- It catches the token shapes the project uses (proxy/component/env/db/bearer);
  a new secret format must add a pattern.
- It does not replace a secret manager or log-access controls; the Gate 6
  runtime scans remain the second check.
