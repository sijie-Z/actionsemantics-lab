# Final QA & Change Log — Package 1.0.8

**Date:** 2026-12-03  
**Scope:** Final consistency, least-privilege, schema/API, Oracle evidence semantics, and handoff QA pass.

## 2026-12-03 contract freeze (same package version)

A docs/schema/SQL-reference-only freeze resolved the blockers found by a 10-agent reading pass. Authoritative decision log: `docs/05_plan/contract_freeze_2026-12-03.md`; Gate mapping: `docs/05_plan/GATE_MAP.md`; state/outcome/ID semantics: `docs/03_architecture/state_model.md`. Key changes: acceptance_gates Gate 0–7 is the only acceptance language; Gate 0 contains only a transparent proxy spike; Legacy/Replay/JUnit promoted to P0; Real LLM is not a gate; Worker/Contract Evaluator/Project-Target CRUD tasks added; ID/state/event/fault vocabularies unified; OpenAPI create responses and Run/Timeline/Error schemas added; security and documentation hygiene patched. **No product source code was added and no runtime verification is claimed.**

## v1.0.8 final QA corrections

1. **Removed unnecessary sequence privileges.** The current PostgreSQL reference schema uses UUID defaults and defines no sequences. Control, Business, Payment and Oracle application roles no longer receive blanket `ALL SEQUENCES` or broad default sequence grants. If a future migration introduces a sequence, the exact sequence must receive an explicitly reviewed grant. This supersedes the v1.0.7 future-sequence-grant change.
2. **Oracle report semantics made baseline-relative.** Run reports now distinguish baseline, final and delta effect counts/amounts. A delta is computed only from two authoritative, same-scope snapshots over a monotonic ledger; otherwise it is `null` and the verdict cannot be upgraded to PASS/FAIL without sufficient evidence.
3. **Scenario API create envelope aligned with the persisted Scenario schema.** Added the optional `expected_contract` field to the OpenAPI create envelope; required persisted fields, server-generated IDs/version and resolved target/contract references are now explicitly differentiated.
4. **Run agent profile override clarified.** A Scenario owns its immutable default `agent_profile`; `POST /runs` accepts only `agent_profile_override`. LLM Runs must resolve a finite positive cost cap before execution; zero is only valid for Scripted/no-paid-LLM runs and never means unlimited spend.
5. **OpenAPI semantic validation expanded.** The static validator now checks Scenario create fields against the persisted JSON Schema, checks profile enum parity, verifies Run override semantics, checks baseline/delta report fields, and rejects blanket sequence grants for the UUID-only baseline.
6. **Fingerprint implementation boundary clarified.** Static golden vectors remain fixture consistency checks only. Runtime must use maintained RFC 8785 JCS implementation and upstream conformance vectors; the API backend is the single canonicalization authority unless another language implementation is explicitly introduced.
7. **MVP Agent Adapter scope aligned.** Removed `locus` from Scenario, Scenario Catalogue and OpenAPI adapter enums; MVP supports only `scripted` and one `llm` adapter. Locus remains a researched comparison/future adapter, not an implementation promise in v1.0.

## Runtime verification boundary

Static package validation was run after these changes. PostgreSQL DDL/ACL execution, Docker startup, Python MCP SDK integration, HTTP/SSE cancellation, real model calls and competitor parity tests remain runtime gates and are not claimed as passed in this packaging environment.

---

# Final QA & Change Log — Package 1.0.7

**Date:** 2026-12-03  
**Scope:** Final cross-document, protocol, database-grant, authentication, and handoff QA.

## v1.0.7 final QA corrections

1. **Control API origin aligned.** `.env.example` now uses `127.0.0.1:8080`, matching the OpenAPI server origin. The API base URL is explicitly the origin only; the fixed BFF route map appends allowlisted `/api/v1/...` paths.
2. **Future least-privilege sequence grants completed.** The Payment Simulator receives explicit default `USAGE, SELECT` on future sequences in the `business` schema, without any broad table grants.
3. **Business identity validation boundary clarified.** The Reference MCP Server validates the logical refund-case/order/amount/currency mapping with its business role before invoking the private Payment Simulator. The Payment Simulator validates provider authorization facts; its DB role is not widened to read or mutate business cases.
4. **Product-scope validator corrected.** The static checker now recognizes the PRD's actual English disclaimer that this is not a complete MCP conformance suite; this fixes a false-negative in the previous QA script rather than changing the product claim.
5. **Cross-document checks strengthened.** The validator now checks OpenAPI server-origin parity with `.env.example` and the Payment Simulator's future sequence grant.

