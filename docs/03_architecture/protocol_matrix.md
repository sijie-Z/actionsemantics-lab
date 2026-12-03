# MCP Protocol Compatibility & Fault Matrix

**Research snapshot:** 2026-12-03. Recheck the official spec and SDK release immediately before pinning the application lockfile.

## 1. Product support principle

MVP targets **Streamable HTTP** only. `stdio`, the pre-2025 HTTP+SSE transport, OAuth authorization flows, Tasks extension, and arbitrary custom transports are out of scope. Every run must persist the protocol era and revision actually observed, not just the requested profile.

The names below are profiles for test runs, not claims that every third-party client implements the profile correctly.

| Profile ID | MCP revision | Era | MVP status |
|---|---|---|---|
| `mcp-http-2026-07-28` | 2026-07-28 | Modern stateless request era | P0 |
| `mcp-http-2025-11-25` | 2025-11-25 | Handshake/session era Streamable HTTP | P1 compatibility gate |

Do not mix behavior from the 2024-11-05 HTTP+SSE transport with the 2025-11-25 Streamable HTTP profile. Both are older than the modern profile, but they are different transports.

## 2. Protocol negotiation and Python SDK pin

The package's starting SDK pin is **`mcp==2.3.0`**, checked against the official releases page on 2026-12-03. v2.3.0 is marked Latest in that release listing. It requires `httpx2>=2.10.0`; its Streamable HTTP client defaults to a 1 MiB maximum SSE event size, configurable with `max_sse_event_size`.

The SDK protocol-version guide describes these client modes:

- `Client(target)` / `mode="auto"`: sends a `server/discover` probe; if the server is from the handshake era and rejects the modern probe with an unrecognized error, the client falls back to `initialize`.
- `Client(target, mode="legacy")`: forces the `initialize` handshake and negotiates a handshake-era version such as 2025-11-25.
- `Client(target, mode="2026-07-28")`: pins the modern version without discovery; this is a promise by the caller, not a server compatibility check.

For profile-scoped behavior tests, record `client.protocol_version` and actual HTTP observations. Do not infer the selected version from `mode` alone. Prefer `mode="auto"` for normal interoperability; use `legacy` only for an explicit legacy-profile test.

The official SDK v2 `MCPServer` is documented to serve modern and earlier clients from the same `streamable_http_app()`; routing is selected by the request protocol version. `Client(mode="auto")` discovers modern servers and falls back to `initialize` for older servers. `Client(mode="legacy")` forces the handshake path; a version pin such as `mode="2026-07-28"` sends no discovery request and is a caller promise, not negotiation. Record `client.protocol_version`, not just the requested mode.

**Cancellation switches that materially affect the test:**
- For modern `2026-07-28` request-scoped SSE cancellation, the reference server must keep `json_response=False`. The Python SDK docs explicitly warn that `json_response=True` on a modern connection prevents the handler from receiving cancellation.
- A tool call is not guaranteed to return SSE by default. To make a valid close-as-cancel test, the test client must pass a request-scoped `progress_callback=` and the reference tool must emit `ctx.report_progress()` after durable job acceptance but before the commit point. Before closing, assert the actual response `Content-Type` is `text/event-stream` and that at least one progress notification was received. If the call returns `application/json`, mark the cancellation test `NOT_APPLICABLE`/invalid; do not count it as a failed or passed cancellation test.
- For legacy cancellation/session tests, keep `stateless_http=False`. The SDK docs warn that `stateless_http=True` removes the legacy back-channel and disables the cancellation behavior being tested.
- Legacy session records are in-process in the Python SDK; more than one worker requires sticky routing. The MVP is single-worker, so this is controlled, but it is not horizontally scalable legacy-session hosting.

Gate 0 must prove the exact behavior with the pinned release rather than treating SDK documentation as a substitute for integration tests.

### v2.3.0 behavior that affects our tests

- `Client.call_tool` re-lists tools and retries once after a `HeaderMismatch` (`-32020`) rejection. Record this as `attempt_origin=CLIENT_SDK`, not as an LLM/Agent retry. The first rejected request must have zero business effects.
- `x-mcp-header` tool annotations are validated at registration. v2.3.0 documents support for a narrow set of primitive header-safe types; invalid annotations fail registration. Do not build arbitrary custom parameter headers without checking the pinned SDK's supported schema.
- `httpx2>=2.10.0` is required for the newer SSE event-size option. Set an explicit bounded limit appropriate to the test tool; never disable all limits for a user-supplied target.

