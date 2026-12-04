# Scenario fault/observation executor — audit blocker batch 1

**Branch:** `feature/run-executor-v2`
**Commit:** `cf2ab53 feat(executor): execute scenario faults and observation windows`
**Issue:** #33

## What changed

- Scenario `fault_plan`, `observation` and `protocol_profile` are passed through
  `POST /runs` and replay into the worker and persisted in `config_snapshot`.
- New `services/faults/product_plan.py` parses/validates the controlled subset:
  `drop_before_forward`, `return_timeout_to_client`,
  `drop_response_after_commit`, `detach_and_delay_commit`,
  `delay_visibility` plus existing attempt-plan faults.
- Unsupported types/combinations finalize `ERROR`/`UNKNOWN` with
  `custom.run.unsupported_fault_plan` instead of being ignored; API still
  rejects unknown types with 422.
- MCP `issue_refund` accepts test-only `commit_mode`, `commit_delay_ms`,
  `read_model_delay_ms` and returns a real `server_execution_id`.
- Worker:
  - `drop_before_forward` skips the MCP call and records a transparent
    `NOT_DISPATCHED` dispatch fence while retaining the underlying Oracle fields;
  - timeout/response-loss records fault + local-response-lost evidence and still
    evaluates the final Oracle delta;
  - detached commit/read-lag reaches the Payment Simulator and is observed by
    checkpoint polling until `final_deadline_ms`;
  - nonterminal outcomes at deadline become `UNKNOWN`, never PASS/FAIL;
  - `server.execution.accepted` carries the server-generated execution ID and
    attempt/request IDs.

## Verification

```text
uv run pytest -q
172 passed in 124.27s

uv run ruff check .
All checks passed!

uv run ruff format --check .
134 files already formatted

uv run mypy services tests
Success: no issues found in 72 source files
```

The new `tests/integration/test_run_executor_faults.py` covers drop/expected-zero,
detached late commit + read lag, short-deadline UNKNOWN, response loss,
server execution IDs, API 422 rejection and unsupported-combination ERROR/UNKNOWN.

## Remaining audit blockers

- Faults and response-loss events are still **worker-controlled simulations**, not
  Proxy-originated evidence. The event attributes say so (`execution_origin`).
- Oracle snapshots remain refund-case/order scoped; `run_id` is metadata only.
- Changed-payload retry is not implemented.
- Pytest export does not reproduce fault plans/observation windows and now
  explicitly rejects fault-plan scenarios.
- The exact S-004 multi-attempt blind-retry strategy is outside this controlled
  single-attempt subset.

No claim of full Proxy-originated evidence or run-scoped Oracle is made.
