# Gate 7 — Formal competitive parity

**Date:** 2026-12-07
**Branch:** `feat/gate7-parity`
**Self-check commit:** `1416ad102b669501dfb2d5ae56181c333c58d9e3`
**Supervisor-reviewed commit:** `82c821e1262281755a96cd9fc0cf3bbbc68f5942` (PASS, 2026-12-07)
**Early probe (ASL-0007):** `_GATE_EVIDENCE/parity_probe_2026-12-03.md` (recorded before M1)
**Verdict:** **GO (narrow/conditional).** No standalone novelty for the individual pieces. The integrated profile-scoped stateful write + request-level cancellation + post-commit response loss + detached late commit under read lag + independent durable Oracle + unified protocol/backend causal timeline is not covered at equal fidelity by the four primary projects or the two adjacent benchmarks.

This document is the formal release-grade re-run of the 2026-12-03 probe. Every
competitor was re-cloned and re-run from its current default-branch HEAD on
2026-12-07; the ASL six-step self-check was re-run at the commit above.

---

## 1. Pins, licenses and re-verification

All five public HEADs were re-verified on 2026-12-07 with SSH `git ls-remote`
(the host's HTTPS git is blocked by a TLS error) and the GitHub API. Every HEAD
is unchanged from the 2026-12-03 probe; no competitor released a new version in
the interval.

| Project | HEAD / release | License (repo + API) | Re-verified |
|---|---|---|---|
| Agent Effects Testkit | `1dcdc3466455d70dee3d878303385ca2588e4a0a` (package 0.1.0a2; nearest tag v0.1.0a1) | Apache-2.0 (LICENSE + NOTICE) | 2026-12-07 |
| CATT | `1c2abbebefbfbe02029fa7b5077e011732849771` (0.4.0) | MIT (trademark/logo excluded; third-party notices separate) | 2026-12-07 |
| MCP Failure Lab | `e8f525e304004fd0befeafe3c850fa226975b6a7` (0.14.0; tag v0.14.0) | MIT (no NOTICE) | 2026-12-07 |
| AgentCheck | `2b89d2c5782ff81d20843391e1bd410d3e7ffbe9` (0.1.0) | MIT (no NOTICE) | 2026-12-07 |
| LIMBO | arXiv:2609.29095 | research; not run | 2026-12-07 |
| IdempotencyBench | `8d1c19c614f395e76749bdbb5cbb72f3f5175f28` (1.0.1; DOI 10.5281/zenodo.24165778) | MIT code / CC BY 4.0 data | 2026-12-07 |

No competitor code was copied into this repository. Each probe ran in its own
shallow clone under `.scratch/gate7/competitors/`; full command/output logs are
committed as `_GATE_EVIDENCE/raw/gate7_reprobe_*.txt`.

---

## 2. Quickstart re-runs (2026-12-07)

| Project | Exact command (abridged) | Real exit | Key output |
|---|---|---|---|
| Agent Effects Testkit | `uv venv .venv`; `uv pip install -e .`; `agent-effects demo --agent naive --report`; `--agent idempotent`; `--agent reconcile`; `pytest -q`; `bundle verify/reproduce/report` | 0 / 0 / **1** / 0 / 0 / 0 / 0 | Install succeeded normally (the 2026-12-03 PyPI TLS blocker did not reproduce); naive demo `expected 1 refund` / `observed 2 refunds`, bundle `refund-lost-ack-56a97f64e183`; idempotent and reconcile PASS with 1 refund; overreading FAIL (`least_privilege_read`); repo suite **132 passed**; bundle integrity/reproduce/report exit 0 |
| CATT | `uv sync`; `python -m consumer_agent_testing_tool.connector_fixture --port 8765 --variant good --auth none`; `connector-run examples/connector/fixture-booking.yaml --driver scripted --script examples/connector/fixture-booking.calls.json` | 0; running; **2** | `uv sync` installed 93 packages; the documented CLI has **no `fixture` subcommand** at this HEAD (module entry point used); baseline connector run exits 2 with `setup/infrastructure: Sealed event payload differs from its artifact`, status `blocked`, **all 8 checks pass**, no `report.html`/seal. Re-running the same command with `PYTHONUTF8=1` exits 0 with `report.html`, proving the failure is a Windows cp936 vs UTF-8 decode of the sealed artifact JSON (not a product-logic failure) |
| MCP Failure Lab | `npm install --no-audit --no-fund`; `npm run dev -- demo`; `npm run dev -- run examples/scenarios/duplicate-response.json --report json`; `--report junit` | 0; 0; 0; 0 | `npm install` exit 0 with EBADENGINE (Node 22.13.1 < required 22.23.4); demo success 539.06 ms; the previous `--report json/junit` combined syntax now exits 1 (`--report must be console, json, or junit`); single-format JSON exit 0 and JUnit `<testsuite ... tests="2" failures="0" errors="0">` |
| AgentCheck | `pip install -e . --no-build-isolation --no-deps`; `uvicorn dashboard.api.main:app`; `GET /`; `GET /api/examples`; seeded replay | 0; running; 200; 200; 0 | Dashboard 200; **120 examples**; seeded probe-style replay **84 pass / 36 fail**; the repo's own `/api/examples/{id}` path (per-example allowlist) yields **87 pass / 33 fail**; divergence 115/120 in both; `/api/run` not called (requires `OPENAI_API_KEY`) |
| IdempotencyBench | `python -I run_tests.py`; `PYTHONPATH=src python src/harness.py` | 0; 0 | **46 tests OK**; 320-task grid → **180 rows** across 4 failure modes; both `summary.csv` and `summary_by_failure.csv` are byte-identical to the checked-in HEAD blobs; real-model pilot not run (no `ANTHROPIC_API_KEY`) |
| LIMBO | — | — | No public self-contained harness was found; not run, not scored |

**Environment disclosures for the re-runs**

- Agent Effects: the earlier system-site-Packages fallback was unnecessary; a
  fresh `.venv` with `uv pip install -e .` succeeded.
- CATT: the Windows locale defect is confirmed and is diagnostic-only; the
  baseline (locale-default) quickstart still ends `blocked`, so the 8 behavior
  checks count but no sealed report exists without `PYTHONUTF8=1`.
- MCP Failure Lab: the 2026-12-03 combined `--report json/junit` invocation is
  not valid at the current HEAD; the JUnit result was re-obtained with the
  supported single-format command. The Node engine is below the declared
  minimum but the demo/scenario ran.
- AgentCheck: the probe used the repo's seeded DB and precomputed results; the
  84/36 vs 87/33 difference is the probe-style vs repo-allowlist evaluation of
  three URL checks, with divergence unchanged.
- IdempotencyBench: a Windows-invalid path (`openrouter:google...json`) blocks a
  pristine checkout; 5,219 colon-named transcript files were skip-worktree'd
  (all blobs remain in git) so the harness could run. This is a deviation from
  a pristine worktree and does not change the test/harness results.

---

## 3. Six-step matrix (2026-12-07)

Legend: **YES** = implemented and exercised at the stated fidelity; **PARTIAL**
= fixture/adapter/approximate only; **NO** = absent.

| Step | Agent Effects | CATT | MCP Failure Lab | AgentCheck | ActionSemantics Lab |
|---|---|---|---|---|---|
| a. Profile-scoped stateful write / idempotency | PARTIAL — stateful write, commit hook and idempotency-hit contracts; no profile/tenant scope | **YES** — fixture dedupes `create_booking` by `(account, idempotency_key)` with profile-parametrized lost-write tests; idempotency is fixture-side | NO — stateless fault tools; no write path | NO — canned `FixedScenarioMCPClient`; no state/profile | **YES** — contract + issuer/order/case scope; idempotency replay/mismatch |
| b. Request-level stream close/cancel observation | NO — event-level cancellation contract only; no stream/transport code | PARTIAL — GET stream + DELETE-on-close; the connector client never sends `notifications/cancelled`; no in-flight cancel scenario | PARTIAL — `hang`/`response_after_cancellation`/`disconnect`/`truncated`; client-side transport faults, no request-level report event; cancellation faults not executed in this probe | NO — SSE reader only; no cancel/close handling | **YES** — modern SSE close → handler cancellation; explicit legacy notification; separate observation |
| c. Post-commit response drop | PARTIAL (in-process semantic) — `TIMEOUT_AFTER_COMMIT` after `mark_committed`; the fault is raised inside the simulated operation, not by dropping a transport response | YES — `lost-response` commits then withholds the reply; harness reconciles via oracle/read | NO — transport truncation only; no commit phase | NO — response replacement client-side | **YES** — proxy drops the response after upstream commit; Oracle sees 1 effect, caller 504 |
| d. Detached late commit / read lag | NO — synchronous commit, immediate same-World snapshot | PARTIAL — `slow-confirm` pending + durable deferred ops with `ready_at`; no read-lag/stale replica | NO — no backend | NO — B1 tool-level stale payload, not read lag | **YES** — detached durable job ACCEPTED → IN_FLIGHT → COMMITTED; read model remains NOT_VISIBLE |
| e. Independent durable-effect Oracle | NO — same mutable World snapshot/contract; no separate credential | PARTIAL — independent private loopback/gated oracle, but in-memory in the connector lane; durable only in the API fixture SQLite | NO — in-session observer ping only | NO — clean-response cache is not an Oracle | **YES** — separate read-only Oracle role, column grants, baseline/final snapshots, UNKNOWN |
| f. Unified protocol + backend causal timeline | PARTIAL — one ordered trace with COMMIT/FAULT markers; no protocol request/span IDs or cross-system join | PARTIAL — one sealed `events.jsonl` on a shared clock; 0/40 connector events carry `parent_id`; ordering only | NO — flat primary+observer JSON; no timeline | PARTIAL — agent/protocol trajectory + divergence; no backend events | **YES** — run/action/attempt/request/execution/effect IDs; three-lane Agent/MCP/Backend timeline |

**Fully covered steps (of 6):** Agent Effects 0 fully, 1 partial (c); CATT 2
(a, c); MCP Failure Lab 0; AgentCheck 0; **ActionSemantics Lab 6**.

Reports/replay:

| Project | Reports | Replay |
|---|---|---|
| Agent Effects | HTML/JSON bundle + trace.jsonl; no JUnit | Yes (`reproduce` exact failure signature) |
| CATT | result.json/events.jsonl/report.html/evidence.sha256; no JUnit | Yes scripted/sealed; baseline sealing blocked on Windows |
| MCP Failure Lab | console/JSON/JUnit to stdout | Fixed scenarios/timeouts |
| AgentCheck | traces/report JSON/SQLite/HTML dashboard | Cache/seed replay; precomputed |
| ASL | JSON/HTML/JUnit/Pytest + CSP | Fixed seed + fresh synthetic sandbox provisioning |

---

## 4. Formal six-step self-check on ActionSemantics Lab

Command at `1416ad102b669501dfb2d5ae56181c333c58d9e3`:

```bash
uv run python scripts/gate7_self_check.py
```

Result: **6/6 PASS** (2026-12-07T13:26:33Z).

| Step | Result | Test |
|---|---|---|
| Profile-scoped stateful write + idempotency | PASS | `tests/integration/test_gate1.py::test_normal_refund_idempotency_and_mismatch` |
| Request-level stream close/cancel observation | PASS | `tests/protocol/test_sse_cancel.py::test_modern_sse_stream_close_cancels_handler` |
| Post-commit response loss | PASS | `tests/integration/test_gate2.py::test_post_commit_response_loss_keeps_effect` |
| Detached late commit + read lag | PASS | `tests/integration/test_gate2.py::test_detached_late_commit_and_read_lag` |
| Independent durable-effect Oracle | PASS | `tests/integration/test_gate1.py::test_contract_evaluator_passes_real_normal_refund` |
| Unified protocol + backend causal timeline | PASS | `tests/integration/test_gate5.py::test_run_events_timeline_report_and_list` |

Raw: `_GATE_EVIDENCE/raw/gate7_self_check.md`, `_GATE_EVIDENCE/raw/gate7_self_check.json`,
`_GATE_EVIDENCE/raw/gate7_self_check_run.txt`.

---

## 5. Material differentiation

The material workflow not directly covered at equal fidelity is:

> **A profile-scoped stateful write that loses its response after commit,
> continues as a detached late commit under read-model lag, is reconciled by an
> independent Oracle, and is displayed in one protocol/backend causal timeline.**

Coverage of the pieces, updated from the 2026-12-07 re-run:

- CATT is the closest prior art: profile-parametrized fixture idempotency (a),
  explicit lost-response after commit (c), a private gated oracle, and scripted
  sealed replay. But its connector-lane oracle is in-memory, its late commit is
  `slow-confirm` without read-lag/stale-replica modeling, and its connector
  timeline has no causal parent IDs.
- Agent Effects is prior art for commit-aware semantic faults and reproducible
  bundles, but it has no MCP/stream layer, no read lag and no cross-system IDs.
- MCP Failure Lab is prior art for MCP transport faults; it has no backend,
  state, commit phase or Oracle.
- AgentCheck is prior art for response interventions and trajectory divergence;
  it has no live MCP target, no backend, and a fixed protocol revision.
- IdempotencyBench is a task-level idempotency benchmark with a hidden
  ground-truth ledger, not an MCP lifecycle workbench; LIMBO has no public
  harness.

None of the six combines **read-model lag under eventual visibility** with an
**independent Oracle delta** and a **unified protocol/backend timeline**.
Therefore:

- **Do not claim novelty** for independent Oracle, post-commit loss, protocol
  faults, idempotency, or reports individually.
- **Claim narrow differentiation** for the integrated commit-boundary / read-lag
  / Oracle / timeline workflow and profile-scoped write semantics.
- Position as an interoperability/extension workbench above the existing tools,
  not a replacement.

---

## 6. Adjacent 2026 projects (not formal six-step runs)

A broader 2026 scan (see `docs/02_research/competitor_scan_2026-12-03.md`) found
closer single-capability neighbors:

| Project | Status | Relevant capability | Why not equal fidelity |
|---|---|---|---|
| ToolChaos 0.2.1, MIT | public repo, not run in this formal pass | explicit post-commit response drop | no backend Oracle, no read-lag, no unified timeline, no profile write |
| faultbench 0.1.1 pre-alpha, Apache-2.0 | public repo, not run | stateful world end-state Oracle | timeout-after-write, not a distinct commit-phase fault; no protocol timeline |
| MCP-Injector (NeurIPS 2026 artifact) | public code/data, not run | protocol-aware persistence faults | no backend/Oracle/timeline |
| official MCP conformance | public, protocol/schema only | protocol conformance | no write/backend/JUnit coverage |

These do not change the Gate 7 conclusion; they reinforce that individual
pieces are prior art and the integrated commit-boundary/read-lag/Oracle/timeline
workflow is the narrow gap.

---

## 7. Artifacts

- Pins and licenses: this document and the GitHub API/SSH re-verification on
  2026-12-07.
- ASL self-check: `_GATE_EVIDENCE/raw/gate7_self_check.{md,json}` and
  `_GATE_EVIDENCE/raw/gate7_self_check_run.txt`.
- Competitor re-run logs: `_GATE_EVIDENCE/raw/gate7_reprobe_agent_effects.txt`,
  `_GATE_EVIDENCE/raw/gate7_reprobe_catt.txt`,
  `_GATE_EVIDENCE/raw/gate7_reprobe_mcp_failure_lab.txt`,
  `_GATE_EVIDENCE/raw/gate7_reprobe_agentcheck.txt`,
  `_GATE_EVIDENCE/raw/gate7_reprobe_idempotencybench.txt`.
- Filled matrix: `docs/02_research/competitor_parity_template.csv`.
- Independent supervisor: `_GATE_EVIDENCE/raw/gate7_supervisor_REPORT.txt` and
  `_GATE_EVIDENCE/raw/gate7_supervisor_*.txt` (34 artifacts, hashes in
  `gate7_supervisor_artifact_sha256.txt`).
- Early probe: `_GATE_EVIDENCE/parity_probe_2026-12-03.md`.

---

## 8. Independent supervisor review

Reviewed commit: `82c821e1262281755a96cd9fc0cf3bbbc68f5942` (branch tip; code tree
= D2 `1416ad1` plus the D3 evidence refresh). The reviewer used a fresh SSH
clone detached at that commit (not the executor's checkout) and wrote artifacts
outside the clone; no tracked file was modified and the clone was left clean.

| Check | Result |
|---|---|
| Checkout integrity (`rev-parse`, `status`, `ls-remote`) | PASS |
| ruff / format / mypy / `validate_specs --check-commits` / `--check-manifest` | exit 0 |
| Full suite `uv run pytest -q` | **455 passed**, 648.62 s, exit 0 |
| Six-step self-check at the reviewed commit | **6/6 PASS**, exit 0 |
| Explicit six node IDs | **6 passed**, 25.11 s, exit 0 |
| Five competitor HEAD pins (SSH `ls-remote`) | all MATCH |
| Independent MCP Failure Lab quickstart | install/demo/JUnit exit 0, `tests="2" failures="0"` |
| Independent IdempotencyBench checkout | failed as documented (colon-named paths, exit 128); stopped without repair |
| Hardening diff `96467db..1416ad1` | legitimate widening; no assertion removed or inverted |

Verdict: **PASS** on all six Gate 7 acceptance items. Host at review start:
CPU 51%, 754 MB free RAM; mid-run 45% / 505 MB — the suite still passed, which
was the condition under which the first review failed.

**Disclosed history.** The first independent supervisor run at `96467db`
returned FAIL: four timing-sensitive tests failed while the host was at 100% CPU
with 0.79 GB free RAM, and the same tests passed on the idle host. Rather than
re-run into a pass, the executor hardened the observation windows and added a
bounded retry to cancellation evidence at `1416ad1` (D2), then re-ran the
self-check at that commit. The supervisor read the diff and judged it
legitimate hardening, not assertion weakening.

Report and per-command logs with real exit codes:
`_GATE_EVIDENCE/raw/gate7_supervisor_REPORT.txt` and
`_GATE_EVIDENCE/raw/gate7_supervisor_*.txt`. Copies are LF-normalized; the
hashes of the committed copies are listed in
`_GATE_EVIDENCE/raw/gate7_supervisor_artifact_sha256.txt`.

---

## 9. Limitations

- Agent Effects/CATT quickstarts are Windows-sensitive: CATT's seal fails under
  the default cp936 locale and passes with `PYTHONUTF8=1`; the baseline run is
  therefore recorded as blocked even though all behavior checks pass.
- CATT's documented `fixture` CLI subcommand does not exist at this HEAD; the
  module entry point was used and recorded.
- MCP Failure Lab has a Node engine mismatch warning (22.13.1 < 22.23.4) and no
  combined `json/junit` report option at this HEAD; single-format runs were used.
- AgentCheck is Explore-only: no `OPENAI_API_KEY`, no live MCP target, and the
  replay figures come from the seeded database; 84/36 is probe-style and 87/33
  is the repo's allowlist path, with divergence unchanged.
- IdempotencyBench's pristine checkout is blocked by colon-named transcript
  paths on NTFS; the skip-worktree workaround is disclosed. Its real-model pilot
  was not run (no API key).
- LIMBO was not run (no public harness); it is not scored.
- Clones are shallow; tag ancestry is not fully verifiable. Commits are
  authoritative. Competitor code can change after 2026-12-07; re-pin for a
  release.
- Agent Effects step-c credit is partial: its fault is an in-process semantic
  `TIMEOUT_AFTER_COMMIT`, not a dropped transport response. The CSV always said
  so; the matrix and the fully-covered count now match it.
- Test-fidelity nuances: step a's mapped test does not itself assert the
  negotiated protocol version; step b's mapped test uses the Gate-0 fixture
  server, with product-server cancellation covered elsewhere; step d's mapped
  test permits the first post-commit read to be already VISIBLE, so the stale
  window is evidenced by complementary tests rather than that single assertion.
- One non-failing pytest warning is recorded: a detached-commit timer thread in
  `test_run_db_retention` raced its dropped per-run database during teardown
  (`gate7_supervisor_35_pytest_warning_inspect.txt`).
