# Gate 7 — Formal competitive parity

**Date:** 2026-12-03
**Branch:** `feature/ASL-G7-001-formal-parity`
**Self-check commit:** `b48037f19e45f41a94f62fcc1c48894a3c1e390b`
**Verdict:** **GO (narrow/conditional).** No standalone novelty for individual pieces; the integrated profile-scoped write + request-level cancellation + post-commit loss + late-commit/read-lag + independent Oracle + unified protocol/backend timeline is not covered at equal fidelity by the four primary projects.

---

## 1. Pins and licenses

| Project | HEAD / release | Date | License |
|---|---|---|---|
| Agent Effects Testkit | `1dcdc3466455d70dee3d878303385ca2588e4a0a` (package 0.1.0a2; nearest tag v0.1.0a1) | 2026-08-19 | Apache-2.0 (LICENSE + NOTICE) |
| CATT | `1c2abbebefbfbe02029fa7b5077e011732849771` (0.4.0 alpha) | 2026-11-20 | MIT (trademark/logo excluded; third-party notices separate) |
| MCP Failure Lab | `e8f525e304004fd0befeafe3c850fa226975b6a7` (0.14.0; tag v0.14.0) | 2026-11-23 | MIT |
| AgentCheck | `2b89d2c5782ff81d20843391e1bd410d3e7ffbe9` (0.1.0) | 2026-07-11 | MIT |
| LIMBO | arXiv:2609.29095 | 2026-09-24 | research; not run |
| IdempotencyBench | `8d1c19c` (scripted harness; DOI 10.5281/zenodo.24165778) | 2026 | MIT code / CC BY 4.0 data |

No competitor code was copied. All probes ran in the isolated clones under `_orchestrate/scratch/competitors/`.

---

## 2. Quickstart results

| Project | Exact command (abridged) | Result | Key output |
|---|---|---|---|
| Agent Effects Testkit | `uv venv .venv --system-site-packages`; `pip install --no-deps --no-build-isolation -e .`; `agent-effects demo --agent naive --report`; `--agent idempotent`; `pytest -q` | Pass (naive demo intentionally fails) | 0.1.0a2; naive: `expected 1 refund`, `observed 2 refunds` (exit 1); idempotent: PASS 1 refund; repo suite `131 passed, 1 skipped`; bundle verify/reproduce/report exit 0 |
| CATT | `uv sync`; fixture (`--variant good --auth none`); `uv run consumer-agent-testing-tool connector-run examples/connector/fixture-booking.yaml --driver scripted --script ...` | Partial / blocked on Windows | exit 2; `setup/infrastructure: Sealed event payload differs from its artifact`; all 8 behavior checks passed; root cause: `replay.py` reads `events.jsonl` with Windows cp936 while sealed artifacts are UTF-8 (U+2019 mojibake), `sealed_events.py:132` |
| MCP Failure Lab | `npm install --no-audit --no-fund`; `npm run dev -- demo`; `npm run dev -- run examples/scenarios/duplicate-response.json --report json/junit` | Pass with engine warning | demo success 542.99 ms; duplicate run exit 0; JUnit `tests="2" failures="0"`; `EBADENGINE` Node 22.13.1 < 22.23.4 |
| AgentCheck | `pip install -e . --no-build-isolation --no-deps`; `uvicorn dashboard.api.main:app`; `/api/examples` | Pass (Explore only) | dashboard `/` HTTP 200; 120 examples; seeded replay 84 pass / 36 fail; `/api/run` not called (needs OpenAI key); bare install blocked by network proxy |

**LIMBO / IdempotencyBench:** IdempotencyBench's **scripted** harness was run locally: 46 tests passed and the 320-task grid produced 180 IVR rows (no API key). Key cells: timeout-after-commit / tool_retry / no mitigation IVR 1.0, idem_keys 0.0, agent_retry + idem_keys still 1.0, runtime_receipts 0.0. Real-model pilot not run (needs `ANTHROPIC_API_KEY`). LIMBO has no public code/data/harness link on arXiv; not assessed. Full notes: `docs/02_research/limbo_idempotencybench_feasibility.md`.

