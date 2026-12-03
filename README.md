# ActionSemantics Lab — Development Pack

**Document set:** PRD, technical background, architecture, protocols, API/data contracts, implementation roadmap, acceptance gates, test plan, security model, UI specification, reusable-project analysis, and diagrams.  
**Research snapshot:** 2026-12-03  |  **Package:** 1.0.8 (final handoff QA revision)  
**Language:** Chinese-first documentation; identifiers, schemas and API contracts use English.

## Product definition

**ActionSemantics Lab** is a developer workbench for testing the end-to-end semantics of state-changing MCP tools across transport lifecycle events and business commit boundaries.

It answers a narrower question than a generic agent-evaluation product:

> When a state-changing MCP request is cancelled, disconnected, retried, delayed, or delivered more than once, does the MCP server and its downstream business system still produce exactly the effects permitted by the tool's declared business contract—and can the result be independently demonstrated?

The product is **not** an Agent framework, generic Harness, payment gateway, production transaction manager, generic MCP inspector, or promise of universal exactly-once execution. It is a pre-production, profile-scoped lifecycle-behavior and commit-boundary test workbench, initially using a controlled refund reference environment. It is not a complete MCP protocol conformance suite or an official MCP certification tool.

## Read this first

1. [`START_HERE_FOR_AGENT.md`](START_HERE_FOR_AGENT.md) — execution order and scope guardrails for a coding agent.
2. [`AGENTS.md`](AGENTS.md) — repository-wide implementation instructions.
3. [`docs/01_product/PRD.md`](docs/01_product/PRD.md) — product requirements and acceptance criteria.
4. [`docs/02_research/competitive_landscape.md`](docs/02_research/competitive_landscape.md) — competitors and differentiation risks.
5. [`docs/02_research/reuse_register.md`](docs/02_research/reuse_register.md) — what to reuse, compare, or implement yourself.
6. [`docs/03_architecture/system_architecture.md`](docs/03_architecture/system_architecture.md) — architecture and component responsibilities.
7. [`docs/03_architecture/proxy_design.md`](docs/03_architecture/proxy_design.md), [`effect_oracle_design.md`](docs/03_architecture/effect_oracle_design.md), and [`reference_tool_contracts.md`](docs/03_architecture/reference_tool_contracts.md) — the most important implementation details.
8. [`docs/05_plan/7_day_poc.md`](docs/05_plan/7_day_poc.md) — first proof-of-concept.
9. [`docs/05_plan/roadmap.md`](docs/05_plan/roadmap.md), [`GATE_MAP.md`](docs/05_plan/GATE_MAP.md), [`acceptance_gates.md`](docs/05_plan/acceptance_gates.md) and [`task_backlog.yaml`](docs/05_plan/task_backlog.yaml) — complete MVP plan, gate mapping and machine-readable tasks.
10. [`docs/05_plan/benchmark_plan.md`](docs/05_plan/benchmark_plan.md) — measurement definitions and experiment discipline.
11. [`docs/08_operations/local_authentication.md`](docs/08_operations/local_authentication.md) — required FastAPI Bearer + same-origin BFF session/CSRF design.
12. [`prompts/full_project_execution_prompt.md`](prompts/full_project_execution_prompt.md) — complete multi-milestone implementation instructions for a coding agent.
13. [`docs/05_plan/contract_freeze_2026-12-03.md`](docs/05_plan/contract_freeze_2026-12-03.md) — frozen decisions that resolve spec contradictions.
14. [`docs/03_architecture/state_model.md`](docs/03_architecture/state_model.md) — frozen state/outcome/ID semantics.

## Package map