Exact sources are in `docs/02_research/source_register.md`.

## 3. Modern 2026-07-28 Streamable HTTP request inspection

The modern core uses one MCP endpoint accepting POST. Each JSON-RPC request is a separate POST; a request may receive either a single JSON response or a request-scoped SSE response. Long-lived change notifications use the separate `subscriptions/listen` request. The `Accept` and mirrored request-metadata requirements below apply to modern JSON-RPC request POSTs. The 2026-07-28 text does not define the same request-metadata header requirements for notification POSTs; test and record notification behavior separately rather than inferring it.

Required headers for modern Streamable HTTP JSON-RPC request POSTs:

| Header | Required | Must match / purpose |
|---|---|---|
| `Accept` | Every modern request POST | MUST list both `application/json` and `text/event-stream`; response may be either JSON or request-scoped SSE |
| `MCP-Protocol-Version` | Every modern JSON-RPC request POST | Body `_meta.io.modelcontextprotocol/protocolVersion`; notification POST header rules are not defined by this revision |
| `Mcp-Method` | Every modern JSON-RPC request POST | JSON-RPC body `method`; do not infer notification POST requirements |
| `Mcp-Name` | Modern requests for `tools/call`, `resources/read`, `prompts/get` | `params.name` or `params.uri` |

Header names are case-insensitive; values such as method and tool names are case-sensitive. `Mcp-Name` must use the exact lowercase Base64 sentinel `=?base64?{base64-utf8}?=` when it cannot be represented safely as an ASCII header value; the sentinel itself must be encoded if it appears as literal content.

The modern spec also defines `Mcp-Param-{Name}` for tool input properties explicitly annotated with `x-mcp-header`. Treat this as a narrow, schema-declared header transport, not a general-purpose business metadata channel; never use it to smuggle `logical_action_id` or an idempotency key. The client must possess the current tool `inputSchema` to construct these headers. SDK v2.3.0 validates annotations against the server-registered schema, and its `Client.call_tool` retries once after `HeaderMismatch` by refreshing the tool listing; test this behavior explicitly and record the extra attempt as `attempt_origin=CLIENT_SDK`. The proxy must forward unknown `Mcp-Param-*` headers and must not independently invent a header annotation. Intermediaries that do not recognize a custom `Mcp-Param-*` header must forward it. When a server validates an annotated parameter header, it must decode the sentinel if present and compare it with the JSON body value.

Header/body mismatch or a missing required modern header is a `400 Bad Request` with JSON-RPC error `-32020` (`HeaderMismatch`). The proxy must not route or decide business effects from headers alone. It must parse the body, cross-check the fields, and reject malformed/mismatched requests before forwarding in strict test mode.

### Response and cancellation behavior

- A tool-call response can be JSON **or** request-scoped SSE. The client must support both. Cancellation-by-stream-close tests must force the reference tool to produce SSE; closing a JSON response body is not the same test.
- Closing a request-scoped SSE response stream is the cancellation signal for that request. The server should stop work as soon as practical and must send no further messages for that request. This requires the SDK server to use the streaming request-scoped response path; `json_response=True` is a negative-control configuration because the Python SDK will let the handler run to completion.
- Do not send `notifications/cancelled` as a modern Streamable HTTP cancellation mechanism; modern HTTP cancellation is expressed by closing the request-scoped SSE response stream. Keep the legacy cancellation-notification test separate.
- This cancellation signal does **not** roll back an already committed business effect.
- `subscriptions/listen` is a separate, long-lived notification stream. Do not confuse it with the request-scoped SSE used for `tools/call`.
- The modern core does not use protocol-level `Mcp-Session-Id`, the legacy GET event stream, or `Last-Event-ID` resumability. The client-to-server `notifications/cancelled` notification is not the modern Streamable HTTP cancellation mechanism.

## 4. Legacy 2025-11-25 Streamable HTTP behavior

The 2025-11-25 profile uses the handshake/session-era Streamable HTTP behavior:

- `initialize` / `notifications/initialized` negotiation.
- `MCP-Protocol-Version` on subsequent HTTP requests after initialization.
- Server-assigned `Mcp-Session-Id` where the server uses sessions.
- Legacy GET SSE stream and `Last-Event-ID` resumability where implemented.
- A disconnect alone is not the request cancellation signal. For a timed-out request, the client uses `notifications/cancelled` (best effort) according to the legacy cancellation pattern. For the Python SDK fixture, keep `stateless_http=False`; the stateless legacy mode disables the request's cancellation/back-channel behavior.

