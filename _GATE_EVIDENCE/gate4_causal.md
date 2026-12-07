# Gate 4 — Causal evidence

**Status:** PASS (independent supervisor reviewed).
**Reviewed commit:** `0e2b195a5e1d58f12f0b566a2cddcc835b025c74` — `fix(g4): persist weak-edge verdicts and close append-only gaps`.
**Review window (UTC):** 2026-12-07T06:16:12Z – 2026-12-07T06:26:05Z.
**Environment:** Windows 11, Python 3.12.8 (pytest 9.2.0), uv 0.12.13, PostgreSQL 17.6 portable at `127.0.0.1:55432` (disposable database `actionsemantics`, bootstrap user `asl_bootstrap`, trust auth), `mcp==2.3.0`.
**CI:** GitHub Actions run `47762043525` on the reviewed commit: 9/9 required checks passed (`lint`, `typecheck`, `test`, `integration`, `contract`, `compose`, `node`, `supply-chain`, `real-stack`). An earlier branch run at `f307b86` had 8/9: `supply-chain` failed because `secret_scan.py` flagged a test-only password variable; the variable was renamed and the scan now passes.

---

## 1. Reproduce

The integration fixtures drop and recreate the `control`, `business` and
`provider` schemas, so they may only target the disposable local cluster.
`ASL_RUN_DB_PROFILE` must be unset or `shared`.

```bash
uv run pytest tests/unit/test_gate4_report_weakest.py tests/unit/test_gate4_reconciliation.py tests/unit/test_gate7_otel_identity_report.py -q
uv run pytest tests/integration/test_gate4.py tests/integration/test_gate4_causal_evidence.py tests/integration/test_gate4_event_api.py -q
uv run pytest tests/integration/test_gate4_sdk_header_mismatch.py -q
uv run pytest tests/integration/test_gate5.py tests/integration/test_gate7_duplicate.py tests/integration/test_gate7_concurrent.py tests/integration/test_gate7_partial_commit.py tests/integration/test_run_verdicts.py tests/integration/test_worker_recovery.py tests/integration/test_component_evidence_ingest.py -q
uv run pytest -m "unit or protocol" -q
uv run ruff check .
uv run ruff format --check .
uv run mypy services tests packages
uv run python -I scripts/secret_scan.py
python -I scripts/validate_specs.py
python -I scripts/validate_specs.py --check-manifest
```

---

## 2. Independent supervisor review

An independent fresh-context reviewer worked in an isolated clone
(`--no-hardlinks`, detached checkout of
`0e2b195a5e1d58f12f0b566a2cddcc835b025c74`, `uv sync --frozen` in a
clone-local `.venv`), read-only on tracked files. The clone's tracked status
was empty before and after; the main checkout was also clean. Every command ran
once, sequentially; database tests were never concurrent; exit codes came from
`PIPESTATUS[0]`, not from `tee`. No command failed, was skipped, or was rerun.

| # | Command | Exit | Result |
|---|---|---|---|
| 1 | `uv sync --frozen` | 0 | 53 packages installed in 36.26s |
| 2 | `uv --version` | 0 | uv 0.12.13 |
| 3 | `git rev-parse HEAD`; `git status --short --untracked-files=no` | 0 | HEAD `0e2b195…`; tracked status empty |
| 4 | Unit Gate 4/OTel report tests | 0 | 13 passed in 2.48s |
| 5 | Gate 4 integration (including event API) | 0 | 10 passed in 16.64s |
| 6 | Real SDK HeaderMismatch integration | 0 | 1 passed in 3.90s |
| 7 | Gate 5/7, verdict, recovery and evidence regressions | 0 | 23 passed in 66.39s |
| 8 | `uv run pytest -m "unit or protocol" -q` | 0 | 203 passed, 233 deselected in 50.41s |
| 9 | `uv run ruff check .` | 0 | All checks passed |
| 10 | `uv run ruff format --check .` | 0 | 200 files already formatted |
| 11 | `uv run mypy services tests packages` | 0 | no issues in 111 source files |
| 12 | `uv run python -I scripts/secret_scan.py` | 0 | 549 tracked files, no high-confidence patterns |
| 13 | `python -I scripts/validate_specs.py` | 0 | all static specification checks passed |
| 14 | `python -I scripts/validate_specs.py --check-manifest` | 0 | manifest 548 files |
| 15 | `git status --short --untracked-files=no` after | 0 | tracked status empty; HEAD unchanged |

