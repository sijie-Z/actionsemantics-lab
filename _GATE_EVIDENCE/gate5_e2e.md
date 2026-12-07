# Gate 5 — Product end-to-end evidence

**Gate 5 verified commit:** `e311e6889bf7537e7af8688f22d1061651cd227d` (`feat/gate5-e2e-closure`)
**Executor verification:** 2026-12-07 (local run; branch CI run `47775818296` passed 9/9)
**Independent supervisor re-run:** 2026-12-07T07:56:37Z–2026-12-07T08:06:29Z, isolated clone at the reviewed commit
**Environment:** PostgreSQL 17.6 at `127.0.0.1:55432`; Python 3.12.8; uv 0.12.13; Node 22.13.1;
pnpm 10.15.1; Next.js 16.5.0; Docker 29.1.3 for the executor real-stack run; Windows 11.

---

## 1. Reproduce

Supervisor commands, run sequentially from an isolated clone
(one log per command under `_GATE_EVIDENCE/raw/gate5_supervisor_*`):

```bash
uv sync --frozen
uv --version
git rev-parse HEAD; git status --short --untracked-files=no
uv run pytest tests/unit/test_replay_manifest.py tests/unit/test_replay_llm_restore.py -q
uv run pytest tests/integration/test_gate5.py -q
uv run pytest tests/integration/test_run_executor_faults.py -q
uv run pytest tests/integration/test_llm_api.py -q
uv run pytest -m "unit or protocol" -q
uv run ruff check .
uv run ruff format --check .
uv run mypy services tests packages
uv run python -I scripts/secret_scan.py
python -I scripts/validate_specs.py
python -I scripts/validate_specs.py --check-manifest
pnpm install --frozen-lockfile
pnpm lint
pnpm --filter @asl/web build
pnpm --filter @asl/web test
pnpm --filter @asl/web test:e2e
git status --short --untracked-files=no   # after
```

The executor's real-stack Playwright run used the Compose stack:

```bash
cp .env.example .env   # plus local-only publish-port/origin overrides
docker compose --env-file .env -f infra/compose.dev.yml \
  -f infra/compose.provider-isolated.yml up -d --build --wait
UI_BASE_URL=http://127.0.0.1:13001 pnpm --filter @asl/web real-stack-check
```

## 2. Independent supervisor re-run

All 21 recorded steps exited 0; no command failed or flaked. The database
Alembic head is `0010_events_no_truncate`. Tracked git status was empty before
and after in both the clone and the main checkout.

| Command | Result |
|---|---|
| replay/LLM-restore unit tests | 61 passed |
| Gate 5 integration | 2 passed |
| run-executor/faults integration | 35 passed |
| LLM API integration | 5 passed |
| `pytest -m "unit or protocol"` | 203 passed, 238 deselected |
| ruff check / format | 0 / 200 files formatted |
| mypy | 111 source files, no issues |
| secret scan | 578 tracked files, no high-confidence patterns |
| static validators + manifest | pass (577 files in the manifest) |
| `pnpm install` / lint / build / web unit / BFF e2e | 0 / 0 / 0 / 20 passed / 1 passed |

That is 306 recorded passing test executions across commands 4–8 (61 + 2 + 35
+ 5 + 203); 245 distinct tests because command 8 includes the replay unit tests.
The executor's own local run recorded 248 unit/protocol and 193 integration
tests passing, plus 20 web unit and 1 BFF e2e test.

Copied supervisor artifacts are normalized to LF; the SHA-256 values recorded
in `GATE_EVIDENCE.json` are over the committed bytes. The supervisor's
`REPORT.txt` hash is unchanged by normalization
(`c1edfba655a2d062ebd4cc51ac49c23e8114b95436fa998ffb7f0cde5f6043bf`).

## 3. Acceptance checklist

