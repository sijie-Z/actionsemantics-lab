# Run diagnostics — timeline cursor pagination and `runs.error_code`

**Date:** 2026-12-08
**Branch:** `feat/run-diagnostics-timeline` (base `develop` `1ae166e`)
**Scope:** two residuals from issue #33 / the PRD gap register: the 1000-row
timeline cap with no server pagination, and `control.runs.error_code` being
displayed but never populated. Not a Gate; Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## What changed

### Timeline cursor pagination

- `GET /api/v1/runs/{run_id}/timeline` accepts `after_sequence` and `limit`
  (1–5000, default 1000), the same paging contract as `/events`. The response
  adds `after_sequence`, `limit`, `has_more` and `next_after_sequence`; the
  lane partition is unchanged. `has_more` is exact for limits below 5000 by
  fetching one extra row; at the 5000 ceiling a full page reports no further
  page.
- The run detail page keeps a cursor and shows **Load more events from server**
  when the API reports `has_more`. A page is merged into the existing lanes and
  raw event list by `event_id` (deduplicated), the cursor advances, and the
  button disappears on the final page. The existing per-lane render cap still
  applies; loading a page also raises it by 100, which makes the new page
  visible when a lane held fewer than cap−100 events.
- `docs/04_api/openapi.yaml` now documents the timeline query parameters and the
  four response fields, and `docs/04_api/api_contract_notes.md` states that the
  timeline uses the same global sequence cursor as `/events`.
- Merge logic lives in `apps/web/lib/timeline.ts` and is unit-tested.

### `control.runs.error_code`

- `RunStore.finalize_run` accepts an optional `error_code` and writes it in the
  same UPDATE as the terminal state/result. Reconciliation passes no code, so
  its UPDATE would write NULL; in practice reconciliation only finalizes
  COMPLETED projections, so it does not clear an ERROR run's code.
- Stable codes are recorded on the failure paths:

  | Path | Code |
  |---|---|
  | Unsupported fault plan at execution | `UNSUPPORTED_FAULT_PLAN` |
  | All concurrent attempts failed | `CONCURRENT_ATTEMPT_FAILED` |
  | Worker transport exception | `WORKER_TRANSPORT_ERROR` |
  | SSE close not executed | `SSE_CLOSE_NOT_EXECUTED` |
  | Crash after backend success before response record | `CRASH_AFTER_BACKEND_SUCCESS` |
  | Run database creation failure (create or replay) | `RUN_DB_ISOLATION_UNAVAILABLE` |
  | Component evidence channel failure (create or replay) | `COMPONENT_EVIDENCE_UNAVAILABLE` |
  | Run max-duration timeout | `RUN_TIMEOUT` |
  | Unhandled worker exception | `WORKER_ERROR` |
  | Startup recovery of an orphaned run | `WORKER_LOST` |
  | LLM preflight/model error | the adapter's own code, only when the run state is `ERROR` |

- Cancellation is not an error and leaves `error_code` null. The run detail page
  already rendered this column; it now shows a real value.

## Verification

| Command | Exit | Result |
|---|---|---|
| Focused integration tests (timeline pagination, recovery, crash, component evidence) | 0 | 8 passed in 35.27 s |
| `pnpm lint` | 0 | Prettier + ESLint clean |
| `pnpm --filter @asl/web test` | 0 | 25 passed |
| `pnpm --filter @asl/web build` | 0 | production build |
| `pnpm --filter @asl/web browser-check` | 0 | includes the two-page timeline fixture: 1 lane event → click Load more → 2 events, button disappears |
| `uv run pytest -q` | 0 | 455 passed, 5 warnings in 510.92 s |
| `ruff check` / `ruff format --check` | 0 | clean |
| `mypy services tests packages` | 0 | no issues |

The browser check's paginated run (`eeeeeeee-…`) is served by the mock Control
API with a first page (`has_more=true`, one Agent event) and a second page (one
Backend `provider.effect.committed` event, `has_more=false`), so the UI wiring
is exercised end to end rather than only in unit tests.

