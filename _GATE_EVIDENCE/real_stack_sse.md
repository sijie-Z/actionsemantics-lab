# Real-stack SSE-close scenarios (S-005 / S-006)

**Date:** 2026-12-08
**Branch:** `feat/real-stack-sse` (base `develop` `035fe3b`)
**Scope:** close the documented real-stack test gap: the Compose smoke did not
drive the request-scoped SSE-close product scenarios end to end. Not a Gate;
Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

`apps/web/tests/real-stack-check.mjs` now creates and runs S-005 and S-006
through the real two-instance Compose topology, in addition to the existing
UI-run and replay path:

- Scenario creation and run start go through the session-authenticated BFF with
  the double-submit `x-asl-csrf` header. The scenarios reuse the project, target
  and contract created through the UI; the ids come from
  `GET /scenarios/{source_run.scenario_id}`.
- **S-005** (`close_client_sse`, trigger `server.downstream.accepted`,
  `at_ms=100`, expected effects 0, detached durable provider): asserts PASS,
  `custom.client.sse.closed` with the accepted trigger, an MCP
  `server.execution.cancel_observed` with `post_commit=false` and
  `CANCELLED_BEFORE_COMMIT`, a provider `provider.job.cancelled_before_commit`
  event, and a report with final effect count 0.
- **S-006** (`close_client_sse`, trigger `provider.effect.committed`, expected
  effects 1): asserts PASS, the committed trigger, an MCP cancel observation
  with `post_commit=true`, `cancellation_is_not_rollback=true` and
  `JOB_ALREADY_COMMITTED`, a provider `provider.effect.committed` event, and a
  report with final effect count 1.
- Both new runs must appear in the run list.

The new assertions mirror the host integration tests
(`tests/integration/test_batch4_scenarios.py`), now against the Compose
topology (two PostgreSQL instances, separate MCP/Payment/Oracle containers,
component evidence enabled).

## Verification

| Command | Exit | Result |
|---|---|---|
| Compose up (`compose.dev.yml` + `provider-isolated.yml`) | 0 | all services healthy; isolated publish ports 55433/3101 because host stacks own 55432/3000 |
| `pnpm --filter @asl/web real-stack-check` against the stack | 0 | UI run + replay PASS; S-005 and S-006 PASS with the asserted close/cancel/provider/report evidence; both new runs listed |
| `pnpm lint` | 0 | clean |
| `pnpm --filter @asl/web test` | 0 | 27 passed |
| `pnpm --filter @asl/web build` | 0 | production build |
| `pnpm --filter @asl/web browser-check` | 0 | mock-backed checks unchanged |
| `uv run pytest -q` | 0 | 455 passed, 5 warnings in 723.64 s |
| `ruff` / `mypy` / validators | 0 | clean |

## Residuals still open

- Worker crash/restart is still tested by simulated stale rows, not a killed
  real worker process.
- Standalone Compose proxy has no per-run evidence channel and buffers
  responses; managed HA/failure domain is absent.
- No paid LLM call in CI; blind-retry S-004 is not driven by the real-stack
  smoke (only the SSE-close pair is).
- `error_code` remains a source-level code; several paths are code-inspected.

## Limitations

- The real-stack check drives S-005/S-006 through the BFF/Control API, not by
  clicking through the UI for those scenarios; the UI path is still covered by
  the separate host browser check.
- Assertions check the event set and verdict, not wall-clock bounds or proxy
  p95 latency.
- The check creates runs against the shared compose database; it relies on the
  product's run-scoped Oracle/provider filtering and does not reset volumes
  between scenarios inside one run.
