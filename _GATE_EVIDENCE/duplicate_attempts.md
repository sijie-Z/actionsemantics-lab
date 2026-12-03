# Duplicate / concurrent attempt evidence — FR-026 / FR-028 / ASL-0306

**Branch:** `feature/duplicate-attempts` (integration)
**Commit:** `8a35e89 feat(worker): add duplicate and concurrent attempt scenarios`
**Date:** 2026-12-04

## What was added

- Scripted worker supports one logical action with multiple deterministic
  attempts:
  - attempt 1 origin `AGENT`; later attempts use `TEST_DRIVER` or
    `PROXY_FAULT` depending on the scenario fault type;
  - each attempt gets its own `attempt_id`, `attempt_no`, `request_id` and
    JSON-RPC request ID;
  - later attempts link to the previous attempt through `parent_attempt_id`.
- Idempotency-key policy:
  - `duplicate_logical_attempt_same_key`, `duplicate_delivery`,
    `concurrent_duplicate_requests` -> same key -> one provider effect -> PASS;
  - `concurrent_attempt`, `retry_with_new_idempotency_key` -> new key ->
    two provider effects -> FAIL.
- `create_run` records the derived `attempt_plan` in `config_snapshot` and
  replay derives the same plan.
- Report metrics add `attempt_count` and `duplicate_effect_count` (the latter
  only for multi-attempt logical actions).
- Oracle `confidence=UNKNOWN` now yields run result `UNKNOWN`, never PASS/FAIL.

## Verification

```text
uv run pytest tests/integration/test_gate7_duplicate.py -q
2 passed in 8.72s

uv run pytest -m integration -q
51 passed in 53.77s

uv run pytest -m "unit or protocol" -q
27 passed in 47.41s

uv run ruff check .
All checks passed!

uv run ruff format --check .
96 files already formatted
```

GitHub Actions PR #19: 9/9 required checks green, including `real-stack` and
`Analyze (javascript-typescript)`.

## Limitations

- Duplicate/concurrent attempts are sequential deterministic worker replay, not
  wall-clock concurrent network requests.
- Fault mapping caps duplicate scenarios at two attempts; a plan containing both
  same-key and new-key types chooses same-key.
- No proxy request-body rewrite is performed; the injection is explicit
  worker-level scenario behavior.
- Partial-commit crash / true concurrent write race remains open (FR-028
  PARTIAL).
