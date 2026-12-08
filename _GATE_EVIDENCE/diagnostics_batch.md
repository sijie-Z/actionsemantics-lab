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
  applies; loading a page also raises it by 100 so newly fetched events become
  visible.
- Merge logic lives in `apps/web/lib/timeline.ts` and is unit-tested.

### `control.runs.error_code`

- `RunStore.finalize_run` accepts an optional `error_code` and writes it in the
  same UPDATE as the terminal state/result. Reconciliation finalizes with no
  code, clearing any earlier one.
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
failed 4 of 455: the `test_llm_runner.py` and `test_worker_concurrent.py` fake
stores still had the old `finalize_run` signature and raised `TypeError` on the
new `error_code` keyword. The fakes were updated to accept and record the code,
the two LLM/worker tests now assert the recorded code, and the full suite was
re-run green (455 passed in 510.92 s). No product behavior changed in that fix.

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
