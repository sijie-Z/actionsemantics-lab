# Fault-type vocabulary drift guard

**Date:** 2026-12-10
**Branch:** `feat/fault-vocabulary-guard` (base `develop`)
**Scope:** prevent a scenario from validating against the fault-plan schema but
then being rejected by the compiler (or vice versa). Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `tests/unit/test_fault_vocabulary.py` (new): parses the
  `fault-plan.schema.json` `$defs.fault.type` enum and the compiler's
  `SCHEMA_FAULT_TYPES` constant (via AST, handling the `frozenset(...)` call)
  and asserts the two sets are identical. Today both contain 19 types; the
  assertion reports `schema_only` / `compiler_only` differences.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/unit/test_fault_vocabulary.py -q` | 1 passed |
| ruff / format / mypy | exit 0 |
| Current vocabulary | 19 schema types = 19 compiler types |

## Limits

- Only the schema's top-level fault-type enum is compared; per-type parameter
  schemas, triggers and layer combinations remain enforced by the compiler's
  capability matrix and its own tests.
- Adding a fault type now requires updating both the schema and the compiler
  constant in the same change, which is the intended contract.
