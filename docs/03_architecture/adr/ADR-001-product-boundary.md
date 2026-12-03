# ADR-001: Product Boundary — MCP Stateful-Write Lifecycle & Commit-Boundary Testing

- Status: Accepted for PoC, conditional on competitor gate
- Date: 2026-12-03

## Context

Earlier concepts included Coding Agent Harness, Context Compiler, generic Agent Reliability and WebMCP tooling. Those directions have substantial adjacent/open-source implementations and would expand scope. Research identifies a specific engineering seam between MCP Streamable HTTP request lifecycle/cancellation behavior and durable business write effects.

## Decision

Position ActionSemantics Lab as an **MCP Stateful-Write Lifecycle & Commit-Boundary Testing Workbench**. It performs profile-scoped behavior checks, not complete MCP certification or the full protocol conformance suite.

The first domain is synthetic refunds. The product tests protocol revision, transport cancellation/disconnect, controlled commit phases, business idempotency contract and independent effect readback.

## Consequences

Positive:
- Narrower problem and clearer test corpus.
- Deep backend/protocol engineering.
- A bounded reference system can demonstrate full vertical integration.

Negative:
- Narrower initial user market than general Agent Testing.
- Direct competitors CATT and Agent Effects Testkit require continuous comparison.
- The project cannot claim a unique global category.

## Reversal criterion

If current CATT + MCP Failure Lab + Agent Effects Testkit can execute the same protocol-specific stream-cancellation/commit-boundary/Oracle scenario at equal fidelity, the product must be re-scoped or integrated with upstream rather than copied.