## Verification boundary

These changes receive static validation only. PostgreSQL role execution and negative privilege tests, BFF integration tests, Docker Compose startup, MCP SDK client/server integration, and SSE cancellation remain runtime gates for the coding agent. No application runtime pass is claimed.

---

# Final QA & Change Log — Package 1.0.6

**Date:** 2026-12-03  
**Scope:** Final handoff QA, cross-document consistency, least-privilege review, protocol detail review, and static package validation.

## v1.0.6 final QA corrections

1. **Database schema privilege fixed.** Payment Simulator now receives `USAGE` on the `business` schema only to update the explicitly approved `business.refund_read_model`, plus sequence permissions required for that projection. It still receives no general write privilege on business orders/refund cases.
2. **Login-role direct grants scrubbed.** The role bootstrap revokes stale direct schema/table/sequence privileges from the four LOGIN roles before relying on the narrow NOLOGIN group roles. Local role password setup is repeatable; the script explicitly warns that non-local credentials must be provisioned via a secret manager.
3. **Append-only privileges made explicit.** Control evidence tables and provider effect rows remain SELECT/INSERT only for application roles; no application DELETE is granted. Runtime negative permission tests are required against the actual LOGIN roles.
4. **Authentication contract completed.** Added explicit Next.js BFF routes (`/api/auth/login`, `/api/auth/csrf`, `/api/auth/logout`, fixed `/api/control/{path}`), added `CONTROL_API_BASE_URL`, fixed the logout statement to reflect stateless-cookie behavior (clear cookie; copied cookie remains valid until expiry), and documented rate-limit scope.
5. **OpenAPI security and auth acceptance are now cross-checked.** All FastAPI paths inherit `LocalControlBearer` except `/health`; UI mutations require exact Origin, same-origin Fetch Metadata and session-bound CSRF.
6. **Product data model aligned.** Clarified that MVP has one local workspace shell and persists Projects; it does not have a separate Workspace entity or Workspace CRUD API.
7. **Protocol wording corrected.** Product instructions consistently say profile-scoped lifecycle behavior testing, not full MCP protocol conformance/certification. Modern request header requirements are scoped to JSON-RPC request POSTs; notification POST header requirements are explicitly left unspecified by the selected revision.
8. **Development profile made unambiguous.** `.env.example` is the host-run local profile; the full Docker Compose profile must override loopback endpoints with service DNS names. `ASL_TEST_MODE` is the sole documented fault-hook variable.
9. **Backlog and risk coverage improved.** Added P0 BFF/API authentication task, ACL and schema-access acceptance, SDK HeaderMismatch attribution risk, commit-phase timing risk, shared-Postgres failure-domain limitation, cross-schema permission drift risk, and stateless session-revocation risk.
10. **Static validator strengthened.** Added checks for OpenAPI Bearer security, `/health` opt-out, BFF secrets, DB role boundaries, required schema USAGE, backlog dependencies, package version consistency and protocol header/cancellation language.

## Runtime verification boundary

This final pass validates documentation, examples, schemas, references, package integrity, and static SQL/architecture invariants. It does **not** execute PostgreSQL, Docker, the MCP SDK, HTTP/SSE cancellation, the BFF, or competitor test suites. These remain explicit implementation gates; no runtime pass is claimed.

---

# Final QA & Change Log — Package 1.0.4

**Date:** 2026-12-03  
**Scope:** Documentation, schemas, examples, architecture consistency, handoff instructions, and static package validation.

## Summary

This pass found several small but material handoff issues and corrected them. The product direction is unchanged. The package remains a coding-agent handoff specification, not an implemented application.

## Corrections made

