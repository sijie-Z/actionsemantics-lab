# Competitive Parity Probe — 2026-12-03 (ASL-0007)

**Scope:** early Gate 0 / pre-Gate-1 probe, not the formal Gate 7 release comparison.
**Method:** shallow clone each public repository, record commit/license, read README/spec/source, then attempt the documented quickstart in an isolated venv/directory. No competitor source was copied into this product; no paid LLM calls were made.
**Workflow steps evaluated:** (a) profile-scoped MCP state-changing write; (b) request-scoped stream close/cancel observed by the server; (c) response dropped after a server commit phase; (d) late commit under read-lag; (e) independent Oracle reading durable effects; (f) unified protocol-event + backend-effect causal timeline.

---

## 1. Verdict

**GO (conditional) — continue to Gate 1, with narrowed differentiation.**

No probed competitor fully covers the six-step joined workflow:

- **CATT** is the nearest overall: it fully covers (e) independent Oracle and partially covers (a), (b), (c), (f); (d) is absent.
- **Agent Effects Testkit** partially covers (c)/(e)/(f) at the application-semantic layer, but has no MCP protocol layer (a/b absent; d planned).
- **MCP Failure Lab** is a protocol/transport fault server; only (b) is partial, and it has no backend commit/effect oracle.
- **AgentCheck** is an agent-response intervention workbench; only (a) is partial, and its 12 faults are client-response level, not commit level.

**Implication:** do not claim independent Oracle or “post-commit response loss” as novel — CATT and Agent Effects already cover those areas at meaningful fidelity. The defensible combination remains:

1. MCP **protocol-profile-aware** request lifecycle (modern request-scoped SSE close vs legacy cancellation notification) **joined to**;
2. **server/backend commit phase** and **read-lag late commit**; and
3. a **unified protocol + backend causal timeline** with evidence levels.

Gate 2 must explicitly prove (b) and the post-commit/late-commit distinction against the CATT/AE baselines; Gate 3–4 must prove the causal timeline. If CATT closes (d) or (f) in a future release, re-run this probe and reconsider the platform claim.

---

## 2. Repositories, commits, licenses

| Competitor | Commit | Date | License | Notes |
|---|---|---|---|---|
| Agent Effects Testkit | `1dcdc3466455d70dee3d878303385ca2588e4a0a` | 2026-08-19 | Apache-2.0 | 0.1.0a2, experimental public alpha, not on PyPI; NOTICE present |
| CATT | `1c2abbebefbfbe02029fa7b5077e011732849771` | 2026-11-20 | MIT | 0.4.0 alpha; trademarks/logo excluded from MIT; third-party notices separate |
| MCP Failure Lab | `e8f525e304004fd0befeafe3c850fa226975b6a7` | 2026-11-23 | MIT | npm 0.14.0; no NOTICE |
| AgentCheck | `2b89d2c5782ff81d20843391e1bd410d3e7ffbe9` | 2026-07-11 | MIT | research artifact, 0.1.0; no NOTICE |
| LIMBO | not cloned | — | not checked | research baseline; not run in this probe |
| IdempotencyBench | not cloned | — | not checked | research baseline; not run in this probe |

Clones live under `_orchestrate/scratch/competitors/` (outside the product repo). Do not copy source; reuse only through the recorded license terms.

---

## 3. Quickstart results

| Tool | Command (abridged) | Result | Key output |
|---|---|---|---|
| Agent Effects Testkit | `pip install -e <clone>` then `agent-effects demo --agent naive --report`; `--agent idempotent` | **Pass** | naive: FAIL, refund count 2, failure bundle + HTML report; idempotent: PASS, count 1 |
| CATT | `uv sync`; `connector_fixture --port 8765`; `consumer-agent-testing-tool connector-run examples/connector/fixture-booking.yaml --driver scripted --script ...calls.json` | **Partial / blocked** | exit 2, `setup/infrastructure: Sealed event payload differs from its artifact`; events show the agent checks passed and the run finished |
| MCP Failure Lab | `npx --yes mcp-failure-lab demo`; `npx --yes mcp-failure-lab run examples/scenarios/duplicate-response.json --report json` | **Pass** | demo: success 531 ms; duplicate scenario: exit 0, observer success |
| AgentCheck | `pip install -e <clone> -r dashboard/requirements.txt`; `uvicorn dashboard.api.main:app` | **Pass** (Explore only) | dashboard `GET /` HTTP 200, seed DB auto-loaded; no API key needed for Explore |

Environment notes:

- Node `v22.13.1` is below MCP Failure Lab’s declared `>=22.23.4`; npm emitted `EBADENGINE`, but both demo and scenario exited 0.
- CATT’s scripted run executed and produced `result.json/events.jsonl/report.html/evidence.sha256.json`, but its sealing integrity check failed on this Windows checkout. The failure is recorded as a CATT quickstart limitation, not as evidence of missing behavior.
- Agent Effects’s quickstart writes `.agent-effects/failures/...`; the HTML report and failure bundle are real artifacts.
- AgentCheck’s Explore dashboard uses a 19 MB seed DB; live/workbench mode would require OpenAI/Anthropic keys and was not run.

Raw logs (outside the repo):

