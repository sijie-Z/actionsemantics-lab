# Reliability Matrix evidence — FR-072 / ASL-0703

**Branch:** `feature/reliability-matrix`
**Commit:** `acc405a feat(matrix): add reliability matrix and profile comparison`
**Date:** 2026-12-03

## What was added

- `Repository.reliability_matrix(project_id=None)` joins `control.runs` with
  `control.scenarios` and `control.effect_contracts`.
- Cell dimensions: `protocol_profile`, `agent_adapter`, contract `id` + `version`,
  and a deterministic fault-type signature (sorted, de-duplicated `type` values
  joined with `+`, or `none`).
- Counts per cell: `total`, `pass`, `fail`, `unknown`, `error`, `other`.
  `other` covers NULL results and non-verdict states such as `CANCELLED`; nothing
  is coerced into PASS/FAIL.
- `GET /api/v1/matrix?project_id=...` behind the existing bearer dependency
  returns `{"rows": [...], "total_runs": N}`.
- New `/matrix` UI page with a nav link, explicit warning that this is a
  deterministic run matrix rather than a statistical benchmark.
- BFF allowlist permits only `GET /matrix`; the 401 endpoint matrix now includes
  the new route.

## Verification

```text
uv run pytest tests/integration/test_gate7_matrix.py -q
2 passed in 2.64s

uv run pytest tests/integration/test_gate6_security.py::test_every_non_health_api_endpoint_requires_401 -q
1 passed in 1.11s

pnpm --filter @asl/web exec tsc --noEmit
exit 0

pnpm --filter @asl/web test
12 passed

pnpm lint
All matched files use Prettier code style!
```

GitHub Actions PR #17: 9/9 required checks green, including `real-stack` and
`Analyze (javascript-typescript)`.

## Limitations

- The fault signature records only the set of fault types. Parameters, ordering,
  and repeated occurrences of the same type are not part of the cell key.
- Counts come from `control.runs.result`; non-verdict outcomes are counted as
  `other`, not inferred from run state.
- The UI currently shows all runs; the API supports `project_id` and the
  integration test covers filtered and unfiltered queries.
- No per-cell `run_ids` are returned, keeping the payload compact.

> Updated 2026-12-09: the reliability matrix gained idempotency and reconciliation policy dimensions and fault-parameter/max_fires descriptors; see `_GATE_EVIDENCE/matrix_dimensions.md`. This file remains the historical record of the original matrix work.
