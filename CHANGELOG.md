# Changelog

## Unreleased

- Replay snapshots now record `replay_chain` (`root_run_id`, `depth`) and the
  replay manifest records `chain`, with a maximum depth of 3. Replay-of-replay
  is allowed within that depth; deeper or malformed chains return 409. Legacy
  replay snapshots without chain metadata start a new chain at depth 1.
- Replay manifests record a `target` object with source/resolved target refs,
  source/resolved `environment_profile`, `overridden` and `environment_changed`.
  Normal run snapshots record `target_environment_profile`.
- Replay manifests carry a top-level `snapshot_sealed` flag. Legacy unsealed
  sources remain replayable by default; `ASL_REQUIRE_SEALED_REPLAY=1` makes the
  API reject them with 409. See ADR-007.

## v0.2.0 — 2026-12-06

- Migration 0008 adds named database CHECK constraints
  (`ck_scenarios_seed_jcs`, `ck_runs_seed_jcs`) bounding
  `control.scenarios.seed` and `control.runs.seed` to the RFC 8785 JCS safe
  integer maximum (`2**53 - 1`). The migration fails with a clear message if
  legacy rows are outside the range instead of rewriting recorded seeds;
  `database/schema.sql` and the API models now agree.
- Normal run creation now seals `config_snapshot` with a `snapshot_seal`
  (canonical SHA-256 over every other field) and reseals it when isolation
  metadata is appended. `GET /runs/{id}` verifies whichever seal is present;
  replay verifies the source snapshot before restoring it, returns 409 on a
  mismatch, and records `source.sealed` in the replay manifest. Legacy unsealed
  snapshots remain replayable and are marked `sealed: false` (ADR-006).
- LLM replay now restores the recorded model, sampling limits, pricing and
  cost budget from the source snapshot instead of requiring today's
  `ASL_LLM_MODEL` and pricing to match. The server environment supplies only
  `ANTHROPIC_API_KEY`; provider, prompt version and tool schema remain code
  identity and fail closed on drift. The recorded base URL must equal the
  currently configured `ASL_LLM_BASE_URL`, so the key is never sent to an
  endpoint that is not configured at replay time (ADR-005). Run creation also
  hands the worker the exact config used to build the snapshot.
- P0 batch 6 (replay integrity): the replay manifest is now schema version 2
  and records a canonical `snapshot_sha256` over the whole persisted replay
  snapshot (excluding the manifest itself). `GET /runs/{id}` verifies both the
  manifest digest and the sealed snapshot body, so edits to `sandbox`,
  `target_ref` or other sibling fields fail closed. When the run database
  isolation metadata is appended after manifest creation, the snapshot is
  resealed before it is persisted. Legacy v1 manifests remain verifiable at the
  manifest level; their sibling fields were not sealed.
- Run creation now stores `initial_state` and `expected_contract` in
  `config_snapshot`; replay restores both from the source snapshot instead of
  the current scenario document. Legacy snapshots without the fields fall back
  to the scenario (guarded by `scenario_hash`) and record the fallback in the
  manifest; malformed values return 409.
- `ASL_LLM_BASE_URL` now rejects embedded credentials, query strings and
  fragments; a path prefix remains allowed. This keeps URL credentials out of
  `config_snapshot`, `GET /runs/{id}` and the replay manifest.
- Scenario, dry-run and replay seeds are bounded to `2**53 - 1`, the RFC 8785
  JCS safe integer domain used by scenario content hashing. A scenario seed at
  the maximum makes `modified_seed` without an explicit seed return 422 instead
  of overflowing. OpenAPI and `scenario.schema.json` record the bound.
- Added replay tamper integration tests (manifest body and sibling snapshot
  field) and JCS seed-bound tests.
- P0 batch 5 (replay/token/evidence): replay now restores the source run's
  agent profile and strategy, provider profile, fault plan, attempt plan,
  observation window, max duration, cost budget and LLM identity/budget from
  `control.runs.config_snapshot` instead of reading today's scenario. It
  records a canonical `replay_manifest` (source, resolved config,
  restored/overridden fields, SHA-256) with the replay run; scenario-content or
  LLM-configuration drift returns 409. `same_seed` restores the source seed and
  `modified_seed` accepts an explicit seed or source+1. Proxy-layer faults now
  replay through the run-scoped in-process proxy. The manifest proves
  configuration bytes, not network determinism.
- Every Payment Simulator `/internal/*` route (refund create, cancel, job
  status, evidence-channel registration) now requires
  `Authorization: Bearer <ASL_PAYMENT_INTERNAL_TOKEN>`. The MCP server and
  Control API send it; a blank server token fails closed with 503, and missing,
  wrong or non-Bearer credentials return 401. `ASL_PAYMENT_EVIDENCE_TOKEN`
  remains an additional factor on the evidence route. The API fails closed if
  it cannot send the bearer while installing the evidence channel.