| Gate 5 item | Result | Evidence |
|---|---|---|
| User can create project/target/contract/scenario | PASS | `test_auth_health_docs_and_crud`: 201 creates, 409 same-version/different-content contract, 400 non-allowlisted target, scenario `initial_state` round-trip. The workspace UI and the real-stack browser run create all four. |
| User can start a scripted run through the Worker/Orchestrator | PASS | `POST /runs` returns 202; the Worker reaches `COMPLETED`/`PASS`; the run-scoped Oracle reports exactly 1 effect while an unrelated run scope is UNKNOWN/0. `test_run_events_timeline_report_and_list`; dispatch through `_run_job_in_worker_thread`. |
| UI shows run lifecycle and live/near-live events | PASS | The run page polls every 1500 ms while non-terminal and shows state/result; the real-stack browser check observes `provider.effect.committed` and the PASS badge without manual refresh. |
| Three-lane timeline shows Agent, MCP and Backend events | PASS | API lanes agent=1, mcp=2, backend=2 from real services; the run page renders the lanes; the real-stack check asserts three lanes, events in every lane, and `provider.effect.committed` in the backend lane. |
| Reliability report shows contract verdict and actual effect count | PASS | Report is validated against `docs/04_api/report.schema.json`: result PASS, `metrics.contract_result == "PASS"`, `oracle_verdict.final_effect_count == 1`; the UI shows Contract result and Final effects; the real-stack check asserts both rows. |
| Replay runs only in a fresh registered sandbox | PASS | Replay provisions `CASE-REPLAY-*`, `ORDER-REPLAY-*`, `PAY-REPLAY-*` through the INSERT-only sandbox role; replay PASSes and the original case keeps exactly 1 effect. A missing target or a target moved to `approved_staging` returns 403. |
| Normal-run snapshot sealed at creation and resealed after metadata; GET/replay reject a mismatch; manifest records the source seal | PASS | Creation seal asserted; a new integration test appends isolation metadata and proves the persisted seal covers it (GET verifies); GET returns 500 for a tampered or non-object snapshot; replay returns 409 for a tampered source; `replay_manifest.source.sealed` records true/false. |
| Replay restores source config and rejects drift; canonical SHA-256 manifest; API key only to the configured endpoint | PASS | Restore tests for initial state, expected contract, observation, seed and LLM model/sampling/pricing/budget; canonical manifest hashing and replay-snapshot sealing; 409 for stale scenario hash, configuration drift and LLM code-identity drift (new API/DB test); the recorded base URL must equal `ASL_LLM_BASE_URL`, and userinfo/query/fragment URLs are rejected. |
| HTML/JSON/JUnit artifacts export successfully | PASS | JSON is schema-valid; HTML carries CSP/nosniff/no-store; JUnit is a valid `testsuite`; the generated Pytest regression file is executed in a subprocess and passes; the UI exposes JSON, HTML, JUnit and Pytest links (the real-stack check asserts all four). |
| `GET /runs` exists and is used by the Run list view | PASS | API list test; the runs page fetches `/runs` through the BFF allowlist; the real-stack check opens `/runs` and finds both the source and replay run links. |
| `UNKNOWN` is never rendered as PASS | PASS | The contract evaluator cannot upgrade UNKNOWN; report/HTML/JUnit unit tests assert UNKNOWN is not PASS; a weak causal edge downgrades a contract PASS to UNKNOWN. The browser UNKNOWN fixture asserts the UNKNOWN badge and no PASS/FAIL/COMMITTED in the Oracle panel; its broken word-boundary regex was fixed and the check re-run. Supervisor note: that mock browser script was read, not re-executed; the executed evidence is the report/export unit tests. |

## 4. Real-stack evidence

The executor ran `pnpm --filter @asl/web real-stack-check` against a local
Compose stack (project `asl-g5`, provider-isolated overlay, UI on
`127.0.0.1:13001`). The run:

- logged in with the bootstrap token and created a project, a `docker_compose`
  target, the contract and a scenario through the UI;
- started a scripted run and observed `provider.effect.committed`, headline
  PASS, final effects 1, contract result PASS and the database isolation row;
- asserted three populated lanes with the committed provider effect in the
  backend lane;
- asserted the JSON/HTML/JUnit/Pytest export links;
- replayed through the UI and observed a second PASS with `replay_of_run_id`
  and restored component evidence;
- opened `/runs` and found both run links; the negative-auth path stayed on
  `/login`.

Screenshot: `_GATE_EVIDENCE/raw/gate5_real_stack.png`
(SHA-256 `7988866c5af48fa0aa283276a28ae6fe41cc3100fee6da6e805eba2dafea0f51`).
Branch CI run `47775818296` passed 9/9 required checks on the reviewed commit,
including the `real-stack` job that runs the same Playwright script against a
fresh Compose stack. The supervisor did not run Docker; item 11 rests on the
executor/CI evidence above, and the supervisor read the script and the CI job
definition.

## 5. Hardening in this closure

- `GET /api/v1/runs/{id}` fails closed (500) when `config_snapshot` is not a
  JSON object; previously a list/scalar snapshot was served unverified.
- Replay returns 409 instead of crashing when the restored
  `expected_effect_count_for_this_arm` is not an integer.
- New tests: non-object snapshot rejection; non-integer expected count;
  reseal-after-isolation; API-level LLM identity drift 409; replay target
  policy (missing target, `approved_staging`); replay sandbox
  case/order/payment identifiers; UI contract result and JSON link; real-stack
  lane/export/run-list assertions; the corrected UNKNOWN browser assertion.
- The mock UI screenshots were refreshed and the real-stack screenshot was
  recorded as a tracked evidence artifact.

## 6. Limitations / deferred

- The UI polls (1500 ms) rather than streaming; polling stops once a run is
  terminal, so late provider evidence needs a manual reload. The real-stack
  check polls the BFF directly for the replay report.
- The Worker is in-process; crash/restart recovery is exercised by Gate 6.
- The snapshot seal is unkeyed and self-describing: it detects edits, but a
  writer who can update `control.runs` can delete the seal. ADR-006 documents
  this; strict replay (`ASL_REQUIRE_SEALED_REPLAY=1`) is opt-in.
- Report and export read paths do not re-verify the seal; GET and replay are the
  verifying paths.
- No paid real-LLM call runs in CI; the LLM replay path is covered with a
  recording runner and mocked transport.
- The mock-API UI browser check is local/manual; CI browser evidence is the
  `real-stack` Playwright job against Compose.
- `psql` is absent on the supervisor host, so the DB probe used psycopg as the
  bootstrap role; the database is disposable and was reset by the integration
  fixture. The secret scan skips two pre-existing non-UTF-8 evidence files;
  Graphviz source checks are skipped because `dot` is unavailable.
- Synthetic payment systems only; no external or production targets.
- Executor and supervisor ran on the same Windows machine; the supervisor used
  an isolated clone. The reviewed commit was pushed and CI ran on it after the
  review; the supervisor did not independently verify that CI run instance.
