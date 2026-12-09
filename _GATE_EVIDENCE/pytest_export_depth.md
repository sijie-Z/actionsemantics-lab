# Pytest export depth: replay endpoint and absolute contract/tool assertions

**Date:** 2026-12-09
**Branch:** `feat/pytest-export-depth` (base `develop` `680ac30`)
**Scope:** close the Pytest-export limits recorded in the PRD gap register:
the control-replay export created a fresh run from the scenario row instead of
replaying the persisted run, and the no-fault export ignored the contract's
absolute effect maximum and the tool response status. Not a Gate; Gates 0–7
remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

`services/api/export.py`:

- **Fault-plan export** now generates a test that calls
  `POST /api/v1/runs/{SOURCE_RUN_ID}/replay` and asserts the replay's
  `config_snapshot.replay_of_run_id` equals the exported source run, in addition
  to the terminal report result. Replaying restores the source seed, fault
  plan/attempt plan, observation window and sandbox, instead of creating a new
  run from the scenario row.
- **No-fault export** now also asserts:
  - the absolute contract maximum: `after_count <= MAX_EFFECTS`, where
    `MAX_EFFECTS` comes from `expected_contract.max_effects_per_action`;
  - the tool response status is one of `COMMITTED`/`ACCEPTED`/`IN_PROGRESS`
    (the call result payload is parsed rather than ignored);
  in addition to the existing delta/amount assertions and fresh-sandbox
  provisioning.

The generated tests stay standalone (stdlib/`psycopg`/`mcp` only) and the
fault-plan export still requires a reachable Control API/token by design.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/integration/test_gate5.py::test_run_events_timeline_report_and_list tests/integration/test_run_executor_faults.py::test_drop_before_forward_executes_from_scenario_fault_plan -q` | 2 passed in 50.65 s (the gate5 test executes the generated no-fault export) |
| Generated source assertions | fault-plan source contains `SOURCE_RUN_ID`, `/replay`, `replay_of_run_id` and compiles; no-fault source contains `MAX_EFFECTS` and the tool-status assertion |
| `ruff` / `format` / `mypy` | exit 0 (116 files) |
| `pnpm lint` | exit 0 |
| `uv run pytest -q` | 468 passed, 4 warnings in 1031.46 s (exclusive rerun) |

**Disclosed intermediate suite failure.** The first full-suite run ended 466
passed, one setup **error** and one failure: the fixture's TRUNCATE hit a
`DeadlockDetected` against a leftover background timer thread, and a
replay-of-replay run stayed `RUNNING` past `_wait_run`'s 20 s default under the
long suite. Both tests pass alone. This batch hardens the fixture with a
bounded TRUNCATE retry and widens `_wait_run`'s default to 60 s; the exclusive
rerun is recorded in the verification table.

## Independent review

**Verdict: PASS** at `16a807d6dfcb8c213888511d4f296a8b0c7fe612` from a fresh
SSH clone (remote tip matched; clean before/after). The reviewer inspected the
generated fault-plan source (replay endpoint, `SOURCE_RUN_ID`, 202 poll,
`replay_of_run_id`, report result) and the no-fault source (`MAX_EFFECTS` from
the contract, tool-status parse, absolute-count assertion), rendered both
independently (11/11 marker checks; synthetic max 3 emitted correctly), ran the
two targeted integration tests (2 passed; gate5 executes the generated export),
validators manifest-first (1044 files), ruff/format/mypy, pnpm lint/web
tests/build, and an exclusive full suite: **468 passed, 5 warnings in
1169.95 s**.

Limits it confirmed: the fault-plan replay export is not executed end-to-end
(it needs a live Control API/token) and was verified by endpoint code,
markers and compilation; the no-fault export remains target-only and the
status set accepts queued states. Its web e2e first attempt failed because a
parallel build removed `.next` — self-induced, rerun passed. The reviewer's
clone was unaffected by this session switchting the main checkout branches.

Artifacts: 21 files under `_GATE_EVIDENCE/raw/export_supervisor_*` plus
`export_supervisor_artifact_sha256.txt` (LF-normalized copies).

## Limits

- The fault-plan replay test still needs a running Control API and bearer token
  (inherent to replay); it is not a target-only script.
- The no-fault export remains target-only and cannot reproduce proxy faults or
  observation windows; that is why fault-plan runs export the replay test.
- The tool-status assertion accepts queued states (`ACCEPTED`/`IN_PROGRESS`) as
  well as `COMMITTED`, because detached commit modes may return before commit.
- The export embeds the absolute effect maximum but not the full contract
  invariant set; the Control-API replay report remains the authoritative
  evaluator.