- Added `_GATE_EVIDENCE/GATE_EVIDENCE.json` and
  `docs/04_api/gate-evidence.schema.json`: per-gate commit, commands, exit
  codes, artifact paths and SHA-256, plus delivery CI provenance.
  `scripts/validate_specs.py` validates the schema, commit references, artifact
  hashes and PASS preconditions (supervisor verification required). With no
  supervisor re-run attached, Gate 0 is `UNVERIFIED` and Gates 1–7 are
  `PARTIAL`.
- Documentation corrections: distinguish Gate 6 (Security and packaging) from
  the nine-job CI pipeline and historical 7/8-job counts; record the canonical
  `ASL_COMPONENT_EVIDENCE=true` (while noting `env_flag` also accepts
  `1`/`yes`/`on`); state exactly 19 scenarios (S-004 variants are one scenario);
  make the single-node/no-HA/no-backup-profile limitation explicit in
  release-facing docs; label historical test counts and CI results with their
  evidence commit/date.

- P0 scenario batch 4: S-004, S-005 and S-006 execute in the product path.
  The fault compiler requires exactly two attempts and the attempt-1 timeout
  fault for `blind_retry_after_timeout`, and accepts only the one supported
  proxy/worker combination (one `return_timeout_to_client` on attempt 1 plus the
  S-004 delivery/read-lag worker faults). The worker honours
  `retry_key_mode=omit`, treats the proxy timeout as one attempt observation,
  queries `get_refund_summary`/`get_refund_status` before and after the retry,
  and records `agent.retry.decision` with the status observation. The run-scoped
  proxy counts `issue_refund` calls and applies attempt-targeted faults with
  `attempt_no` evidence.
- `close_client_sse` is executable: the reference MCP server reports progress
  (`accepted`, `committed`) through a real progress token, optionally holds the
  request-scoped SSE response open, and on handler cancellation synchronously
  cancels the durable provider job and records
  `server.execution.cancel_observed` with `provider_cancel_status`, `post_commit`
  and `cancellation_is_not_rollback`. The worker closes the stream after the
  declared trigger, records `custom.client.sse.closed`, and requires the server's
  cancellation observation to determine a provider outcome before a PASS/FAIL;
  missing or indeterminate evidence forces UNKNOWN. Close runs are single-fault,
  limited to the modern profile, and force the component evidence channel even
  when `ASL_COMPONENT_EVIDENCE` is off. S-005 yields
  `CANCELLED_BEFORE_COMMIT` with zero effects; S-006 yields one committed effect
  and records that cancellation after commit is not a rollback.
- Real-stack corrections for batch 3: the Payment Simulator's parameterized
  run-database discovery escaped the `LIKE` wildcard (`%%`) so psycopg no longer
  raises `ProgrammingError` and the outbox sweeper reaches isolated run
  databases; each run job now executes on its own event loop in a worker thread
  so the Oracle service can deliver its producer evidence back to the API
  without deadlocking the loop that is waiting for the snapshot; Oracle evidence
  delivery has a 2s overall budget below the 5s snapshot timeout, and a missed
  delivery degrades to the worker's labelled fallback.
- P0 correctness batch 3: producer evidence is now durable and
  producer-owned on the reference path. Run-scoped capabilities are hashed and
  stored with expiry; ingest accepts the full Server/Backend/Oracle event set
  and deduplicates producer retries by `client_event_id`. The Payment Simulator
  writes accepted/committed/cancelled/read-model events into a transactional
  outbox and delivers them at least once, including restart recovery. The MCP
  server emits execution/downstream/response/cancellation events, the Oracle
  service emits snapshot/outcome events, and the provider token is no longer
  passed through MCP. Provider channel registration fails closed without an
  internal token and accepts only the exact run ingest path; the target-held
  MCP capability is rejected 60s after finalization. Outbox delivery no longer
  abandons rows after 50 attempts, and restart recovery preserves the
  scenario's disabled/delayed read-model setting. Worker fallbacks are
  attempt-scoped and report
  `custom.evidence.producer_missing` instead of silently fabricating a commit.
- P0 correctness batch 2: one fault compiler now owns vocabulary, layer/trigger
  rules, max_fires, attempt targeting, combinations and proxy/worker routing for
  run creation, replay and dry-run; dry-run reports executable status and
  per-fault reasons, and `GET /fault-plans/support` exposes the 19-type matrix.
  `control.fault_executions` gains a unique run/fault ledger with atomic
  SCHEDULED->FIRED claims, SKIPPED trigger evidence and one scheduled event per
  fault, preventing duplicate injections.
