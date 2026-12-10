# Replay sandbox helper unit tests

**Date:** 2026-12-10
**Branch:** `feat/sandbox-helper-tests` (base `develop`)
**Scope:** raise coverage of `services/sandbox/reset.py` (68% before this batch)
by testing its pure helpers. Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `tests/unit/test_sandbox_reset.py` (new, 8 tests):
  - `sandbox_identifiers` is deterministic and namespaced
    (`CASE/ORDER/PAY-REPLAY-<suffix>`), defaults `order_total_minor` to twice
    the amount and `captured_amount_minor` to the order total, and honours
    explicit totals.
  - Suffixes that are empty or contain non-alphanumeric characters are rejected;
    Unicode letters are accepted because the implementation uses
    `str.isalnum()` (documented behavior, not a test assumption).
  - `_sandbox_url` raises when `SANDBOX_DATABASE_URL` is missing and normalises
    the `postgresql+psycopg://` driver prefix.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/unit/test_sandbox_reset.py -q` | 8 passed in 0.30 s |
| `uv run pytest -q` | 541 passed, 5 warnings in 1017.97 s |
| ruff / format / mypy | exit 0 |

## Limits

- Only the pure helpers are unit-tested; the provisioning SQL paths in
  `ensure_sandbox_scope`/`provision_sandbox` remain covered by integration
  tests that provision replay sandboxes.
- Suffix validation accepts Unicode alphanumerics; callers currently generate
  hex suffixes.