Pytest totals per command: 13, 10, 1, 23, 203 passed. The 13 unit tests in
command 4 are also selected by command 8, so the distinct count is 237 (203
unit/protocol + 10 Gate 4 integration + 1 SDK integration + 23 regression
integration). No failures, skips, xfails, or reruns.

DB probes after the commands (`asl_bootstrap`, read-only):

- `alembic_version` = `0010_events_no_truncate`; PostgreSQL 17.6.
- `control.run_events` non-internal triggers, exactly four:
  `trg_run_events_no_delete`, `trg_run_events_no_truncate`,
  `trg_run_events_no_update`, `trg_run_events_sequence`.
- The event table owner is `asl_bootstrap`, so the UPDATE/DELETE/TRUNCATE
  denials are trigger-driven, not privilege-driven; all four triggers are
  enabled (`tgenabled='O'`).

Supplementary probes: the pinned SDK was independently driven through the same
`x-mcp-header` mechanism (`sdk_wire_probe.txt`): `tools/call` 400/-32020 with no
`Mcp-Param-X-Currency`, `tools/list` 200, `tools/call` 200 with
`Mcp-Param-X-Currency: USD`, one handler invocation. The product fault compiler
rejected `sdk_header_mismatch_retry` as not executable in the product run path
(`sdk_fault_compiler_probe.txt`).

Artifact SHA-256 (committed bytes; copies under `_GATE_EVIDENCE/raw/` were
normalized from CRLF to LF, so some hashes differ from the reviewer's original
byte hashes recorded in `gate4_supervisor_original_sha256sums.txt`):

| Artifact | SHA-256 |
|---|---|
| `gate4_supervisor_report.txt` | `e12840f93b7044e3306aa8c0c7834f0f0c05bd95461ccef46e0f4bffa4d6e2f1` |
| `gate4_supervisor_exit_codes.txt` | `7ce0b246ebf9466a426774e9aa3abcfe888dd12a76b1d1d08501f0e46a2ec559` |
| `gate4_supervisor_original_sha256sums.txt` | `717559124fb1fd32aa0c1c305724dbe7534722b315cf4774e9ba6a01abf6abc4` |
| `gate4_supervisor_git_status_before.txt` | `c78cf0fb8dd5abd5c5515488724783d79b47c6495c40608b7bf88bc9f9cf46b9` |
| `gate4_supervisor_git_status_after.txt` | `c78cf0fb8dd5abd5c5515488724783d79b47c6495c40608b7bf88bc9f9cf46b9` |
| `gate4_supervisor_uv_version.txt` | `6212f188fd682f342d2a8b8ebfec807741678f0ac4f00875318e3666c64cd7d3` |
| `gate4_supervisor_uv_sync.txt` | `4bcee93a19b9d339dffcc4a942dbb1d045ad88ac4410eacd24b55490ad964b7e` |
| `gate4_supervisor_db_version.txt` | `f9f02fc400c02787827ceb3e46d33261b8549010c56c684619427b1131f5ca6b` |
| `gate4_supervisor_db_trigger_probe.txt` | `a4cc570e4dcc33d9e25eb99288a456581e700a08630724ab7c921564a9ac7503` |
| `gate4_supervisor_db_role_trigger_probe.txt` | `741921f30f3e0781b2e1e5cf8c8ca5b7612d9a4895551c6cad10ab695d1a41f8` |
| `gate4_supervisor_sdk_wire_probe.txt` | `5aec19dc78994965f32b517f0418e58eb74d13a044ee43d279bd41975557ef1e` |
| `gate4_supervisor_sdk_fault_compiler_probe.txt` | `6d6c7f28fa50390449a76477aac3ab0a793991c33a69ff37aa1ab33968d12804` |
| `gate4_supervisor_collect_unit_protocol.txt` | `f762d860cbfbb9aa623bc72316d4778d8b0e05ea00ef6bd04520eeffdf2eb78a` |
| `gate4_supervisor_01_uv_sync.txt` | `4bcee93a19b9d339dffcc4a942dbb1d045ad88ac4410eacd24b55490ad964b7e` |
| `gate4_supervisor_02_uv_version.txt` | `9d18ecc080c19784409e9015b0657e1d1a703ef84ec66bf3fc2c3bd3a852fb4f` |
| `gate4_supervisor_03_git_rev_parse_head.txt` | `c59da51bcc61bdb5434bdfc83d200137703a6d79119f9582655838db8ab91373` |
| `gate4_supervisor_04_pytest_unit_gate4.txt` | `72738229c10fe7eece9ab9ca3f16d3ab74be3b42fb2723db7ef9f3e739aec971` |
| `gate4_supervisor_05_pytest_integration_gate4.txt` | `9a38c3b35e34924e8d539c89380f3f40963dff7f7b5e1382d9d87c9b5771486e` |
| `gate4_supervisor_06_pytest_gate4_sdk_header_mismatch.txt` | `7019899366c7f674015cbde209b75f38c7f86d405dd952e63ea22d4b5f5de89a` |
| `gate4_supervisor_07_pytest_regression_integration.txt` | `ac5c63b19bc175928be064d09f2a25f467b5601a0ec4d0e0abe7cb3fb70fbace` |
| `gate4_supervisor_08_pytest_unit_protocol.txt` | `4c4d8adb7ea7082e0d461809bcbfbc9f9f7cd132f01dd5951027e8fdf387cc39` |
| `gate4_supervisor_09_ruff_check.txt` | `f2931df213da396d09ef3adbeaedc6c164700b0359a0b23341467549d1018940` |
| `gate4_supervisor_10_ruff_format_check.txt` | `a11b1d9ca3e2826d7d67380a4acf4d504c4dbdaef0d69e2b4c23ea20a5072b10` |
| `gate4_supervisor_11_mypy.txt` | `d3c831404a3bf085e5325ccf36879bb784a0768195cd7ee076b3776dc6ce2829` |
| `gate4_supervisor_12_secret_scan.txt` | `4bb8173cbabe9b3b5d1c6b6b86388cd7864e319de7cc757b14c4764c6863f1b9` |
| `gate4_supervisor_13_validate_specs.txt` | `8c7db4187c72e744de150bb203808a2e86f831ea0b0e91c03b6b5bfc6f11f379` |
| `gate4_supervisor_14_validate_specs_manifest.txt` | `b2e2da6c5f2cbb29acf6772594a91c35cbe544b552d35aaed50ef63ad3bd37a4` |
| `gate4_supervisor_15_git_status_after.txt` | `c59da51bcc61bdb5434bdfc83d200137703a6d79119f9582655838db8ab91373` |

