# Claude Code Instructions

Before editing this repository, read `START_HERE_FOR_AGENT.md` and `AGENTS.md` in full. They are the source of truth for product scope, engineering constraints, security and acceptance gates.

Do not build a generic Agent/Harness. The product is ActionSemantics Lab: an MCP Stateful-Write Lifecycle & Commit-Boundary Testing Workbench. Start with Gate 0 only, then follow `docs/05_plan/GATE_MAP.md`, `docs/05_plan/acceptance_gates.md` and `docs/05_plan/task_backlog.yaml`.

Never access production payment systems, never expose Oracle credentials to the Agent/Proxy, never claim Exactly-Once, and never convert UNKNOWN into PASS/FAIL. Update `docs/IMPLEMENTATION_STATUS.md` with test evidence for every milestone.
