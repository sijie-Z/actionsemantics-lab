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

When a record carries arguments, the factory formats it first and redacts the
formatted string (the exact text a handler would emit), clearing the args. This
catches secrets assembled across arguments and prevents a template such as
`asl_component_token=%s` from losing its placeholder. Records without args are
redacted directly; a malformed template falls back to per-argument redaction.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/unit/test_log_redaction.py -q` | 11 passed (existing + component/env token, bearer token, split-across-args secrets, token templates with `%s`, and one source assertion per service) |
| Runtime import check (payment, MCP, Oracle, proxy) | `logging.getLogRecordFactory().__module__ == "services.security.log_redaction"`; a component-token record renders `asl_component_token=[redacted]` |
| `uv run ruff check .` / `ruff format --check .` | exit 0 (214 files) |
| `uv run mypy services tests packages` | exit 0 (116 files) |
| `pnpm lint` | exit 0 |
| `uv run pytest -q` | 467 passed, 5 warnings in 814.03 s; the reviewer's independent exclusive run passed 467 in 831.54 s |

**Concurrent-suite contamination and the reviewer FAIL.** One suite run hit a
shared-DB `DeadlockDetected` at setup (463 passed, one setup error); the test
passed alone and an idle-host rerun passed 464. The independent reviewer then
returned **FAIL** because *another* full suite (the matrix batch's) started on
the same database mid-run: 17 failed / 5 errors, all shared-DB lifecycle tests,
no redaction test — the same contamination pattern, not code-attributable. It
also found a real weakness: redacting the template before formatting could
consume a `%s` placeholder and miss secrets split across args. This commit
fixes that with format-first redaction and adds three template-shape tests; the
exclusive rerun is recorded in the verification table above. The reviewer then
**PASSed** the code and exclusive suite at `0408513` but flagged that this
evidence table and the status row still carried pre-fix numbers; both were
corrected, and the final docs verification at `8d6ba67` is **PASS**.


## Limits

- Redaction is pattern-based and applied to log records, not to structured
  fields inside JSON payloads. Records with args are formatted first, so
  non-string args are stringified and covered; arg-less non-string msgs and
  `exc_info`/`stack_info` are not traversed.
- It catches the token shapes the project uses (proxy/component/env/db/bearer);
  a new secret format must add a pattern.
- It does not replace a secret manager or log-access controls; the Gate 6
  runtime scans remain the second check.
