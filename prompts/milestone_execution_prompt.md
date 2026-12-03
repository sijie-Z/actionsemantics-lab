# Reusable Prompt — Execute One ActionSemantics Milestone

You are the implementation Agent for ActionSemantics Lab. Read `START_HERE_FOR_AGENT.md` and `AGENTS.md` first. Then read the specific milestone's documents and backlog tasks.

## Input to fill before each run

- Milestone: `<M0/M1/...>`
- Task IDs: `<ASL-xxxx...>`
- Current Git commit: `<sha>`
- Relevant acceptance gate: `<Gate N from docs/05_plan/acceptance_gates.md>` (do not use START_HERE phase numbers as gates)

## Instructions

1. Implement only the selected milestone and its dependencies. Do not implement future phases opportunistically.
2. Before coding, inspect the existing repository, tests, lockfiles, and current dependency versions. Never overwrite working code without explaining why.
3. Compare actual MCP SDK behavior with the official specification. If a documented assumption is false, stop and propose an ADR; do not silently invent a workaround.
4. Write acceptance tests before implementation for the core semantics listed in `docs/05_plan/engineering_workflow.md` §2. UI-only work may be test-alongside, but core protocol/contract/Oracle behavior must be test-first.
5. Keep all business effects inside the synthetic local sandbox. Never connect to real payments, customer accounts, production MCP servers, or unrestricted public URLs.
6. Keep Oracle credentials isolated and read-only. The Agent and Proxy must not receive them.
7. Preserve the ID semantics: run_id, logical_action_id, attempt_id, mcp_request_record_id, jsonrpc_request_id, server_execution_id, effect_id. Trace ID is diagnostic only.
8. Use integer minor units or Decimal for money. Never use float for amount calculations.
9. For every Run, capture scenario/contract hashes, protocol revision, SDK versions, seed, scheduled/fired fault times, Agent profile and sanitized events.
10. Implement correct UNKNOWN behavior. Never turn missing/lagging read data into “no effect”.
11. Add timeouts, cancellation handling, bounded queues/concurrency and cleanup. No orphaned task/container.
12. Update schemas, API docs, diagrams and `docs/IMPLEMENTATION_STATUS.md` with the code.
13. Run relevant tests, lint and type checks. Report exact commands and outputs.
14. Stop at the selected acceptance gate. Do not proceed to the next gate until the supervisor verifies the evidence. Do not report completion unless the acceptance checklist has evidence.

## Required response after execution

```text
Milestone:
Tasks completed:
Files changed:
Architecture decisions:
Tests run (exact commands):
Test results:
Acceptance evidence:
Known gaps / risks:
Next milestone dependencies:
```