**Disclosed intermediate failure.** The first full-suite run on this branch
failed 4 of 455: three `test_llm_runner.py` tests and one
`test_worker_concurrent.py` test hit strict fake stores that still had the old
`finalize_run` signature and raised `TypeError` on the new `error_code` keyword.
(There are two such strict fakes; the third fake in the suite already accepts
`**kwargs`. The commit message's "four test fakes" wording is inaccurate — it
was four tests across two fakes.) The fakes were updated to accept and record
the code, the tests now assert the recorded code, and the full suite was re-run
green (455 passed in 510.92 s). No product behavior changed in that fix.

## Independent review

**Verdict: PASS.** Reviewed commit `9abb085972658ea718e16e2bc25bd814d9aacaec`
from a fresh SSH clone that confirmed the remote tip; window
2026-12-07T03:52:17Z–04:08:44Z UTC; ~936 MB free RAM at start. The clone stayed
clean and no tracked file was modified.

| Check | Result |
|---|---|
| Focused pytest set | 8 passed in 26.55 s |
| `pnpm lint` / web tests / build | exit 0; 25 passed |
| Browser check | exit 0; paged flow 1 → 2 events, button disappears |
| Full suite `uv run pytest -q` | **455 passed**, 5 warnings, 541.43 s |
| ruff / format / mypy | exit 0 |
| validate_specs `--check-commits` / `--check-manifest` | exit 0; 785 files |

The reviewer independently verified the `limit + 1` paging math, the unchanged
lane partition, the UI merge/dedupe and button behavior, the `error_code`
writes (including null cancellation and recovery `WORKER_LOST`), that no
assertion was weakened, and the evidence counts. Findings and dispositions:

- **OpenAPI/contract notes were not updated** for the new timeline fields —
  fixed in this addendum (`docs/04_api/openapi.yaml`,
  `docs/04_api/api_contract_notes.md`). Code unchanged.
- `docs/IMPLEMENTATION_STATUS.md` still described pagination/`error_code` as
  open in the previous audit row — that row now says it is superseded.
- The commit message says "four test fakes"; it was four tests across two
  strict fakes (corrected here; the pushed commit message is unchanged).
- Six error codes (`UNSUPPORTED_FAULT_PLAN`, `WORKER_TRANSPORT_ERROR`,
  `SSE_CLOSE_NOT_EXECUTED`, `RUN_DB_ISOLATION_UNAVAILABLE`, `RUN_TIMEOUT`,
  `WORKER_ERROR`) are code-inspected only; four paths plus `WORKER_LOST` have
  direct assertions. Cancellation-null has no dedicated assertion.
- Narrow, undocumented race: while a run is non-terminal, the 1.5 s auto-refresh
  reloads the first page; a load-more in flight can merge a later page onto the
  reset page and skip a middle page. Listed under Limitations.

Artifacts: `_GATE_EVIDENCE/raw/diagnostics_supervisor_00_env.txt` through
`diagnostics_supervisor_17_final_state.txt` and
`diagnostics_supervisor_artifact_sha256.txt` (LF-normalized copies).

## Residuals still open

- Per-route titles, route announcer, skip link, full keyboard/a11y pass, theme
  contrast and stacked-table layouts.
- Workspace probe/create requests can still race a project switch.
- Standalone Compose proxy has no per-run evidence channel and buffers
  responses; managed HA/failure domain is absent.
- No paid LLM call in CI; the real-stack smoke does not drive S-005/S-006 SSE
  close scenarios end to end.
- `error_code` is a stable source-level code, not a full user-facing error
  taxonomy; no UI mapping or help text exists yet.

## Limitations

- The `has_more` probe fetches `limit + 1`, but `Repository.list_events` clamps
  to 5000, so a full 5000-row page cannot report `has_more=true`. The UI uses
  1000, well below the ceiling.
- Loading more pages grows the client-side event list; the render cap still
  bounds DOM nodes per lane.
- The browser check runs against the mock Control API; the `real-stack` job
  remains the live-topology gate.
- While a run is non-terminal, the 1.5 s auto-refresh reloads the first timeline
  page; a load-more request in flight can merge a later page onto that reset
  page and skip a middle page. This narrow race has no test.
- Several error codes are covered by code inspection only (see the review
  findings); cancellation-null and practical reconciliation clearing have no
  dedicated assertions.