- `_orchestrate/scratch/quickstart_aet/naive.log`, `idempotent.log`
- `_orchestrate/scratch/competitors/catt/fixture.log`, `connector.log`
- `_orchestrate/scratch/quickstart_mcplab/mcplab_quickstart.log`
- `_orchestrate/scratch/quickstart_agentcheck.log`

---

## 4. Six-step coverage matrix

Legend: **C** covered, **P** partial, **A** absent, **PL** planned.

| Step | Agent Effects | CATT | MCP Failure Lab | AgentCheck |
|---|---|---|---|---|
| a) profile-scoped MCP state write | **A** — no MCP dependency; operation/adapter level (`external: agent-effects-testkit/src/agent_effects/models.py:40-44`) | **P** — connector lane can write/book, but contract lane only `read/draft` (`external: catt/src/.../config.py:256-260`) | **A** — fault/health tools only (`external: mcp-failure-lab/src/server.ts:49-77`) | **P** — fixed `2025-03-26`, demo tools read-only (`external: agentcheck/agentcheck/mcp_runner.py:27,163-189`) |
| b) request stream close → server cancellation | **A** — only local `asyncio.CancelledError` (`external: agent-effects-testkit/src/agent_effects/runner.py:197-278`) | **P** — `fixture_wait` cancellation, modern closed response vs legacy notification; fixture only (`external: catt/.../protocol.py:561-607`) | **P** — `hang`/`response_after_cancellation`, stdio only; no server cancellation event in report (`external: mcp-failure-lab/src/hang.ts:4-17`, `src/responseAfterCancellation.ts:12-13`) | **A** — no cancel/close path (`external: agentcheck/agentcheck/mcp_runner.py:374-388`) |
| c) post-commit response drop | **P** — adapter `mark_committed()` + `timeout_after_commit`; not a server phase (`external: agent-effects-testkit/src/agent_effects/faults.py:70-79,99-114`) | **P** — fixture `lost_responses` after commit; not arbitrary server (`external: catt/.../connector_fixture.py:2040-2060`) | **A** — transport truncate/disconnect only (`external: mcp-failure-lab/src/truncatedResponse.ts:79-108`) | **A** — response replaced client-side (`external: agentcheck/agentcheck/mcp_runner.py:776-783`) |
| d) read-lag late commit | **PL** — AE-121 stale-read pack, not read-lag (`external: agent-effects-testkit/TASKS.md:187-191`) | **A** — no read-lag/late-commit model | **A** | **A** |
| e) independent Oracle durable effect | **P** — initial/final snapshot from the same World, no independent credential (`external: agent-effects-testkit/src/agent_effects/runner.py:202-255`) | **C** — private oracle URL/snapshot + `oracle_metrics` (`external: catt/.../fixture.py:236-250`) | **A** — assertions on tool responses only (`external: mcp-failure-lab/src/scenario.ts:106-174`) | **A** — clean-response cache is not an oracle (`external: agentcheck/agentcheck/mcp_runner.py:104-143`) |
| f) unified protocol + backend causal timeline | **P** — single trace sequence + manual COMMIT marker; no protocol events (`external: agent-effects-testkit/src/agent_effects/trace.py:10-35`) | **P** — events/effects separate, no unified causal graph (`external: catt/.../evidence.py:807-818`) | **A** — operation diagnostics only (`external: mcp-failure-lab/src/reporter.ts:9-28`) | **A** — agent trajectory only (`external: agentcheck/agentcheck/trajectory.py:29-77`) |

**Fully covered steps:** CATT (e) only. No competitor fully covers (a)–(f) together.

---

## 5. Product implications

1. **Continue** to Gate 1; the joined workflow is not already covered.
2. **Do not claim novelty for independent Oracle or post-commit loss**: CATT’s oracle-backed outcome checks and Agent Effects’s `timeout_after_commit` are real.
3. **Focus differentiation on:**
   - modern 2026-07-28 request-scoped SSE close vs legacy 2025-11-25 explicit cancellation, with actual server cancellation observation;
   - read-lag + detached late commit + independent final snapshot;
   - a unified, evidence-graded protocol/backend timeline that neither CATT nor Agent Effects provides.
4. **Gate 2 must include** a “buffered proxy must fail” test and a CATT/AE baseline comparison for post-commit/late-commit; Gate 4 must prove the timeline beyond a single event sequence.
5. **Positioning:** CATT is prior art for surrogate-agent testing + fixture oracle; Agent Effects is prior art for commit-aware semantic faults; MCP Failure Lab is prior art for transport faults; AgentCheck is prior art for response interventions. ActionSemantics should sit above them as the protocol-lifecycle + commit-boundary + unified-evidence workbench, not as a replacement for any one.

---

## 6. Probe limitations

- This is an early probe, not the formal Gate 7; CATT’s sealing failure and MCP Failure Lab’s Node engine warning mean their quickstarts were not fully green.
- LIMBO and IdempotencyBench were not run; their rows remain “not attempted” in the CSV.
- CATT’s source analysis may miss future roadmap work; the recorded commit is the only authoritative state.
- AgentCheck’s dashboard quickstart is Explore-only; no live MCP target or API-key run was attempted.
- No OS packet captures; evidence is code/spec + command output.
- Competitor repositories are external and may change; re-run before release (Gate 7).
