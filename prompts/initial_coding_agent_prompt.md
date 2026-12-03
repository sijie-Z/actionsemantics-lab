# Initial Prompt for the Development Agent

You are implementing ActionSemantics Lab from the attached development pack.

First, read `START_HERE_FOR_AGENT.md` and `AGENTS.md` completely, then read `docs/05_plan/contract_freeze_2026-12-03.md`, `docs/05_plan/GATE_MAP.md`, `docs/05_plan/acceptance_gates.md`, the PRD, competitive landscape, architecture, protocol matrix, security threat model, schemas and 7-day PoC plan.

Do not start by generating the whole application. Execute Gate 0 only:

1. Create the repository skeleton, Python and frontend package managers, lint/type-check/test commands, and dependency lockfiles.
2. Pin MCP Python SDK v2 to a specific verified version and create a tiny MCP server/client fixture.
3. Verify one 2026-07-28 Streamable HTTP request end-to-end.
4. Verify one 2025-11-25 compatibility request through the same server if supported by the pinned SDK.
5. Verify cancellation behavior for each protocol profile and record actual events from the server.
6. Implement a minimal no-fault HTTP/SSE proxy spike that preserves response bytes and disconnect behavior. Strict Header/Body validation is Gate 2, not Gate 0.
7. Write a short Gate 0 report with commands, versions, observed protocol events, limitations and a pass/fail decision.
8. Stop at Gate 0 and wait for supervisor verification; do not start Gate 1 or the UI.

Do not add paid LLM calls, real payment APIs, third-party production MCP servers, Redis, Kubernetes, or broad multi-agent support in Gate 0. Do not claim success until tests run and evidence is saved.

When Gate 0 passes, stop and wait for supervisor verification. Then proceed to Gate 1 following `docs/05_plan/GATE_MAP.md` and `docs/05_plan/task_backlog.yaml`. Stop at each acceptance gate and update `docs/IMPLEMENTATION_STATUS.md`.
