# MCP lifecycle / Python SDK research — 2026-12-03

Access date: 2026-12-03. Sources: official MCP specification and Python SDK docs listed at the end. This note records what the implementation may rely on and what remains unverified.

## Verified facts

### Protocol revisions

- `2025-11-25` and `2026-07-28` are both published revisions; `2026-07-28` is the current stateless revision. No later revision surfaced.
- **2025-11-25 Streamable HTTP**
  - Single endpoint supporting POST and GET; server MAY assign `MCP-Session-Id` on `InitializeResult`; client MUST send it later; 404 means re-`initialize`; DELETE terminates a session.
  - `initialize` / `initialized` handshake with version negotiation.
  - POST may return JSON or a request-scoped SSE stream; server SHOULD terminate SSE after the final response.
  - **Disconnect SHOULD NOT be interpreted as client cancellation**; cancellation is an explicit `notifications/cancelled`.
  - `MCP-Protocol-Version` MUST be sent on subsequent requests; missing means assume `2025-03-26`; invalid means 400.
  - No `Mcp-Method`, `Mcp-Name`, `Mcp-Param-*`, or Base64 sentinel.
- **2026-07-28 Streamable HTTP**
  - POST only; no sessions, no `MCP-Session-Id`, no `initialize`; GET/DELETE return 405; no `Last-Event-ID` resumability.
  - Every request is self-contained with `_meta` (`io.modelcontextprotocol/protocolVersion`, `clientInfo`, `clientCapabilities`).
  - Request-scoped SSE carries related notifications then the final response, which SHOULD terminate the stream.
  - **Closing the SSE stream MUST be treated as cancellation**; `notifications/cancelled` is stdio-only.
  - Server-to-client requests are replaced by MRTR `InputRequiredResult`.

### Modern headers

- `MCP-Protocol-Version` required on every POST and MUST equal body `_meta` value.
- `Mcp-Method` required on all requests.
- `Mcp-Name` required for `tools/call`, `resources/read`, `prompts/get`.
- Unsafe values use the case-sensitive sentinel `=?base64?{base64}?=`; a plain value matching the sentinel also needs encoding.
- `x-mcp-header` produces `Mcp-Param-{Name}` for `string` / `integer` / `boolean` only (`number` forbidden). Servers MUST decode and compare; mismatch is HTTP 400 + JSON-RPC `-32020` (`HeaderMismatch`).
- Unsupported version: 400 `-32022` with `supported`/`requested`; unknown method: 404 `-32601`.

### Python SDK v2

- Package `mcp`, latest `2.3.0` (2026-10-02), Python 3.11+; `FastMCP` renamed `MCPServer`; `mcp-types` exact-pinned.
- `Client` defaults to `mode="auto"`: probes `server/discover`, falls back to `initialize`. `mode="legacy"` forces the handshake; `mode="2026-07-28"` pins with no traffic; `prior_discover=` reuses a cached `DiscoverResult`. `client.protocol_version` reports the outcome; old `Client(protocol_version=...)` constructor argument was removed.
- `json_response` / `stateless_http` moved from the server constructor to `run(transport="streamable-http", ...)` / `streamable_http_app(...)`.
- `json_response=True`: one JSON body per POST; in-flight progress/log notifications are dropped; mid-request `ctx.elicit()`/sampling/roots raise `NoBackChannelError`.
- `stateless_http=True`: fresh transport per request, no session; modern requests unaffected because routing happens by `MCP-Protocol-Version` first.
- Progress: `await ctx.report_progress(progress, total=None, message=None)`; client opts in with `progress_callback=`; strictly increasing; no-op if not requested.
- Cancellation: SDK docs state `json_response=True` on a 2026-07-28 connection and `stateless_http=True` on a legacy connection "switch cancellation off" — handler runs to completion. Otherwise cancellation works over stdio and Streamable HTTP. Cancelled requests normally produce no response; 2025-era Streamable HTTP exceptionally terminates with `-32800`.
- `x-mcp-header`: only str/int/bool; invalid annotation fails registration with `InvalidSignature`; applies only to 2026-07-28 Streamable HTTP; after `-32020`, the SDK `Client` lists tools and retries once.

## Uncertain / unverified

- Exact v2 defaults for `streamable_http_app(json_response=..., stateless_http=...)`; docs omit them and source fetches failed. Likely `False/False` (v1 parity), not confirmed.
- Whether the SDK client automatically emits `Mcp-Method` / `Mcp-Name` / `Mcp-Param-*`, and exact `HEADER_MISMATCH` / `-32800` source constants. Strongly implied, not source-read.
- Behavior of `json_response=True` on a legacy session and `stateless_http=True` on a modern connection; docs only name the two disabling combinations.
- The 2026-07-28 cancellation page has internal tension (generic "send cancellation notification" vs Streamable HTTP "disconnect is cancellation"); the transport-specific section is authoritative.

## Implications for ActionSemantics Lab

- Model two eras explicitly: legacy state machine (`initialize`, `Mcp-Session-Id`, GET stream, `Last-Event-ID`, explicit cancel notification) versus modern per-request envelope (no sessions, no GET, disconnect-as-cancel).
- Header rewrite must keep `MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name` and decoded `Mcp-Param-*` exactly consistent with the body, or the origin returns 400 `-32020`; forward unrecognized `Mcp-Param-*` untouched.
- Test cancellation as a matrix over `json_response` × `stateless_http` × client mode: expect handlers to run to completion specifically for JSON+modern and stateless+legacy.
- Treat SSE close as cancellation only on modern connections; on legacy it is not cancellation unless `notifications/cancelled` arrives.
- Progress tests must use streaming mode; `json_response=True` loses in-flight progress by design.
- Expect distinct error paths per era: `-32020` / `-32022` / `-32601` with 400/404 on modern; initialize-time version negotiation and `-32602` on legacy.

## Sources

1. https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
2. https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle
3. https://modelcontextprotocol.io/specification/2025-11-25/basic/utilities/cancellation
4. https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http
5. https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/cancellation
6. https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning
7. https://py.sdk.modelcontextprotocol.io/protocol-versions/
8. https://py.sdk.modelcontextprotocol.io/run/
9. https://py.sdk.modelcontextprotocol.io/run/legacy-clients/
10. https://py.sdk.modelcontextprotocol.io/handlers/cancellation/
11. https://py.sdk.modelcontextprotocol.io/handlers/progress/
12. https://py.sdk.modelcontextprotocol.io/advanced/header-parameters/
13. https://pypi.org/project/mcp/
14. https://raw.githubusercontent.com/modelcontextprotocol/python-sdk/main/docs/migration.md
