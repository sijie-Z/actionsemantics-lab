# Gate 2 — Fault reproducibility evidence

**Status:** PASS (independent supervisor reviewed).
**Reviewed commit:** `33ef06b2143874694c99b1fcb7c478a27f16dd8f` — `feat(g2): expose fault timing and harden proxy/fault coverage`.
**Review window (UTC):** 2026-12-06T18:25:43Z – 2026-12-06T18:36:56Z.
**Environment:** Windows 11, Python 3.12.8, uv 0.12.13, PostgreSQL 17.6 portable at `127.0.0.1:55432` (disposable database `actionsemantics`, bootstrap user `asl_bootstrap`, trust auth), psycopg 3.3.9.
**Historical executor evidence:** `d56d66553662fcd4c079ba161154ebeca997ae87` (kept as `raw/gate2_pytest.txt`; superseded by the reviewed commit).

---

## 1. Reproduce

The integration fixtures drop and recreate the `control`, `business` and `provider`
schemas, so they may only target the disposable local cluster. `ASL_RUN_DB_PROFILE`
must be unset or `shared`.

```bash
uv run pytest tests/integration/test_gate2.py -v
uv run pytest tests/unit/test_fault_compiler.py -v
uv run pytest tests/integration/test_fault_execution_ledger.py -v
uv run pytest tests/integration/test_run_executor_faults.py -v
uv run pytest tests/integration/test_gate7_fault_dry_run.py -v
uv run pytest tests/integration/test_batch4_scenarios.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy services tests
python -I scripts/validate_specs.py
python -I scripts/validate_specs.py --check-manifest
```

---

## 2. Independent supervisor review

An independent fresh-context reviewer worked in an isolated clone
(`--no-hardlinks`, then `git checkout 33ef06b2143874694c99b1fcb7c478a27f16dd8f`,
`uv sync --frozen`), read-only on tracked files. `git rev-parse HEAD` equalled the
reviewed commit and `git status --porcelain` was empty before and after the run.
Every command was executed once, sequentially; database tests were never run
concurrently; exit codes were taken from `PIPESTATUS[0]`, not from `tee`.

| # | Command | Exit | Result |
|---|---|---|---|
| 1 | `uv run pytest tests/integration/test_gate2.py -v` | 0 | 22 passed, 4 warnings in 23.82s |
| 2 | `uv run pytest tests/unit/test_fault_compiler.py -v` | 0 | 45 passed in 0.41s |
| 3 | `uv run pytest tests/integration/test_fault_execution_ledger.py -v` | 0 | 3 passed, 4 warnings in 3.30s |
| 4 | `uv run pytest tests/integration/test_run_executor_faults.py -v` | 0 | 31 passed, 4 warnings in 275.10s |
| 5 | `uv run pytest tests/integration/test_gate7_fault_dry_run.py -v` | 0 | 14 passed, 4 warnings in 11.06s |
| 6 | `uv run pytest tests/integration/test_batch4_scenarios.py -v` | 0 | 4 passed, 4 warnings in 65.44s |
| 7 | `uv run ruff check .` | 0 | All checks passed |
| 8 | `uv run ruff format --check .` | 0 | 191 files already formatted |
| 9 | `uv run mypy services tests` | 0 | no issues in 98 source files |
| 10 | `python -I scripts/validate_specs.py` | 0 | all static specification checks passed |
| 11 | `python -I scripts/validate_specs.py --check-manifest` | 0 | all checks passed; manifest 499 files |

Total acceptance-relevant tests: 22 + 45 + 3 + 31 + 14 + 4 = **119 passed**, no
skips, no xfails, no rerun, no observed flake. The reviewer's verdict was PASS.

Artifact SHA-256 (committed bytes; raw copies under `_GATE_EVIDENCE/raw/`):