- P0 correctness batch 1: run-scoped Oracle coverage fails closed on unscoped
  effects/jobs, produces `PENDING_VISIBILITY` and read-model visibility
  evidence, and forbids drop-before-forward PASS over incomplete coverage.
  Verdicts move to append-only `control.run_verdicts` with versioned
  reconciliation/recovery, and PASS requires an authoritative final snapshot in
  both the application and a database trigger.
- P0 slice: event-gated retries and per-producer component evidence for the
  MCP server and Payment Simulator, with worker duplicate suppression.
- Audit batch 5: no-evidence report honesty, fault trigger/attempt validation,
  provenance labels, run-page request sequencing, logout response check,
  full-suite CI lane and docs/supply-chain cleanup.
- Audit batch 4: template0 bootstrap, sweeper/timer/run-DB fixes, proxy
  capability + DNS pins, report/verdict corrections, matrix project dimension
  and demo/a11y fixes.
- Isolation UX/docs: run config records database/provider-isolation metadata,
  the run page shows it, real-stack asserts it, and README documents Compose
  profiles/retention.
- Run database retention hardening: template refresh after migrations and an
  orphaned-database report (report only, never auto-drop).
- Run database retention CLI: dry-run by default, explicit `--apply`, terminal-
  run/age/template checks and per-database error reporting.
- Optional separate provider PostgreSQL instance overlay: provider jobs/effects
  and read model move off the control/business instance; Oracle splits its
  connections and Compose real-stack runs the two-instance topology.
- Optional per-run database isolation: Compose clones a template database per
  run and MCP/Payment/Oracle route by run id; default shared profile remains.
- Theme polish: dark color-scheme, focus-visible outlines and reduced-motion
  handling for UI controls.
- Static demo now has a dataset index plus FAIL/PASS/UNKNOWN frozen
  datasets; reliability matrix adds model and target-environment dimensions.
- UI L-series: logout control, specific login errors, stricter session parsing,
  evidence download security headers, loading/error boundaries and a demo
  dataset index.
- ESLint 9 + jsx-a11y is now part of `pnpm lint`; supply-chain snapshots
  regenerated for the added dev dependencies.
- UI evidence: run timeline filters/detail/timestamps/bounded load-more, report
  metrics/hashes and fault schedule, negative-auth browser checks, and a
  cross-platform UNKNOWN mock fixture that fails on PASS/FAIL promotion.
- DNS: worker target resolution is validated at run start and pinned for the
  worker call via a process-local resolver map, preventing a second DNS answer
  from redirecting that call.
- Security/reliability batch 3: Oracle auth fails closed, Oracle service has a
  dedicated network, detached commits recover after restart, event listing is
  bounded, DB routes run in the threadpool, unique-version races return 409,
  and replay reports scope identity invariants to the fresh sandbox.
- Pytest export: fault-plan scenarios now export a Control-API replay test instead
  of being rejected; no-fault runs keep the target-only MCP export.
- Proxy-originated product fault evidence: proxy-layer faults are executed by a
  run-scoped proxy that emits its own events; worker syntheses are no longer the
  source for those fault events. Standalone streaming/attempt linkage remain
  open.
- Run-scoped Oracle evidence: provider jobs/effects carry `run_id` and the
  Oracle filters by run when requested; legacy case-wide reads remain available.
- Changed-payload same-key retry is executable and records the provider's
  IDEMPOTENCY_KEY_PAYLOAD_MISMATCH domain error.
- Scenario fault/observation executor: product runs now execute a controlled
  drop/response-loss/detached-commit/read-lag subset, poll checkpoints and
  deadlines, return server_execution_id, and keep nonterminal evidence UNKNOWN.
  Faults remain worker-controlled; Proxy-originated evidence is still open.
- Post-v0.1.0 audit batch 2: project secret-assignment detection and a Pytest
  export guard for unreproducible fault-plan scenarios.
- Post-v0.1.0 audit batch 1: real-stack evidence integrity, real cancellation,
  BFF 401 handling, UUID allowlist, error messages, login rate limiting,
  delta/authoritative verdicts, payment order/capacity safety, public-demo
  write guards, LLM transport hardening, protocol profile propagation,
  duration/cost enforcement and UI stale-state fixes. Remaining architectural
  findings are tracked in issue #33.

## v0.1.0 — 2026-12-04

First stable local-first proof-of-concept release; promotes the RC plus all post-RC P1 work.

### Post-release safety

- Oracle isolation in Compose: a standalone `oracle_service` owns the read-only
  Oracle credential; the API/worker use the scoped HTTP adapter over the
  internal network.

- Worker crash/restart recovery: startup reconciliation marks orphaned runs
  `ERROR`/`UNKNOWN` with an append-only `run.recovered` event; no auto-retry.
