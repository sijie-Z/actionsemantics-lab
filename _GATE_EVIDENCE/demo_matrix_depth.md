# Demo datasets + matrix dimensions

**Branch:** `feature/demo-datasets`
**Issue:** #33 (M9 / matrix depth)

## Demo

- `/demo` is now a dataset index; `/demo/[datasetId]` renders a selected frozen
  replay.
- Three synthetic datasets: duplicate-effect FAIL, single-effect PASS, and
  nonterminal IN_FLIGHT/UNKNOWN. The UNKNOWN page keeps UNKNOWN and never
  promotes it to PASS/FAIL.
- The index shows result/protocol/seed/description; the detail page preserves
  lane/source mapping and raw events.
- `demo-data.test.ts` checks all datasets for run consistency, monotone
  sequences, known lanes, no secret-like keys and no HTTP URLs.

## Matrix

- Matrix rows now include `model_provider`, `model_name` and
  `target_environment` in addition to protocol, adapter, contract and fault
  signature. The UI exposes Model and Environment columns; OpenAPI is updated.
- Existing PASS/FAIL/UNKNOWN/ERROR/other separation is unchanged.

## Verification

```text
uv run pytest tests/integration/test_gate7_matrix.py -q
2 passed

pnpm --filter @asl/web test
exit 0 (3 demo datasets)

pnpm --filter @asl/web exec tsc --noEmit
exit 0

pnpm --filter @asl/web build
exit 0
```