| Artifact | SHA-256 |
|---|---|
| `gate2_supervisor_report.txt` | `fc8c5796b6cf53a87da171318afe4aef9878c9d4cf8b823ea9d60dec2f3da38c` |
| `gate2_supervisor_exit_codes.txt` | `1648338a77e0587933d15bc8bc958979314932e7fd585ffc3f5a8a3dbf4e1258` |
| `gate2_supervisor_db_version.txt` | `7b9e3fb48a935d2be0649d36fe79a5314e87c3b76754c90f25abb531d78feff9` |
| `gate2_supervisor_git_status_before.txt` | `942cf2205774e02f7e05be6e8a70a485fd4fe7694405ddc4a76ff205124aea05` |
| `gate2_supervisor_git_status_after.txt` | `d6a7a772090d6b3b1e6dfca2b573f459342dd026c8b62c14face44f0f8fa67b0` |
| `gate2_supervisor_original_sha256sums.txt` | `1f3486359278a7f20006c0a89ce9bd799c5c7ad2364e8a2ea23226185403da2e` |
| `gate2_supervisor_uv_version.txt` | `28e904cd6388b81fa73cd84ecdfc45f25101012e7f9a547791d8d4329e427940` |
| `gate2_supervisor_uv_sync.txt` | `4e18c2fbaa60a2ce558f2938290a917a8a2d70a15a3b538536221dc0dad81a3f` |
| `gate2_supervisor_test_gate2.txt` | `028cd7a811b229c867917b0f782b52bff5f4f86bcca16b1f23315b355ed3e1a4` |
| `gate2_supervisor_test_fault_compiler.txt` | `fcd8f38638cd3ef4842ce65bd763d44b7ffe06f7bec04e7f28a432449786272d` |
| `gate2_supervisor_test_fault_execution_ledger.txt` | `d0f9a3f6b1bb80d2dca9e7d4a541178edc0caa22463208c7b8527aa5e0fa3487` |
| `gate2_supervisor_test_run_executor_faults.txt` | `f7bba59c93c9d52e459a9d3276a58ca90875d3e0e4c815b4705443b19ad739ab` |
| `gate2_supervisor_test_gate7_fault_dry_run.txt` | `e36640e6b824d3aa7230791852c984928f5cb224d210152da5e481b8cae99d8d` |
| `gate2_supervisor_test_batch4_scenarios.txt` | `cff0dad31451ad1706aeaf949757c7ba3bafd3afc835e1c95dbeed16b1b128c8` |
| `gate2_supervisor_ruff_check.txt` | `e1b427d97c37ddd4fe6ea28abe0e28ed5d95cc988b3069e210ffeddb25b73439` |
| `gate2_supervisor_ruff_format.txt` | `b33fcfb316b7e1ccf2eabebdc4c6975320aac895f06b29e5687d6980e06f2b66` |
| `gate2_supervisor_mypy.txt` | `4411cf0f09735c118cdbc4209872ed4d18952ab1d63dbd268ef2c11bef77a663` |
| `gate2_supervisor_validate_specs.txt` | `5ee6d311ad23e7b09181ca23f1888d9298b4e694b90883cbe4938a6abe60e41c` |
| `gate2_supervisor_manifest.txt` | `b35bac786ceefd78a430fdb4c6b20edbdc6463d9c1c05c366049d3aa158a3e74` |

Pack copies of Windows CRLF logs were normalized to LF, so several committed-byte
hashes differ from the reviewer's original `sha256sums.txt` (preserved as
`gate2_supervisor_original_sha256sums.txt`; the reviewer verified all 17 original
files with `sha256sum -c`, OK). All hashes above and in `GATE_EVIDENCE.json` are
of the committed bytes.

---

## 3. Acceptance checklist

Gate 2 text: `docs/05_plan/acceptance_gates.md` (Gate 2 section).

