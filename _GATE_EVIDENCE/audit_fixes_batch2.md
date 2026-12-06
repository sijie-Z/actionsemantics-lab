# Post-v0.1.0 audit fixes — batch 2

**Branch:** `fix/audit-batch2`
**Issue:** #33
**Date:** 2026-12-04

## Fixed

- `scripts/secret_scan.py` now detects project-specific secret assignments
  (`ASL_*TOKEN/SECRET`, `PAYMENT_IDEMPOTENCY_HMAC_SECRET`, `POSTGRES_PASSWORD`)
  and password-bearing PostgreSQL URLs, while allowing documented local
  placeholders/interpolations. It reports files skipped for size/non-UTF-8.
- Pytest export now rejects fault-plan scenarios with 422 instead of emitting a
  single-call test that cannot reproduce the scenario. Single-call no-fault
  export remains available and still provisions a fresh sandbox when configured.

## Verification

```text
uv run pytest -q
164 passed in 99.46s

uv run python scripts/secret_scan.py
Secret scan passed: 329 tracked files, no high-confidence patterns
```

The architectural blockers (fault/observation executor, component-originated
evidence, late commit/read-lag/changed payload, run-scoped Oracle/verdict) are
tracked in issue #33 and the blocker branch.