Do not impose modern `Mcp-Method` / `Mcp-Name` requirements on the legacy profile. Test and record the exact SDK and server behavior. If a particular SDK path does not support a legacy behavior, mark that matrix cell `UNSUPPORTED` rather than emulating it silently.

## 5. Fault matrix

Fault IDs are namespaced: `PM-F-*` in this protocol matrix, `SC-F-*` in `scenario_catalog.yaml`, and `FC-*` for concrete scenario instances. Do not reuse a bare `F-###` across documents.

| Fault ID | Injection owner | Modern expected observation | Legacy expected observation |
|---|---|---|---|
| `PM-F-001` | Proxy | Request not forwarded; zero effect | Same |
| `PM-F-002` | Proxy + server phase signal | Commit occurred, response absent; caller result unknown | Same business distinction |
| `PM-F-003` | Test driver / proxy | Close request-scoped SSE; server cancellation should be observed if propagated | Disconnect alone must not be treated as cancellation; explicit cancellation notification is tested separately |
| `PM-F-004` | Payment simulator (durable job); reference server only relays phase | Durable detached job may commit after caller timeout | Same backend behavior; transport lifecycle differs |
| `PM-F-005` | Read model | Temporary not-visible result is `PENDING_VISIBILITY`, not failed | Same |
| `PM-F-006` | Proxy test schedule | Duplicate delivery mode and Request ID mode explicitly labelled | Same |
| `PM-F-007` | Client SDK / test fixture | `HeaderMismatch` retry behavior is captured as SDK-origin attempt | Not applicable to modern metadata headers |
| `PM-F-008` | Reference server / provider simulator | Same key + changed effect payload is rejected | Same |
| `PM-F-009` | Reference server / backend | Process dies after provider effect; caller outcome is unknown until Oracle reconciliation | Same |
| `PM-F-010` | Business backend | Concurrent write checked against domain invariant | Same |

## 6. Fault timing and ownership

Fault timing must be **event-gated**, not based only on a wall-clock sleep. A plan can say “1000 ms after `server.downstream.accepted`” or “drop after `provider.effect.committed`”. Persist both the gate event and scheduled delay, plus actual fire time. A fixed seed controls scenario choices; actual scheduling and OS/network timing may still vary and must be reported.

- Proxy controls request forwarding, response dropping, client-facing deadline, stream closure, duplication, and transport behavior.
- Reference MCP Server exposes test-only phase events/hooks for accepted, downstream started, cancellation observed, and handler phase.
- Payment simulator controls durable commit timing and provider idempotency behavior.
- Read-model simulator controls visibility lag.
- The proxy cannot know an arbitrary third-party database commit point without a trusted phase signal or independent observer. In that case, the fault is approximate/heuristic and must not be labelled “post-commit”.

## 7. Proxy profile-scoped behavior tests

1. Modern valid request: protocol header, method header, name header, body metadata.
2. Modern missing `MCP-Protocol-Version` / `Mcp-Method` / applicable `Mcp-Name`.
3. `Accept` includes both `application/json` and `text/event-stream`; test client/server behavior for JSON and SSE responses.
4. Header/body method and tool-name mismatch: rejected before forwarding.
5. Base64 sentinel decoding and literal sentinel encoding.
6. `Mcp-Param-*` pass-through and body-match behavior for an annotated fixture tool after the tool schema has been listed.
7. SDK v2.3.0 HeaderMismatch: tools/list refresh and single retry (where the pinned client path implements it), first attempt zero effects, `attempt_origin=CLIENT_SDK`.
8. JSON response path and SSE response path.
9. SSE close before commit and after commit.
10. Legacy initialize/session path and legacy cancellation notification.
11. No-fault proxy semantic transparency.
12. SSE size cap and malformed/oversized frame handling.

## 8. Known limitations

- An HTTP proxy cannot arbitrarily control a database commit. Service-level late commit and provider behavior belong in the controlled reference fixture.
- A server may receive cancellation but still have an irreversible effect already committed. Report actual phase and Oracle result.
- The MVP reference services use separate processes, database roles, schemas, and transactions on one local PostgreSQL instance. This demonstrates non-atomic service boundaries but is not equivalent to independent production database failure domains. Separate Postgres instances are a future stronger profile.
- The first legacy compatibility target is the Python SDK's explicit `mode="legacy"` path. Do not claim universal legacy client compatibility.
- stdio, 2024-11-05 HTTP+SSE, OAuth flows and Tasks extension are outside MVP.
