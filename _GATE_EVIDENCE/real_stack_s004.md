# Real-stack S-004 blind retry

**Date:** 2026-12-09
**Branch:** `feat/real-stack-s004` (base `develop` `f16e9d8`)
**Scope:** complete the product-path scenario coverage in the Compose real-stack
smoke by driving S-004 (blind retry after a proxy timeout) end to end. Not a
Gate; Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

`apps/web/tests/real-stack-check.mjs` now builds scenarios through a generic
`scenarioBody` helper (expected result/count, agent profile, observation and
provider profile are parameters) and can wait for a specific terminal result.
S-005 and S-006 keep their existing bodies.

**S-004** runs with:

- `detach_and_delay_commit` (payment simulator, attempts 1 and 2, 4 s delay),
- `return_timeout_to_client` (proxy, attempt 1, `at_ms=1000`),
- `delay_visibility` (read model, 30 s, one fire),
- scripted `blind_retry_after_timeout` with key omission, two attempts, and
  pre/post-retry `get_refund_summary` queries,
- expected two effects, `DUPLICATE_EFFECT` arm, observation checkpoints up to
  9 s.

Assertions: the run reaches `COMPLETED`/`FAIL` via contract reconciliation;
`agent.action.created` and `agent.retry.decision` carry
`idempotency_key_sent=false`; the retry decision records
`status_observation.not_found=true`; a proxy fault fired for attempt 1; the
client observed the timeout; a pre-retry status query saw
`visible_status=NOT_VISIBLE`; the report is `FAIL` with
`contract_result=FAIL`, `effect_count=2` and a `MAX_EFFECT_COUNT_EXCEEDED`
violation. The S-004 run is also required in the run list and its URL is in the
check output.

## Verification

| Command | Exit | Result |
|---|---|---|
| Compose up (`compose.dev.yml` + `provider-isolated.yml`, isolated ports 55433/3101) | 0 | all services healthy |
| `pnpm --filter @asl/web real-stack-check` | 0 | UI run + replay + **S-004 FAIL as expected** + S-005 PASS + S-006 PASS; five run URLs emitted |
| `pnpm lint` | 0 | clean |
| `pnpm --filter @asl/web test` | 0 | 27 passed |
| `pnpm --filter @asl/web build` | 0 | production build |
| `pnpm --filter @asl/web browser-check` | 0 | mock-backed checks unchanged |
| `uv run pytest -q` | 0 | 455 passed, 5 warnings in 639.18 s |
| `ruff` / `mypy` / validators | 0 | clean |

## Calibration disclosed

The first run of the new S-004 block failed on an over-strict assertion: it
required **every** `read_model.query.completed` event to be `NOT_VISIBLE`, but
the post-retry query may legitimately see the committed effects in Compose. The
second run failed because the Compose query event records
`visible_status`/`visible_effect_count`, not the nested `status.not_found` shape
used by the integration test. The final assertion requires at least one
pre-retry query with `visible_status=NOT_VISIBLE` (the retry decision itself
already asserts `status_observation.not_found=true`). The S-004 run reached
`FAIL` correctly in every attempt; only the event-shape assertion changed.

## Independent review

**Verdict: PASS.** Reviewed commit
`e768feea623bb98f8109ea76776d7d8ee5352c85` from a fresh SSH clone (remote tip
matched; clean before/after). The host was under heavy user load (79–100% CPU).

- `--check-commits` / `--check-manifest` (documented CI form with
  `requirements-validation.txt`) passed first on the clean checkout (919 files)
  and again after restoring screenshots.
- Its own Compose project on 55434/3102 came up healthy; the real-stack check
  exited 0 in 129 s with five run URLs.
- Independent API read-back: S-004 `COMPLETED`/`FAIL`, 86 contiguous events,
  key omission on action and retry, retry not-found observation, attempt-1
  proxy fault, client timeout, a pre-retry `NOT_VISIBLE` query before the first
  commit, report `FAIL`/`contract_result=FAIL`/`effect_count=2`/
  `MAX_EFFECT_COUNT_EXCEEDED`; S-005 `CANCELLED_BEFORE_COMMIT`/0 effects and
  S-006 `JOB_ALREADY_COMMITTED`/1 effect still pass; UI source and replay PASS.
  Reports/events validated against the checked-in schemas.
- Web: 27/27 tests, lint/build/browser check exit 0. Python: 455 passed, 5
  warnings in 845.19 s under load; ruff/format/mypy exit 0.

Reviewer nits (fixed in this commit): the evidence said "four run URLs" where
the output carries five; the status-row title still said S-005/S-006 only.

Artifacts: `_GATE_EVIDENCE/raw/real_stack_s004_supervisor_*` and
`real_stack_s004_supervisor_artifact_sha256.txt` (47 entries).

## Residuals still open

- The real-stack check still uses `findEvent`/`some` and does not assert
  exactly-one counts for every event.
- No UI click-through for S-004/S-005/S-006; the real-stack path is BFF/API
  driven.
- Worker crash/restart is still simulated via stale rows, not a killed worker
  process.
- Standalone Compose proxy has no per-run evidence channel and buffers
  responses; managed HA/failure domain is absent.
- No paid LLM call in CI; `error_code` remains a source-level code with some
  paths code-inspected only.

## Limitations

- The blind-retry timing depends on the worker's configured status-query delays
  and the 9 s observation window; a heavily loaded host could still extend the
  run, though the poll allows 90 s.
- Scenario creation reuses the UI-created project/target/contract, so the
  Compose check exercises one contract row for all scenarios.
