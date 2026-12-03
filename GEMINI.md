# Gemini CLI Instructions

Read `START_HERE_FOR_AGENT.md` and `AGENTS.md` before coding. The product scope, architecture constraints and security rules in those files are mandatory.

Implement ActionSemantics Lab as the narrow MCP Stateful-Write Lifecycle & Commit-Boundary Testing Workbench defined in `docs/01_product/PRD.md`. Execute Gate 0 first, then follow `docs/05_plan/acceptance_gates.md` and `docs/05_plan/GATE_MAP.md` (with the machine-readable backlog as work breakdown). Do not expand into generic Agent/Harness or generic MCP Chaos scope.

Use deterministic tests first, preserve independent Oracle trust, separate protocol Request ID from business Action ID, and report UNKNOWN whenever authoritative evidence is missing. Update implementation status with exact commands and evidence.