---

## 3. Acceptance checklist

| Gate 4 item | Result | Evidence |
|---|---|---|
| Run, Logical Action, Attempt, MCP Request, Server Execution and Effect IDs persisted | PASS | `test_six_ids_retry_grouping_and_edge_labels` reads `control.runs`, one `control.logical_actions` row, two `control.attempts` (AGENT/TEST_DRIVER, parent link), two `control.mcp_requests` with distinct `jsonrpc_request_id`, two real `control.server_executions` referenced by `server.execution.accepted`, and the run-scoped `provider.refund_effects` row through the Oracle role. The effect row's `run_id` equals the run under test. |
| Request ID changes across retries without losing logical action grouping | PASS | Same test: one logical action, two attempts, two distinct JSON-RPC/request rows, attempt 2 parent = attempt 1. The worker creates a fresh JSON-RPC ID per attempt and links attempts under the same action. |
| Each causal edge has link_method + confidence | PASS | DB `NOT NULL` + CHECK; the test enumerates every event in the run. The server execution edges are EXPLICIT/HIGH with real execution IDs and both request IDs; the provider effect edge is CONTRACT/HIGH with the real effect ID. |
| Report-level labels use the weakest contributing edge | PASS | `tests/unit/test_gate4_report_weakest.py` (8 tests): state-model example, confidence aggregation, excluded pre-dispatch UNKNOWN baseline, HEURISTIC/LOW downgrade with EVIDENCE_INSUFFICIENT, authoritative edge keeps PASS, violation `evidence_event_ids`, agent claim ignored, and paging. `test_gate4_event_api.py::test_report_read_is_not_capped_at_the_http_page_limit` writes 1001 real events and reads all 1001. The downgrade is persisted by `tests/unit/test_gate4_reconciliation.py` (4 tests) and `test_run_verdicts.py::test_report_weakest_link_downgrade_is_persisted` through `custom.run.result_reconciled` and a new UNKNOWN verdict version; a definitive FAIL is never relaxed to UNKNOWN. |
| SDK v2.3.0 HeaderMismatch re-list/retry tagged CLIENT_SDK, first rejected call zero effect | PASS | `test_sdk_header_mismatch_retry_tagged_client_sdk`: pinned SDK, annotated `x-mcp-header` tool, observed wire `tools/call` 400/-32020 without Mcp-Param -> `tools/list` 200 -> `tools/call` 200 with Mcp-Param; handler invocations 0 at rejection and 1 after; Oracle 0 effects at rejection and 1 after; attempt 2 CLIENT_SDK with parent attempt 1; event EXPLICIT/HIGH. Scope: the retry happens inside the SDK, outside the proxy, so the integration test driver records the observed wire sequence through the normal store API; the product fault compiler explicitly rejects `sdk_header_mismatch_retry` as a product-path fault. No automatic SDK-internal detection is claimed. |
| trace_id optional observation metadata only | PASS | `tests/integration/test_gate7_otel_identity.py` (same trace does not merge actions; one action across different traces stays one) and `tests/unit/test_gate7_otel_identity_report.py` (report attempt_count uses attempt IDs, never merges/splits by trace, and emits no trace/span). `build_report` never reads trace/span. |
| Oracle evidence separate from Agent response | PASS | `test_agent_final_claim_is_not_business_truth`: `agent.final_claim=succeeded` with a NOT_DISPATCHED/zero-effect Oracle snapshot still yields PASS on Oracle evidence; `build_report` passes `agent_claim=None`, so no event or run result is evaluated as an Agent claim. |
| Append-only event API enforces monotonic sequence_no; events immutable | PASS | `tests/integration/test_gate4_event_api.py`: 8 concurrent appends yield 1..8 with unique indices and watermark 8; owner-role UPDATE, DELETE and TRUNCATE raise the append-only triggers; watermark-mismatched insert rejected; event routes expose only GET/POST. Migration `0010_events_no_truncate` on top of `0009_event_append_only`; the independent `pg_trigger` probe returned exactly `trg_run_events_no_delete`, `trg_run_events_no_truncate`, `trg_run_events_no_update`, `trg_run_events_sequence` at alembic `0010_events_no_truncate`. |

