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

The new assertions mirror the core evidence of the host integration tests
(`tests/integration/test_batch4_scenarios.py`), now against the Compose
topology (two PostgreSQL instances, separate MCP/Payment/Oracle containers,
component evidence enabled). The Compose check uses `findEvent` and does not
assert exactly-one counts for every event, unlike some stricter integration
assertions.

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

## Independent review

**Verdict: PASS.** Reviewed commit `8857aa61182ecedbd9ca4fc9f29e485bc2a8ab94`
from a fresh SSH clone (remote tip matched), window
2026-12-08T12:48:11Z–13:08:39Z UTC. The host was heavily loaded during pytest
(71–100% CPU, ~0.2 GB free RAM); the suite ran once, sequentially, without
retries.

| Check | Result |
|---|---|
| `--check-commits` / `--check-manifest` on the clean checkout (first) | exit 0; 900 files, 8 gates |
| Compose up on 55434/3102 (own project) | exit 0; all services healthy; migrate jobs exit 0 |
| `real-stack-check` | exit 0 in 33 s; UI run + replay + S-005 + S-006 all PASS |
| `pnpm lint` / web tests / build / browser check | exit 0; 27 passed |
| `uv run pytest -q` | **455 passed**, 5 warnings in 737.90 s |
| ruff / format / mypy | exit 0 |
| Manifest re-check after restoring screenshots | exit 0; 900 files; clone clean |

The reviewer queried the API inside the stack after the run: four runs, all
`COMPLETED`/`PASS`, one project and three scenarios, and both new runs listed
under the UI-created project. It re-read the S-005/S-006 event sequences
(trigger, `response_mode=request_scoped_sse`, `post_commit`,
`provider_cancel_status`, `cancellation_is_not_rollback`, matching
`provider_operation_id`, provider cancel/commit, report effect counts 0/1,
CONTRACT/HIGH links) and checked the BFF CSRF/allowlist, the batch4 body
parity, MCP cancel attributes, run-scoped Oracle filtering and PASS gating in
source. It restored the screenshots its browser check rewrote and re-verified
the manifest.

Accepted limitations: the check does not assert exactly-one event counts; the
committed screenshot is from the executor run (confirmed as a genuine PASS
artifact, not image-diffed); no GitHub Actions run was observed by the
reviewer (CI executes the same command); `ui-dashboard.png` /
`ui-run-paged.png` churn is manifest-consistent and behavior-free.

Artifacts: `_GATE_EVIDENCE/raw/real_stack_sse_supervisor_*.txt|json` and
`real_stack_sse_supervisor_artifact_sha256.txt`.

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
