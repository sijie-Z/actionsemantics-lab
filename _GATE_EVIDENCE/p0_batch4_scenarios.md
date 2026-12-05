# P0 Batch 4 — S-004 / S-005 / S-006 product paths

**Date:** 2026-12-05
**Status:** Executor evidence recorded. Product-path integration tests pass;
real-stack end-to-end coverage of the SSE-close scenarios remains open.
**Scope:** S-004 detached late commit + two-attempt blind retry; S-005 modern
SSE close before commit; S-006 modern SSE close after commit (not a rollback).

## 1. What is implemented

### Fault compiler and API

- `services/faults/compiler.py` accepts `strategy` and `requested_attempts`.
  `blind_retry_after_timeout` requests exactly two attempts and is the only
  strategy that permits the S-004 combination: one proxy
  `return_timeout_to_client` targeting attempt 1 plus the
  `detach_and_delay_commit`/`delay_visibility` worker faults. The strategy is
  rejected without that timeout fault or unless it requests exactly two
  attempts, and a successful response ends the action (no second call without
  an observed timeout). `close_client_sse` requires a single attempt, must be
  the only fault in the run, and is limited to the modern MCP profile; its
  `at_ms` is bounded to 29000 ms so the server's 30s hold cap cannot outlast the
  close. Dry-run previews the S-004 combination when given the Agent strategy.
- `close_client_sse` is executable on the worker route with required layer
  `test_driver` and triggers `server.downstream.accepted` /
  `provider.effect.committed`.
- `POST /api/v1/scenarios` reads the Agent strategy and provider profile. It
  validates `max_attempts`, `status_tool`, `retry_key_mode` and the status timing
  values, compiles with the requested attempts, and records the strategy,
  provider profile and component-evidence requirement in the run config.
  Dry-run accepts an optional `agent_profile` so a preview matches the run.
- Close runs force the component evidence channel even when
  `ASL_COMPONENT_EVIDENCE` is off. The server's cancellation observation must
  carry a non-null `provider_cancel_status` and a boolean `post_commit`; for a
  committed-trigger close, `post_commit` must be true. Otherwise the run cannot
  become PASS/FAIL.

### Proxy

- `services/proxy/app.py` counts `issue_refund` tool calls and honours
  `params.attempt_no` / `params.attempt_numbers`; proxy events carry
  `attempt_no`. A timeout on attempt 1 detaches only that attempt, keeps the
  upstream request draining, and leaves the run-scoped proxy usable for the
  status queries and attempt 2. Timeout/drop faults fire only on a 2xx upstream
  response; the proxy treats that as the trigger and does not parse the body or
  wait for the producer event.

### Worker (`services/worker/runner.py`)

- `blind_retry_after_timeout`:
  - treats the attempt-1 proxy timeout as one attempt observation, records a
    `client.timeout.observed` event bound to that attempt, and continues;
  - waits `status_query_after_timeout_ms`, queries the configured status tool,
    and records the request row plus `read_model.query.completed` (eventual
    summary) or `custom.status.query.completed` (authoritative status);
  - retries only when the eventual summary is `NOT_VISIBLE`. A visible or
    authoritative pending status suppresses the retry;
  - honours `retry_key_mode=omit` (the provider key is absent from both calls),
    `stable` and `new_per_attempt`;
  - records `agent.retry.decision` with the status observation and whether a key
    was sent;
  - waits `post_retry_status_query_after_ms` and records the second summary
    query before the final observation window.
- `close_client_sse`:
  - calls `issue_refund` with a real progress callback (the SDK then sends a
    progress token and the modern transport commits a request-scoped SSE
    response);
  - waits for the declared progress event (`accepted` or `committed`), sleeps
    `at_ms`, cancels the call task to close the stream, and records
    `custom.client.sse.closed` and the fault-ledger fire;
  - passes test-only holds so the reference server keeps the SSE response open
    long enough to close it;
  - waits for the server's `server.execution.cancel_observed` and a provider
    terminal event. Missing producer evidence is recorded as
    `custom.evidence.producer_missing`; a missing or indeterminate cancellation
    observation (null provider status or `post_commit`, or a committed-trigger
    close without `post_commit=true`) forces the verdict to UNKNOWN
    (`custom.cancellation.evidence_missing`).
  - records the actual number of attempts in `run.finalized`; the planned
    two-attempt count is a separate `planned_attempt_count` attribute.
- Provider final evidence now includes
  `provider.job.cancelled_before_commit`.

### Reference MCP server (`services/mcp_refund_server/app.py`)

- `issue_refund` accepts `Context`, reports `accepted`/`committed` progress and
  optional test-only holds.
- On handler cancellation it synchronously cancels the durable provider job
  (bounded 2s call), then records `server.execution.cancel_observed` with
  `provider_operation_id`, `provider_cancel_status`, `post_commit` and
  `cancellation_is_not_rollback`. A committed job returns
  `JOB_ALREADY_COMMITTED`; it is never rolled back. A failed or timed-out cancel
  leaves the status and `post_commit` null; the worker treats that as
  indeterminate, not as proof of cancellation.