---

## 3. Six-step matrix

Legend: **YES** = implemented and exercised at the stated fidelity; **PARTIAL** = fixture/adapter/approximate only; **NO** = absent.

| Step | Agent Effects | CATT | MCP Failure Lab | AgentCheck | ActionSemantics Lab |
|---|---|---|---|---|---|
| a. Profile-scoped stateful write / idempotency | PARTIAL — `EffectScope` + idempotency key in one refund example; no profile/tenant construct | PARTIAL — connector can write/book; contract lane is read/draft | NO — stateless fault tools; no write path | NO — fixed 2025-03-26, canned `FixedScenarioMCPClient`, no state/profile | **YES** — Contract + issuer/order/case scope, idempotency replay/mismatch |
| b. Request-level stream close/cancel observation | NO — only task-level `asyncio.CancelledError` | PARTIAL — fixture cancellation; modern closed response vs legacy notification; fixture only | PARTIAL — `hang`/`response_after_cancellation`; client-side observation, no request-level report event | NO — no cancel/close path | **YES** — modern SSE close → handler `CancelledError`; explicit legacy notification; separate observation |
| c. Post-commit response drop | YES — `TIMEOUT_AFTER_COMMIT` after `mark_committed`; demo produces 2 refunds | YES — explicit lost-response fault commits then withholds reply; harness reconciles | NO — transport truncation only | NO — response replacement client-side | **YES** — proxy drops response after upstream commit; Oracle sees 1 effect, caller 504 |
| d. Detached late commit / read lag | NO — synchronous commit and immediate snapshot; stale read is roadmap | PARTIAL — durable reservation jobs + `slow-confirm` late commit; **no stale replica/read-lag variant** | NO | NO | **YES** — detached durable job; ACCEPTED → IN_FLIGHT → COMMITTED; read model remains NOT_VISIBLE |
| e. Independent durable-effect Oracle | NO — same mutable World snapshot/recorder; no separate credential | YES — private oracle URL/snapshot + `oracle_metrics` | NO — tool-response assertions only | NO — clean-response cache is not an Oracle | **YES** — separate read-only Oracle role, column grants, baseline/final snapshots, UNKNOWN |
| f. Unified protocol + backend causal timeline | PARTIAL — ordered trace + manual commit marker; no protocol request/span IDs | PARTIAL — events/effects separate; no unified causal graph | NO — protocol diagnostics only | PARTIAL — unified agent/protocol trajectory + divergence, no backend events | **YES** — run/action/attempt/request/execution/effect IDs; three-lane Agent/MCP/Backend timeline |

**Fully covered steps (of 6):** Agent Effects 1 (c); CATT 2 (c,e); MCP Failure Lab 0; AgentCheck 0 (f partial); **ActionSemantics Lab 6**.

Reports/replay:

| Project | Reports | Replay |
|---|---|---|
| Agent Effects | HTML/JSON bundle + failure trace | YES (`reproduce` exact signature) |
| CATT | result.json/events.jsonl/report.html/evidence.sha256; JUnit? | YES scripted/sealed, but sealing blocked on Windows |
| MCP Failure Lab | console/JSON/JUnit | fixed scenarios/timeouts |
| AgentCheck | traces/report JSON/SQLite/HTML; dashboard | cache/seed replay, temp=0; precomputed results |
| ASL | JSON/HTML/JUnit/Pytest + CSP | fixed seed + fresh synthetic sandbox provisioning |

---

## 4. Formal self-check (six exact steps on ActionSemantics Lab)

Command:

```bash
uv run python scripts/gate7_self_check.py
```

Result at `b48037f`:

| Step | Result | Test |
|---|---|---|
| Profile-scoped stateful write + idempotency | PASS | `tests/integration/test_gate1.py::test_normal_refund_idempotency_and_mismatch` |
| Request-level stream close/cancel observation | PASS | `tests/protocol/test_sse_cancel.py::test_modern_sse_stream_close_cancels_handler` |
| Post-commit response loss | PASS | `tests/integration/test_gate2.py::test_post_commit_response_loss_keeps_effect` |
| Detached late commit + read lag | PASS | `tests/integration/test_gate2.py::test_detached_late_commit_and_read_lag` |
| Independent durable-effect Oracle | PASS | `tests/integration/test_gate1.py::test_contract_evaluator_passes_real_normal_refund` |
| Unified protocol + backend causal timeline | PASS | `tests/integration/test_gate5.py::test_run_events_timeline_report_and_list` |

**6/6 passed.** Raw: `_GATE_EVIDENCE/raw/gate7_self_check.md` / `.json`.

---

## 5. Material differentiation

The material workflow not directly covered at equal fidelity is:

> **A profile-scoped stateful write that loses its response after commit, continues as a detached late commit under read-model lag, is reconciled by an independent Oracle, and is displayed in one protocol/backend causal timeline.**

Coverage of the pieces:

- CATT is prior art for surrogate-agent + private oracle + reports.
- Agent Effects is prior art for commit-aware semantic faults and reproducible bundles.
- MCP Failure Lab is prior art for MCP transport faults.
- AgentCheck is prior art for response interventions.
- None of the four combines **read-model lag under eventual visibility** with **independent Oracle delta** and a **unified protocol/backend timeline**. CATT is the closest (post-commit loss + detached late commit + private Oracle) but has **no read-lag/stale-replica variant** and only a partial timeline; Agent Effects is synchronous/same-World; MCP Failure Lab has no backend; AgentCheck is response-level.

Therefore:

- **Do not claim novelty** for independent Oracle, post-commit loss, protocol faults, or reports individually.
- **Claim narrow differentiation** for the integrated commit-boundary/read-lag/Oracle/timeline workflow and profile-scoped write semantics.
- Position as an interoperability/extension workbench above the existing tools, not a replacement.


## 5b. Adjacent 2026 projects (not formal six-step runs)

A broader 2026 scan (see `docs/02_research/competitor_scan_2026-12-03.md`) found closer single-capability neighbors:

| Project | Status | Relevant capability | Why not equal fidelity |
|---|---|---|---|
| ToolChaos 0.2.1, MIT | public repo, not run in this formal pass | explicit post-commit response drop | no backend Oracle, no read-lag, no unified timeline, no profile write |
| faultbench 0.1.1 pre-alpha, Apache-2.0 | public repo, not run | stateful world end-state Oracle | timeout-after-write, not a distinct commit-phase fault; no protocol timeline |
| MCP-Injector (NeurIPS 2026 artifact) | public code/data, not run | protocol-aware persistence faults | no backend/Oracle/timeline |
| official MCP conformance | public, protocol/schema only | protocol conformance | no write/backend/JUnit coverage |

These do not change the Gate 7 conclusion; they reinforce that individual pieces are prior art and the integrated commit-boundary/read-lag/Oracle/timeline workflow is the narrow gap.

---

## 6. Limitations

- Agent Effects/CATT quickstarts are Windows-limited: Agent Effects used a system-site venv because PyPI TLS failed; CATT sealing fails on Windows due cp936 vs UTF-8 `events.jsonl` while all 8 behavior checks pass.
- MCP Failure Lab has a Node engine mismatch warning (22.13.1 < 22.23.4) but demo/scenario exit 0.
- AgentCheck Explore-only; no live MCP target or API-key run.
- LIMBO not run (no public harness); IdempotencyBench scripted harness run, real-model pilot not run. Neither is an MCP lifecycle workbench.
- Clones are shallow; tag ancestry not fully verifiable. Commits are authoritative.
- Competitor code can change after 2026-12-03; re-pin for release.