1. **Late-commit schedule made deterministic and internally consistent.** The sample now defines attempt 1 at T=0, client-facing timeout at T=1s, status query at T=2s, attempt 2 at T=3s, and delayed provider commits at T=4s and T=7s. Each event-gated fault has explicit attempt matching.
2. **Proxy timeout semantics clarified.** The Late Commit scenario is a gateway-detach test: the proxy ends the client-facing wait while deliberately keeping/draining the upstream request. This is not the same as closing the client SSE stream and propagating cancellation. Separate cancellation scenarios remain.
3. **Fault timing vocabulary normalized.** `at_ms` means delay after a trigger; `delay_ms` means induced operation/projection delay. Benchmark documentation now uses the same names as the schema.
4. **Event schema tightened.** `link_method`, `confidence`, `redacted`, and `attempt_origin` are now required in the serialized event envelope, matching the event catalog and database defaults. Added a JSONL event example.
5. **Effect Contract schema tightened.** Identity/effect/ignored field arrays disallow duplicate names. If idempotency is required, a non-empty key field is mandatory. Semantic validation still belongs in application code.
6. **Provider simulator model improved.** Added synthetic payment authorization baseline, refund-over-captured-amount invariant, HMAC digest storage for idempotency keys (never store raw keys), uniqueness for non-null provider idempotency key, and a deferred-order FK added after both tables exist.
7. **API contract aligned with persistence.** Contract creation now wraps the canonical contract with `project_id`; target registration no longer exposes a user-controlled public-network bypass; added target listing, immutable contract/scenario retrieval, and run cancellation endpoint.
8. **Canonical event catalog added.** Fault triggers must use registered events or namespaced custom events; producer trust and timing semantics are documented.
9. **Documentation hygiene.** Fixed numbering and wording, source-register line breaks, and added explicit package validation instructions.
10. **Provider operation lifecycle clarified.** Added the durable `provider.refund_jobs` table as the authoritative accepted/in-flight state source, documented the distinction between `get_refund_status` (authoritative) and `get_refund_summary` (eventually consistent), and aligned the PoC, data model, Oracle permissions and task backlog. The read-model `NOT_FOUND` in the blind-retry scenario is now explicitly non-authoritative.
11. **SQL defects caught and corrected.** Removed a duplicate provider idempotency index / duplicate FK block, corrected the partial-index predicate to reference `provider_idempotency_key_digest`, aligned target persistence with the API `environment_profile`, and added the delayed-job completion-effect FK.
12. **Diagram source corrected.** The canonical Late Commit and three-lane diagrams now show the eventual summary query, detached upstream drain, and T+4s/T+7s commits.
13. **Oracle privilege minimization.** Oracle now receives PostgreSQL column-level SELECT grants for durable job state and effect rows; HMAC idempotency digests and payload fingerprints are not exposed to the Oracle.
14. **Migration bootstrap order made consistent.** Compose starts an empty PostgreSQL instance; Alembic creates schema first, then `roles.sql` applies application roles/grants. `schema.sql` is a reference snapshot, not a second automatic schema writer.
15. **No-job is not misclassified as not-dispatched.** Status documentation now requires a trusted dispatch fence or linearizable operation registry before returning `NOT_DISPATCHED`; otherwise an absent durable job is `UNKNOWN`.
16. **Key diagrams regenerated.** Architecture, late-commit, three-lane timeline and data-model previews have been rebuilt from aligned DOT render sources.
17. **No unsupported runtime claims.** PostgreSQL, Docker, MCP SDK runtime, and competitor parity are explicitly marked not executed in packaging QA.

## Important design boundaries retained

- The Payment Simulator and MCP Server run as distinct processes/logins/transactions but share one local PostgreSQL instance in MVP. This is not physical database failure-domain isolation.
- The Oracle reads the authoritative effect ledger and approved read projection, not the idempotency table.
- The reference Payment Simulator owns the key idempotency record and effect commit transaction. This does not solve a real third-party processor committing while the local system crashes before recording the result.
- `UNKNOWN` is a first-class outcome. An eventual read-model `Not Found` is not proof that no operation committed.
- A proxy can manipulate streams/requests; it cannot arbitrarily control an external database commit without a target-side hook or trusted phase signal.
- `Exactly Once` is not a product guarantee. The product measures observed effects against a declared contract.
- The 2×2 experiment isolates downstream key delivery and client reconciliation policy in the deterministic lane. Real LLM trials are observational, not controlled factorial cells.
- CATT, Agent Effects Testkit, MCP Failure Lab, AgentCheck, LIMBO, IdempotencyBench, and related projects remain mandatory parity references. Differentiation is a hypothesis until exact workflows are run.

## Static validation status

See `BUILD_VALIDATION.md` for the list of static checks and unavailable runtime checks. A successful schema/link/diagram check does not imply that SQL, Docker Compose, HTTP streaming, cancellation, or LLM integrations have passed.

## Known deliberate limitations

- OpenAPI is a control-plane draft; implementations must preserve the documented domain errors and security semantics.
- Local DB roles/passwords are development-only examples and must be generated/rotated before any shared deployment.
- Legacy MCP support is a compatibility profile, not a promise for every third-party client.
- The 2026-07-28 profile and `mcp==2.3.0` pin must be rechecked immediately before lockfile creation.
- Competitor license/feature status can change; record exact commit and license when running the parity gate.