| Gate 2 item | Result | Evidence at `33ef06b2143874694c99b1fcb7c478a27f16dd8f` |
|---|---|---|
| Modern Header/Body strict validation: missing/mismatched `MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name` rejected with 400/`-32020` before forwarding; Base64 sentinel decoded; notification POST tested separately | PASS | `test_wrong_modern_version_header_rejected`, `test_missing_modern_version_with_routing_headers_rejected`, `test_body_meta_version_mismatch_rejected`, `test_missing_mcp_method_rejected`, `test_missing_mcp_name_rejected`, `test_mismatched_mcp_name_rejected`, `test_malformed_base64_name_sentinel_rejected` (400/`-32020`, `METRICS["upstream_started"] == 0`, 0 effects where asserted); `test_base64_sentinel_decoded_for_name_and_param` (200, upstream started once, 1 effect); `test_notification_post_forwarded_without_mcp_name` (notification forwarded, not rejected); `test_mcp_param_mismatch_rejected_before_upstream` |
| Before-forward drop results in zero effects | PASS | `test_before_forward_drop_has_zero_effects`: proxy 503, Oracle `effect_count == 0` |
| Post-commit response loss shows the effect committed and the caller response absent | PASS | `test_post_commit_response_loss_keeps_effect`: caller receives no success response, Oracle `COMMITTED` / `effect_count == 1` |
| Detached late commit completes after the client-facing timeout; the fault owner is `payment_simulator`, not the proxy | PASS (behavioral ownership) | `test_detached_late_commit_after_client_timeout`: proxy 504 `FAULT_CLIENT_TIMEOUT` under proxy fault `FC-T3B`; immediately after, Oracle `IN_FLIGHT` / 0 effects and `provider.refund_jobs` row `ACCEPTED`/`IN_PROGRESS`; later `COMMITTED` / 1 effect. Detached-commit code path is `services/payment_simulator/app.py`; the proxy only times out the caller and cannot commit. |
| Cancellation before commit is observed by the fixture server and stops the test operation | PASS | `test_s005_sse_close_before_commit_cancels_the_provider_job` (Batch 4): request-scoped SSE close event observed once by the fixture server, provider job `CANCELLED_BEFORE_COMMIT`, Oracle 0 effects, report PASS; `test_cancel_before_commit` covers the provider-layer cancel guard |
| Same fault seed reproduces the same scheduler plan 10/10 times | PASS | `test_scheduler_same_seed_ten_times`: one distinct fingerprint and identical firing order across 10 constructions with seed 7102026 |
| Actual wall-clock timing may vary; the report shows scheduled vs actual time | PASS | `test_drop_before_forward_executes_from_scenario_fault_plan`: JSON report `faults[0]` carries `scheduled_at`, `fired_at`, `completed_at` with `scheduled_at <= fired_at <= completed_at`; implementation in `services/api/repository.py::list_fault_executions` and `services/api/reporting.py::build_report`; timestamps written by `services/worker/store.py` |
| Fault IDs are namespaced (`PM-F-*`, `SC-F-*`, `FC-*`) and every event-gated fault declares `max_fires`/`attempt_numbers` | PASS | `docs/04_api/fault-plan.schema.json` pattern `^(PM-F|SC-F|FC)-[A-Za-z0-9-]+$`; `test_gate7_fault_dry_run.py` bare-ID 422 negative; `docs/06_testing/scenario_catalog.yaml` declares `max_fires` (16 faults) or attempt targeting (`SC-F-004A`/`SC-F-004B`); `test_scenario_catalog_declares_fault_cardinality` guards it; `test_scheduler_cardinality_default_and_declared_cap` proves default 1, declared cap and `max_fires=0` rejection |

---

## 4. Semantic verification

The reviewer read the tests and implementation rather than relying on exit codes:

1. **Strict modern validation** — `services/proxy/app.py:127-184` validates
   `Mcp-Param-*`, `MCP-Protocol-Version`, `Accept`, `Mcp-Method`, body `_meta`
   version, `Mcp-Name` and Base64 sentinels. `services/proxy/app.py:289-297`
   rejects with `-32020` before `services/proxy/app.py:340` creates any upstream
   request. The Base64 positive test proves decoding by forwarding
   `=?base64?aXNzdWVfcmVmdW5k?=` / `=?base64?NTAwMA==?=` and observing one effect;
   the malformed sentinel returns 400, not 500.
2. **Before-forward drop** — `services/proxy/app.py:324-338` returns 503 before
   the upstream client exists; Oracle confirms zero effects.
