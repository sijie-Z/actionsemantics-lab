# ADR-004: Independent Effect Oracle Is the Business Truth Source

- Status: Accepted
- Date: 2026-12-03

## Decision

The final business-effect verdict comes from an independent Oracle reading a scoped backend ledger or authoritative read API. Agent text, MCP response and Proxy trace are evidence of intent/communication, not the truth source for durable business effects.

## Constraints

- Oracle credentials are read-only and never provided to Agent/Proxy.
- Oracle scope is explicit (refund_case_id/order_id).
- Oracle returns UNKNOWN when visibility or causal correlation is insufficient.
- The reference backend exposes a private effect ledger for tests; arbitrary third-party systems require an approved Oracle adapter.