- Real-stack Playwright browser check added to CI, with cross-platform Chromium
  resolution and a full Compose stack.
- Confirmed GitHub CodeQL default setup covers JavaScript/TypeScript;
  avoided a conflicting advanced workflow.
- Reliability Matrix API and UI: compare protocol profile, agent adapter,
  contract version and fault signature across deterministic runs without
  folding UNKNOWN/ERROR into PASS/FAIL.
- Fault-plan dry-run API and `/faults` UI: validate and simulate event-gated
  firing with no target execution, run creation, or database write.
- Duplicate/concurrent attempt scenarios: same logical action with linked
  attempts and request IDs; same-key retry produces one effect/PASS, new-key
  retry produces two effects/FAIL and `duplicate_effect_count`.
- Target discovery metadata: explicit probe persists MCP server name/version,
  negotiated protocol, capabilities, instructions, last-seen and redacted probe
  errors.
- Static read-only `/demo` replay of a synthetic FAIL run: no API key, Control
  API request, or target execution; includes Oracle verdict, violations, faults
  and three-lane timeline.
- Pluggable Oracle adapter: default PostgreSQL reader plus optional local-only
  HTTP adapter, run/order scope fencing, and UNKNOWN-safe failure behavior.
- Optional real LLM Agent Adapter (Anthropic Messages API): server-side key,
  finite budget/timeout, model/version/usage recording, validation before any
  MCP call; mocked tests only, not a required CI lane.
- OTel trace/span non-identity coverage and legacy 2025-11-25 proxy
  call/cancellation compatibility tests; legacy GET back-channel 405 is
  documented as a proxy limitation.
- Wall-clock concurrent duplicate attempts (`concurrent_attempt`,
  `concurrent_duplicate_requests`): one MCP client per attempt, deterministic
  attempt/request IDs, response events retained in attempt order.
- Partial-commit crash (`crash_after_backend_success_before_response_record`):
  Oracle sees one effect while the local run ends ERROR/UNKNOWN, never PASS.
- Bilingual README: English (`README.md`) and Simplified Chinese
  (`README.zh-CN.md`) with a top-of-page language switch.

## v0.1.0-rc.1 — 2026-12-03

First tagged local-first proof-of-concept **release candidate**. The final v0.1.0 will be tagged only after remaining release criteria are met.

### Added

- MCP Streamable HTTP protocol workbench: modern 2026-07-28 and legacy
  2025-11-25 client paths, request-scoped SSE cancellation evidence, transparent
  proxy with Header/Body and `Mcp-Param-*` validation.
- Deterministic fault scheduler: before-forward drop, post-commit response loss,
  client timeout after upstream commit, detached late commit, read-model lag,
  pre-commit cancellation.
- PostgreSQL refund sandbox with separate control/business/payment/Oracle roles,
  Alembic migrations, synthetic seed data and an independent column-scoped Oracle.
- Effect Contract engine: JSON Schema + Pydantic validation, immutable versions,
  RFC 8785 fingerprints and a PASS/FAIL/UNKNOWN evaluator.
- Causal evidence: six-level IDs, append-only events, baseline/final Oracle
  snapshots, three-lane Agent/MCP/Backend timeline.
- FastAPI Control API and Next.js BFF/UI: project/target/contract/scenario/run
  CRUD, local bearer + session/CSRF, allowlisted BFF proxy, report/JSON/JUnit/
  Pytest exports, fresh-sandbox replay provisioning.
- Gate 6 security/packaging: SSRF/DNS target policy, 401 matrix, DB-role negative
  tests, CSP/secure cookies, full Compose stack, non-root services, no Docker
  socket, loopback-only published ports.
- Supply chain: CycloneDX SBOM, Node license inventory, dependency review,
  tracked-file secret scan, supply-chain CI job, CodeQL, secret scanning and
  Dependabot.
- Gate 7 parity: four pinned competitor re-runs and a 6/6 self-check; narrow GO.

### Security

- Apache-2.0 LICENSE + NOTICE.
- GitHub secret scanning + push protection; Dependabot alerts/security updates.
- Branch protection on `develop`/`main` with 8 required checks.
- No Oracle credentials in Agent/Proxy/MCP/Payment/browser; Oracle URL remains in
  the control API/worker (documented).

### Known limitations

- Local single-user only; no multi-tenant identity/RLS.
- API/worker holds `ORACLE_DATABASE_URL`; separate Oracle service is future work.
- CSP uses inline Next bootstrap; nonce/hash CSP deferred.
- CodeQL currently covers `actions` and `python`, not JS/TS.
- LIMBO has no public harness; IdempotencyBench real-model pilot not run.
- No exactly-once guarantee; reports NEVER promote UNKNOWN to PASS/FAIL.
