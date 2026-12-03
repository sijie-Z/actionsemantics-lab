# Fault-plan dry-run evidence — FR-029 / ASL-0301

**Branch:** `feature/fault-dry-run` (integration)
**Commit:** `d398ca4 feat(faults): add deterministic fault-plan dry-run`
**Date:** 2026-12-04

## What was added

- `POST /api/v1/fault-plans/dry-run` behind the existing bearer dependency.
- Validates the plan against `docs/04_api/fault-plan.schema.json` with
  `Draft202012Validator`; invalid plans, duplicate IDs and invalid `max_fires`
  return the stable `{code,message}` 422 response.
- Simulates the `DeterministicScheduler` over the canonical event sequence (or
  a caller-supplied `events` list) and returns:
  - `seed`, `fingerprint`;
  - `events` with matched faults (`id`, `type`, `at_ms`, `delay_ms`);
  - `fired` in first-fire order;
  - `unmatched` plan-order fault IDs.
- No target invocation, run creation, or database write.
- `/faults` UI page with default plan, seed, optional event list, fingerprint,
  fired/unmatched badges and event→fault table.
- BFF allowlist permits exactly `POST /fault-plans/dry-run`.
- OpenAPI paths and schemas for `/matrix` and `/fault-plans/dry-run`.

## Verification

```text
uv run pytest tests/integration/test_gate7_fault_dry_run.py tests/integration/test_gate7_matrix.py -q
13 passed in 5.40s

uv run pytest tests/integration/test_gate6_security.py::test_every_non_health_api_endpoint_requires_401 -q
1 passed in 1.21s

uv run ruff check .
All checks passed!

pnpm --filter @asl/web exec tsc --noEmit
exit 0

pnpm --filter @asl/web test
13 passed

pnpm lint
All matched files use Prettier code style!
```

GitHub Actions PR #18: 9/9 required checks green, including `real-stack` and
`Analyze (javascript-typescript)`.

## Limitations

- The dry run simulates event order only; `at_ms`/`delay_ms` are reported but not
  slept or executed.
- The default sequence is a successful refund lifecycle; faults triggered by
  events outside it are reported as `unmatched` unless the caller supplies the
  event list.
- No browser was driven against the `/faults` page yet; TypeScript/build and
  unit checks passed.
