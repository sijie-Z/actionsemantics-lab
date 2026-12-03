# Competitor / adjacent-tool scan — 2026-12-03

Access date: 2026-12-03. This is a research snapshot, not a Gate 7 formal parity result. It supplements `docs/02_research/competitor_parity_template.csv`.

## Method

Public repository/package/web search for exact project names and MCP testing/fault tools. For each candidate: repo, license, latest visible release/commit, what the code actually tests, and whether it covers six capabilities: profile-scoped write semantics, request-level stream close/cancel observation, post-commit response loss, late commit/read lag, independent durable-effect Oracle, unified protocol+backend timeline, and UI/report/JUnit.

Legend: **Y** = documented with code/release present; **P** = partial/indirect; **N** = not documented; **—** = no public artifact to assess.

| Project | License / latest visible | Profile writes | Stream close/cancel | Post-commit loss | Late commit/read lag | Independent oracle | Unified timeline | UI/report/JUnit |
|---|---|---|---|---|---|---|---|---|
| Agent Effects Testkit (`eschmidt01/agent-effects-testkit`) | Apache-2.0, `1dcdc34` (v0.1.0a2, 2026-08-19) | N | N | P (adapter `timeout_after_commit`) | N (AE-121 planned) | P (same World, no separate credential) | P (trace + manual COMMIT) | HTML + failure bundle; no JUnit |
| CATT (`Coverage-Cat/consumer-agent-testing-tool`) | MIT, v0.4.0 (2026-10-31) | N | N (MCP Apps `tool-cancelled` only) | P (uncertain writes) | N | Y (private oracle/read tools) | P | HTML + JUnit |
| MCP Failure Lab (`anilloutombam/mcp-failure-lab`) | MIT, v0.14.0 (2026-11-23) | N | P | P (generic disconnect/truncation) | N | N | N | JSON/JUnit |
| AgentCheck (`aritra741/AgentCheck`) | MIT code / CC BY 4.0 paper, arXiv 2607.11098v3 | N | N | N (replayed response faults) | P (stale value, not backend lag) | N | N | React/FastAPI dashboard; no JUnit |
| MCP Inspector (`modelcontextprotocol/inspector`) | Apache-2.0, 2.17.0 (2026-11-27) | N | P (session termination) | N | N | N | N | Web/CLI; no JUnit |
| Official conformance (`modelcontextprotocol/conformance`) | Apache-2.0, v0.1.16 (2026-03-27) | N | N | N | N | N | N | checks/tier JSON; GH Action |
| ToolChaos (`Balaji91221/toolchaos`) | MIT, 0.2.1 (2026-11) | N | Y (claimed; source not inspected) | **Y** (explicit after-commit drop) | N | P (end-state ticket count) | N | HTML/SQLite; no JUnit |
| faultbench (`mit-hun-k/faultbench`) | Apache-2.0, 0.1.1 pre-alpha (2026-09) | N | N | P (timeout after write) | N | **Y** (world end state) | P | pytest; no UI |
| MCP-Injector (GitLab v1.0-neurips2026) | Apache-2.0 code / CC BY 4.0 data | N | N | N | N | N | N | pipeline; no UI/JUnit |

## Takeaways

- **Agent Effects Testkit is public** at `github.com/eschmidt01/agent-effects-testkit` (Apache-2.0, commit `1dcdc34`, v0.1.0a2). The earlier exact-name scan missed it; the clone is authoritative. It is an operation/adapter-level fault harness, not MCP wire-level.
- Only **ToolChaos** explicitly models post-commit response loss; **faultbench** reproduces the business consequence but not a distinct commit-phase fault operator.
- Independent durable-effect oracles exist in **CATT** (private oracle/read tools) and **faultbench** (world end-state); protocol-fault tools stop at the wire.
- Request-level cancel/stream-close observation is absent or undocumented across the field. **MCP Failure Lab** and **ToolChaos** inject cancellation, but client-side observation is not documented.
- Official tooling remains conformance-only (schema/protocol/OAuth); no write/backend/JUnit coverage.
- No scanned project covers all six capabilities. Closest pairings: CATT (oracle/UI/JUnit) + ToolChaos (commit loss), or faultbench (stateful oracle) + ToolChaos.
- White space for ActionSemantics Lab: profile-scoped write semantics, late-commit/read-lag, and one merged protocol+backend effect timeline.

## Caveats

- Public repos are young and uneven; star/commit counts are not quality evidence.
- Claims marked P require source-level confirmation before use in Gate 7.
- This scan does not replace the formal `competitor_parity_template.csv` six-step matrix.
