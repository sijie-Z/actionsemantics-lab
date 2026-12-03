# ADR-002: Use Official MCP Python SDK v2

- Status: Accepted for Gate 0
- Date: 2026-12-03
- Starting pin: `mcp==2.3.0` (checked against official Release page on 2026-12-03)

## Decision

Use the official `MCPServer` and `Client` APIs from MCP Python SDK v2.3.0. Pin the full dependency graph in `uv.lock`. Test both modern `2026-07-28` and legacy `2025-11-25` profiles. Do not hand-write the complete MCP protocol stack.

## Rationale

The official release page marks v2.3.0 Latest at the research snapshot. SDK v2 supports modern `server/discover` and handshake-era clients; its protocol guide documents `mode="auto"` and `mode="legacy"`. v2.3.0 includes HeaderMismatch retry behavior that is itself an important test dimension.

## Constraints

- v2.3.0 requires `httpx2>=2.10.0`; pin resolved versions in `uv.lock`.
- Default maximum SSE event size is 1 MiB in the SDK path; configure explicit bounded limits and test oversized events.
- Record actual `client.protocol_version`; requested mode is not proof of negotiated protocol.
- `Client.call_tool` may re-list tools and retry once after `HeaderMismatch` (-32020). Record `attempt_origin=CLIENT_SDK`; assert the rejected first request creates no business effect.
- If v2.3.0 has a bug in needed cancellation or legacy behavior, isolate a workaround and record an ADR; do not silently fork.
- Recheck the release page before lockfile generation. If a newer stable version exists, evaluate it and record the selected version rather than silently upgrading.
