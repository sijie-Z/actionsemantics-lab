# Wall-clock concurrent attempt evidence — FR-028 / ASL-0306

**Branch:** `feature/concurrent-attempts`
**Commit:** `10d18d4 feat(worker): execute duplicate attempts concurrently`
**Date:** 2026-12-04

## What was added

- `execute_scripted_refund(..., concurrent=True)`:
  - creates all attempts/requests and pre-call events in deterministic attempt
    order with parent links;
  - issues `issue_refund` via `asyncio.gather`, **one dedicated MCP Client per
    attempt**, so calls overlap in wall-clock time (no sleeps/barrier);
  - appends `server.downstream.accepted` events after gather in attempt order,
    not completion order;
  - on a per-attempt exception, records `custom.run.error` and finalizes
    `ERROR`/`UNKNOWN`; a partial call set never produces PASS/FAIL.
- `_duplicate_attempt_plan` maps:
  - `concurrent_attempt`, `concurrent_duplicate_requests` -> `concurrent=True`;
  - other duplicate/retry faults stay sequential.
- `concurrent` is persisted in `config_snapshot.attempt_plan`, passed through
  normal runs and replay, and recorded in provider/finalized event attributes.
- LLM runner passes the flag through.

## Verification

```text
uv run pytest tests/integration/test_gate7_concurrent.py -q
2 passed in 3.55s

uv run pytest tests/integration/test_gate7_duplicate.py -q
2 passed in 3.38s

uv run pytest -m integration -q
61 passed in 40.67s

uv run pytest -m "unit or protocol" -q
90 passed in 47.16s

uv run ruff check .
All checks passed!

uv run mypy services tests
Success: no issues found in 62 source files
```

A scratch probe independently observed two concurrent calls starting at
+0.0 ms/+79.0 ms and both ending at +204.0 ms (125 ms overlap) with distinct
effect IDs. The committed tests assert the structural concurrency contract and
the authoritative Oracle ledger; they do not depend on timing.

GitHub Actions PR #27: 9/9 required checks green, including `real-stack` and
`Analyze (javascript-typescript)`.

## Limitations

- `partial commit` (business/provider partial state crash) is still open; this
  iteration covers wall-clock concurrent duplicate attempts only.
- The test suite assumes exclusive use of the shared local `actionsemantics`
  database; parallel agent/test sessions can reset it mid-run.
- Wall-clock overlap is verified by a scratch probe, not by a timing assertion
  in CI (timing assertions would be flaky).