| Directory | Contents |
|---|---|
| `docs/01_product/` | PRD, positioning, personas, scope and requirements |
| `docs/02_research/` | Research background, competitor analysis, reuse strategy, source register and role-fit analysis |
| `docs/03_architecture/` | System design, proxy, Oracle, Agent adapter, MCP protocol matrix, canonical event catalog, event/ID model, data model, security, ADRs |
| `docs/05_plan/` | 7-day PoC, 8–10 week delivery plan, machine-readable backlog, benchmark method, risks and gates |
| `docs/06_testing/` | Testing strategy and machine-readable scenario catalogue |
| `docs/07_ui/` | UI/UX specification for the three primary views |
| `docs/08_operations/` | Local development, deployment, secrets, authentication and runbooks |
| `docs/09_delivery/` | Release checklist and demo script |
| `database/` | Reviewed PostgreSQL schema snapshot, least-privilege column grants, and Alembic migration policy |
| `docs/04_api/` | OpenAPI draft, canonical JSON Schemas, and validated fixture Contract/Scenario/Report examples (not executable experiments) |
| `scripts/` | Local schema, YAML, Markdown-link, SVG and manifest validators |
| `database/migrations/` | Alembic single-source-of-truth policy and initial migration handoff |
| `diagrams/` | Mermaid sources and SVG diagrams |
| `prompts/` | Initial Gate 0 prompt, milestone prompt and full-project orchestration prompt |
| `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursor/rules/` | Instructions for common coding-agent environments |
| `LICENSE_DECISION.md` | OSS license decision is intentionally left pending |
| `infra/` | Reference local compose file; not a production deployment |

See [`docs/08_operations/local_authentication.md`](docs/08_operations/local_authentication.md) for the required local BFF/API authentication boundary. See [`docs/FINAL_QA_AND_CHANGELOG.md`](docs/FINAL_QA_AND_CHANGELOG.md) for final QA findings and changes, [`BUILD_VALIDATION.md`](BUILD_VALIDATION.md) for actual automated checks and environment limitations, and [`scripts/validate_specs.py`](scripts/validate_specs.py) to re-run local specification checks.

## Important honesty note

The market is not empty. Agent Effects Testkit, CATT, AgentCheck, LIMBO, MCP Failure Lab, MWS/mcp-writecheck, Locus and other projects already cover substantial parts of this problem. The PRD therefore defines a **specific product hypothesis**, not a claim of global novelty. The key differentiator to validate is the joined test surface across:

1. MCP Streamable HTTP protocol lifecycle/version behavior (especially cancellation and request-scoped SSE);
2. controlled server-side commit/late-commit boundary behavior; and
3. independent observation of durable business effects correlated to a logical action.

The 7-day PoC includes a competitor parity gate. If existing projects can perform the same exact workflow at comparable fidelity, the project must be repositioned before a full build.

## Research and versioning

All time-sensitive references were checked on **2026-12-03**. Protocol and SDK versions must be rechecked before the implementation pins dependencies. `mcp==2.3.0` is the exact starting pin selected after checking the official SDK releases on 2026-12-03. It was the latest stable v2 release visible at that check. Recheck the release page immediately before creating the lockfile; if a newer stable release exists, test it and record an ADR rather than silently upgrading. SDK v2.3.0 requires `httpx2>=2.10.0`, defaults to a 1 MiB maximum SSE event, and retries once after `HeaderMismatch` following tool re-listing. The Python SDK's `json_response=True` (modern) and `stateless_http=True` (legacy) settings disable the cancellation behavior we test; see the protocol matrix.

## How to use this pack

Give the archive to your coding agent and ask it to read `START_HERE_FOR_AGENT.md` and `AGENTS.md` first. The agent should implement in the order specified by `docs/05_plan/GATE_MAP.md` / `acceptance_gates.md` (with `task_backlog.yaml` as work breakdown), keep acceptance tests green, and stop at every gate for supervisor verification. Do not ask the agent to implement the entire product in one generation pass.

## Architecture preview

![System architecture](diagrams/svg/system_architecture.png)

![Late commit sequence](diagrams/svg/late_commit_timeline.png)

![Three-lane effect timeline](diagrams/svg/three_lane_timeline.png)

![Core data model](diagrams/svg/data_model.png)

Editable Mermaid sources and the remaining diagrams are indexed in [`diagrams/README.md`](diagrams/README.md).

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

## Version

Current pre-release: **v0.1.0-rc.1** (2026-12-03). See [CHANGELOG.md](CHANGELOG.md) and [release notes](docs/09_delivery/RELEASE_NOTES_v0.1.0.md).