---

## 4. Implementation notes

- `services/api/reporting.py` aggregates `link_method`/`confidence` across the
  final Oracle snapshot, an authoritative baseline, and effect-bearing events.
  Diagnostic, fault, orchestration, agent-claim and visibility events never
  contribute; trace/span never participate. A weak edge downgrades a contract
  PASS to UNKNOWN while `metrics.contract_result` keeps the evaluator result.
- `services/api/repository.py::list_all_events` pages through the complete
  event history; the report no longer observes only the 1000-event HTTP page.
- `services/api/reconciliation.py` persists a report/projection disagreement as
  `custom.run.result_reconciled` plus a new append-only verdict version. The
  PASS->UNKNOWN weakest-link downgrade is persisted; UNKNOWN is never upgraded
  and FAIL is never relaxed.
- `database/migrations/versions/0010_events_no_truncate.py` adds the
  statement-level BEFORE TRUNCATE trigger that row triggers cannot provide.
- The SDK HeaderMismatch test drives the real pinned SDK and records the
  observed client-side retry as `CLIENT_SDK`; product code does not instrument
  SDK internals. `docs/03_architecture/agent_adapter_spec.md` now states the
  same boundary (documentation-only reconciliation in the evidence commit;
  reviewed code and tests are unchanged).

---

## 5. Limitations

- Local single-user MVP; the control database is not tamper-proof against a
  PostgreSQL superuser. The owner-role UPDATE/DELETE/TRUNCATE triggers are the
  immutability boundary.
- The SDK integration test asserts both `tools/call` statuses and the
  `tools/list` method presence, but not the `tools/list` HTTP status; the
  independent supervisor's supplementary SDK probe observed `tools/list` 200.
  That probe uses a minimal local MCP fixture and a stub tool result; the real
  Payment Simulator/effect path is covered by the integration test itself.
- SDK-internal retry attribution is observer/test-driver based because the
  retry happens inside the client library, outside the proxy.
- Report aggregation reads the full event history, so its cost grows with run
  size.
- Synthetic payment systems only; no production payment system was contacted.