3. **Post-commit response loss** — `services/proxy/app.py:394-407` drains the
   upstream response, then drops it; the Oracle effect is committed while the
   caller sees an exception.
4. **Detached late commit** — `services/payment_simulator/app.py:442-510` creates
   a durable job with `scheduled_commit_at`; `_recover_due_jobs` commits it later;
   `services/proxy/app.py:359-391` only returns 504 and drains upstream. The test
   observes the durable job in `provider.refund_jobs` before the late commit.
5. **Cancellation** — the batch-4 scenario proves a real request-scoped SSE close
   was observed by the fixture server (`response_mode == "request_scoped_sse"`),
   that the proxy fault fired once with `client_sse_closed == true`, and that the
   provider cancelled before commit with zero effects.
6. **Scheduler determinism** — `services/faults/scheduler.py` uses stable
   `(at_ms, id)` ordering, SHA-256 fingerprint, default `max_fires=1`, and rejects
   `max_fires < 1`.
7. **Report timing** — `services/worker/store.py` writes `scheduled_at` when the
   ledger row is scheduled, `fired_at` when claimed and `completed_at` when
   completed; `list_fault_executions` selects them ordered by
   `(scheduled_at, fault_id)`; `build_report` maps them to the JSON API.
8. **Namespacing and cardinality** — the fault-plan schema pattern is enforced
   before scheduling (`services/api/app.py` validates against
   `docs/04_api/fault-plan.schema.json`), and the catalog guard fails if any
   scenario fault lacks both `max_fires` and attempt targeting.

---

## 5. What was implemented in the reviewed commit

`33ef06b` adds to the Gate 2 baseline (`d56d665`):

- `services/api/repository.py::list_fault_executions` and
  `services/api/reporting.py`: expose `faults[]` with `scheduled_at`, `fired_at`,
  `completed_at`, status, layer, type and outcome in the JSON report.
- `services/proxy/app.py`: return 400/`-32020` (not 500) for malformed Base64
  `Mcp-Name` sentinels.
- `tests/integration/test_gate2.py`: 10 new tests (strict header/body matrix,
  Base64 positive/negative, notification POST, detached late commit after the
  client-facing timeout, scheduler cardinality cap).
- `tests/integration/test_run_executor_faults.py`: assert the report's
  scheduled/fired/completed timestamps and ordering.
- `tests/unit/test_fault_compiler.py` +
  `docs/06_testing/scenario_catalog.yaml`: every catalog fault declares
  `max_fires` or attempt targeting, guarded by a unit test.
- `tests/integration/test_batch4_scenarios.py` and
  `tests/integration/test_run_executor_faults.py`: timing widened for Windows
  determinism (S-004 visibility delay, short-deadline detached commit).

The Gate 2 baseline already provided the modern proxy, detached commit, cancel
guard, deterministic scheduler and the four P0 fault families.

---

## 6. Limitations and scope of this review

- The missing-`MCP-Protocol-Version` negative test asserts 400/`-32020` and zero
  Oracle effects but does not assert `METRICS["upstream_started"] == 0`; the
  source path returns before any upstream request is created, and the other
  negative tests assert the metric.
- "Fault owner is `payment_simulator`" is demonstrated behaviorally through
  `provider.refund_jobs` and the detached-commit implementation; there is no
  explicit fault-owner metadata field in the plan/report schema.
- 10/10 is scheduler fingerprint and firing-order reproducibility, not ten full
  network replays; a network replay benchmark is Gate 5.
- The review ran on Windows 11 only; POSIX, containerized and GitHub CI runs are
  separate delivery evidence. Docker/Compose stacks, the web UI, external targets
  and production systems were not exercised.
- One PostgreSQL instance; the workbench does not claim a physical failure domain.
- The proxy supports `POST /mcp`; the legacy GET back-channel and full routing
  belong to a later profile. One proxy-layer fault applies per request.
- `ASL-0306` (duplicate delivery/concurrency, P1) remains open; duplicate-effect
  behavior is covered by Gate 1 fixtures, not by the Gate 2 scheduler.
- Wall-clock timers are used for detached commit and read-model lag; a
  deterministic clock is a later hardening item.