- `get_refund_status` emits `custom.status.query.completed` when given a
  component capability.

### Scenario data

- S-005's catalog entry now declares the detached durable job provider profile
  that makes a pre-commit cancellation window possible. The worker uses the
  scenario profile to set `commit_mode=detached` and a four-second fixture
  commit delay when no detach fault supplies one.

## 2. Evidence produced

Focused product-path and unit tests:

```text
uv run pytest tests/unit/test_fault_compiler.py \
  tests/unit/test_mcp_producer_evidence.py \
  tests/unit/test_worker_status.py \
  tests/integration/test_batch4_scenarios.py -v
61 passed
```

Full suite:

```text
uv run pytest -q
281 passed
```

S-004 (`test_s004_blind_retry_creates_two_detached_effects`):

- two attempts with parent link; neither attempt sends an idempotency key;
- proxy fault fired on attempt 1 and both the proxy and the worker client
  recorded the timeout;
- two status queries returned `NOT_VISIBLE`; the retry decision carries the
  status observation;
- Oracle checkpoints show 1 effect before the second commit and 2 effects after;
- provider jobs are both `COMMITTED`;
- the worker's own arm verdict is reconciled by the API to FAIL with
  `MAX_EFFECT_COUNT_EXCEEDED` (observed 2, max 1).

S-005 (`test_s005_sse_close_before_commit_cancels_the_provider_job`):

- one `custom.client.sse.closed` after `server.downstream.accepted`;
- one `server.execution.cancel_observed` with
  `provider_cancel_status=CANCELLED_BEFORE_COMMIT` and `post_commit=false`;
- one `provider.job.cancelled_before_commit`;
- provider job state `CANCELLED_BEFORE_COMMIT`;
- Oracle `CANCELLED_BEFORE_COMMIT`, effect count 0, confidence HIGH; run PASS.

S-006 (`test_s006_sse_close_after_commit_is_not_a_rollback`):

- one `custom.client.sse.closed` after `provider.effect.committed`;
- one `server.execution.cancel_observed` with
  `provider_cancel_status=JOB_ALREADY_COMMITTED`,
  `post_commit=true`, `cancellation_is_not_rollback=true`;
- one provider `provider.effect.committed`;
- Oracle `COMMITTED`, effect count 1; run PASS.

Static checks:

```text
uv run ruff check .                    All checks passed!
uv run ruff format --check .           180 files already formatted
uv run mypy services tests             Success: no issues found in 92 source files
python -I scripts/validate_specs.py    ALL STATIC SPECIFICATION CHECKS PASSED
pnpm lint                              Prettier + ESLint passed
pnpm --dir apps/web exec tsc --noEmit  passed
pnpm --dir apps/web test               20/20 passed
pnpm --dir apps/web build              production build passed
```

Raw outputs: `_GATE_EVIDENCE/raw/batch4_scenarios.txt`,
`_GATE_EVIDENCE/raw/batch4_pytest.txt`,
`_GATE_EVIDENCE/raw/batch4_ruff_check.txt`,
`_GATE_EVIDENCE/raw/batch4_ruff_format.txt`,
`_GATE_EVIDENCE/raw/batch4_mypy.txt`,
`_GATE_EVIDENCE/raw/batch4_validate_specs.txt`.

## 3. Honest limits

- The product-path tests run against the real PostgreSQL schema and the real
  in-process reference services, not a paid external provider. The real-stack
  Compose smoke does not yet drive the SSE-close or blind-retry scenarios.
- A client stream close is recorded as a client action. It is never treated as
  proof of cancellation; the server cancellation observation must determine a
  provider outcome (non-null status and `post_commit`) and the provider's
  durable terminal event is still awaited. A failed/timed-out provider cancel
  leads to UNKNOWN, not PASS.
- The proxy attempt counter is scoped to `issue_refund` calls. The proxy events
  carry `attempt_no`, but not the control `attempt_id`/`request_id` fields.
- The proxy treats a 2xx upstream response as the accepted trigger for timeout
  and drop faults; it does not parse the body or wait for the producer accepted
  event. The producer and Oracle evidence remain authoritative.
- Close runs are single-fault and limited to `mcp-http-2026-07-28`; the detached
  commit window comes from the provider profile. The server's hold is capped at
  30s and the compiler bounds the close `at_ms` to 29000 ms.
- The reference server's provider cancellation is a bounded synchronous call in
  the cancelled handler. It deliberately blocks that handler briefly (2s timeout
  maximum) so the cancellation result is observable instead of losing it to
  task cancellation.
- No exactly-once claim is made. S-004 demonstrates two committed effects; S-005
  demonstrates provider-side cancellation before commit; S-006 demonstrates that
  a close after commit does not undo the committed effect. Money remains integer
  minor units; Oracle credentials remain outside the Agent/Proxy path.
