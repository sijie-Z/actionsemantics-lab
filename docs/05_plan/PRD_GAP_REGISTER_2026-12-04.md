# PRD gap register — 2026-12-04

This is an honest, PRD/Gate-based register of what is **not** finished. It is not
a release claim. Status references: `docs/05_plan/acceptance_gates.md`,
`docs/05_plan/GATE_MAP.md`, `docs/01_product/PRD_TRACEABILITY.md`, issue #33.

## Fixed foundations (for context)

- Gate 0–2 protocol/proxy/refund reference path; Gate 5 CRUD/run/report/UI;
  Compose stack; BFF auth; Oracle service isolation.
- CI delivery currently uses nine GitHub Actions jobs, including a two-instance
  real-stack Playwright run. Job count is delivery evidence only: Gate 6 is the
  Security and packaging checklist and is not defined by the number of CI jobs.
- Gate 7 competitor parity was run narrowly; no broad novelty claim.
- Per-run DB clone profile, separate provider PostgreSQL instance, Oracle
  business/provider split, run retention CLI, DNS pinning, proxy capability,
  report/verdict reconciliation, demo datasets and basic UI/a11y fixes are in
  the tree (PRs through #60).

## P0 — architecture/product gaps still visible to a user

1. **Fault plans compile through one validator; execution remains a controlled subset.**
   - PARTIAL (Batch 2, 2026-12-05). `services/faults/compiler.py` is the single
     source for fault vocabulary, required layer, trigger allowlist, `max_fires`,
     attempt targeting, combination rules and proxy/worker routing. Run creation,
     replay and dry-run all use it. `GET /api/v1/fault-plans/support` exposes the
     19-type matrix; dry-run now returns `executable`, per-fault `support` rows
     and reasons instead of implying a non-executable plan will run.
   - `control.fault_executions` is now used: one unique row per
     `(run_id, fault_id)`, with an atomic `SCHEDULED -> FIRED` claim,
     `SKIPPED` on an unobserved trigger, and one `proxy.fault.scheduled` event
     per inserted row. Duplicate worker/proxy delivery cannot inject twice.
   - DEFERRED (2026-12-12, product decision): a live event-driven scheduler is
     Post-MVP, not an open MVP gate. The deterministic scheduler plus
     `control.fault_executions` remain the shipped behavior. DONE (2026-12-10):
     the
     standalone proxy fetches a run's proxy fault from an authenticated control
     endpoint and applies `max_fires` per run/fault
     (`_GATE_EVIDENCE/proxy_run_fault_config.md`). S-004's two-attempt blind
     retry and S-005/S-006 `close_client_sse` now execute in the product path
     (Batch 4).
   - Refs: FR-020/021/025/029; `services/faults/compiler.py`,
     `services/worker/runner.py`, `services/proxy/app.py`,
     `docs/03_architecture/fault_capability_matrix.md`.

2. **Producer evidence is durable and producer-owned on the reference path; some paths remain fallback.**
   - PARTIAL (Batch 3, 2026-12-05). Component capabilities are durable, run-scoped and producer-scoped (hashed in `control.component_capabilities`, expiry instead of process memory); ingest accepts the full Server/Backend/Oracle event set and deduplicates retries by `client_event_id`.
     The Payment Simulator now writes accepted/committed/cancelled/read-model events into `provider.evidence_outbox` in the same transaction as the business change, and delivers them at least once, including after restart recovery. The MCP server emits execution-accepted, downstream, response-started and cancellation events. The Oracle service (or the in-process adapter wrapper) emits snapshot and outcome events. The provider token is no longer passed into MCP tool arguments; channel registration is restricted to the control ingest path and guarded by an internal token when configured.
     Server fallbacks are attempt-scoped and only used when no producer event exists; the provider final check is run-scoped for the logical action. A missing final provider event in component mode becomes `custom.evidence.producer_missing`, not a fabricated commit. The crash-after-backend-success path follows the same rule in component mode, so a late outbox delivery cannot duplicate a provider commit event.
   - DONE (2026-12-10): the standalone Compose Proxy streams run-scoped evidence and fetches run faults per request (`_GATE_EVIDENCE/proxy_evidence_ingest.md`, `_GATE_EVIDENCE/proxy_run_fault_config.md`), and proxy events carry request-record ids (`_GATE_EVIDENCE/proxy_request_correlation.md`).
   - DONE (2026-12-11): pre-job business rejections emit `custom.provider.effect.rejected` with `rejection_phase`, `job_created`, `effect_created`, rejection code and retryability, persisted outside the rolled-back business transaction (`_GATE_EVIDENCE/provider_pre_job_rejection.md`). A permanently failing channel now has exponential backoff, attempt/window budgets, dead-letter state, status metrics and authenticated manual replay (`_GATE_EVIDENCE/evidence_outbox_dead_letter.md`). DONE (2026-12-11): an operator can revoke one producer or the whole run immediately, with a transactional `security.component_capability.revoked` audit event and no automatic finalization-time revocation (`_GATE_EVIDENCE/capability_revocation.md`); the run detail exposes it behind an acknowledgement checkbox (`_GATE_EVIDENCE/capability_revocation_ui.md`). Remaining: Oracle evidence delivery is best-effort and reported, not outboxed.
   - Refs: FR-054/Gate 3–4; `docs/03_architecture/event_catalog.md`,
     `services/payment_simulator/app.py`, `services/mcp_refund_server/app.py`,
     `services/oracle_service/app.py`, `services/worker/runner.py`.

3. **Run-scoped Oracle coverage is fail-closed; physical isolation remains opt-in.**
   - PARTIAL (Batch 1, 2026-12-05). Run-scoped snapshots count unscoped
     effects/jobs and return UNKNOWN (`UNSCOPED_EFFECTS_PRESENT` /
     `UNSCOPED_JOBS_PRESENT`) instead of silently omitting them; foreign-run
     rows are reported separately and never counted. `PENDING_VISIBILITY` and
     read-model visibility are produced, and drop-before-forward cannot
     synthesize PASS over incomplete coverage.
   - DONE (2026-12-09): profile configuration now fails closed at startup; a typo
     no longer behaves as shared and `database` without an admin URL aborts
     instead of failing per run (`_GATE_EVIDENCE/run_db_profile_guard.md`).
     Compose, the product topology, already sets `database` in all services.
     DONE (2026-12-10): under `ASL_RUN_DB_PROFILE=database`, a missing or
     malformed run id no longer falls back to the shared database: the MCP
     business/read-model resolvers raise `RUN_DB_REQUIRED`, the Oracle reader
     returns UNKNOWN with that code, and payment refund creation returns 422
     (`_GATE_EVIDENCE/unscoped_write_guard.md`). The control database remains
     shared by design; the bare local/test default stays shared.
   - Refs: FR-044/Gate 4; `services/oracle/reader.py`,
     `services/worker/runner.py`.

4. **Verdicts are append-only versions; readers share the latest projection.**
   - FIXED (Batch 1, 2026-12-05). `control.run_verdicts` records
     version/reason/snapshot/watermark/contract hash/supersedes. Worker
     finalization, contract reconciliation and startup recovery append versions;
     `control.runs.result` is the projection of the latest version and report /
     run / matrix read it. A PASS without an authoritative final snapshot is
     downgraded and emits `custom.run.verdict_downgraded`; a database trigger
     enforces the same invariant for direct SQL writers.
   - DONE (2026-12-10): the run detail shows an append-only verdict history
     (`GET /runs/{run_id}/verdicts`; version, status, reason, issued) alongside
     the latest projection (`_GATE_EVIDENCE/verdict_history_ui.md`).
   - DONE (2026-12-11): when a worker-lost run's provider effect lands after the
     restart, the control plane appends a new verdict from a fresh Oracle read
     with a later watermark; the initial UNKNOWN version is preserved
     (`_GATE_EVIDENCE/late_commit_reconciliation.md`).
   - Refs: Gate 3/4; `services/worker/store.py`,
     `database/migrations/versions/0005_run_verdicts.py`,
     `services/api/reporting.py`.

5. **The full S-004 multi-attempt blind-retry strategy is now implemented.**
   - FIXED (Batch 4, 2026-12-05). `blind_retry_after_timeout` drives attempt 1
     through the run-scoped proxy timeout, queries `get_refund_summary` after
     the configured delay, retries only on eventual `NOT_VISIBLE` with
     `retry_key_mode=omit`, queries again after the retry, and leaves the final
     Oracle/contract reconciliation to record the two detached effects. Attempt
     targeting in the proxy counts `issue_refund` calls; per-attempt detached
     commit and read-lag faults are executable under this strategy. The worker
     verdict can be PASS for the arm's expected count and the API contract
     reconciliation then records FAIL with `MAX_EFFECT_COUNT_EXCEEDED`.
   - Refs: FR-025/026/028; scenario S-004;
     `tests/integration/test_batch4_scenarios.py`.

## P1 — correctness/security/operability gaps

6. **Managed failure domain / HA is not provided.**
   - Two PostgreSQL processes are local single-node instances; no replication,
     failover, backup/restore profile, or cross-instance attestation.
   - Run databases are retained; retention is an explicit CLI, not a scheduler.
   - Refs: NFR-008/014; `infra/compose.provider-isolated.yml`,
     `services/runtime/run_db_retention.py`. Managed HA is outside the
     single-node self-hosted MVP boundary; do not claim multi-node availability.

7. **Payment boundary identifies the API and MCP callers (2026-12-09).**
   - PARTIAL-improved: the payment service accepts per-service tokens
     (`ASL_PAYMENT_API_TOKEN`, `ASL_PAYMENT_MCP_TOKEN`), matches them in
     constant time and stores the caller identity on the request. Channel
     registration rejects every caller except the control API (403), so only
     the control plane can register evidence channels.
   - DONE (2026-12-10): rotation is supported by comma-separated token lists per
     caller, and `ASL_PAYMENT_REVOKED_TOKENS` is a deny list checked before
     matching (`_GATE_EVIDENCE/payment_token_rotation.md`).
   - DONE (2026-12-11): the legacy shared `ASL_PAYMENT_INTERNAL_TOKEN` is
     disabled unless `ASL_ALLOW_LEGACY_PAYMENT_BEARER=true`; Compose no longer
     supplies it and clients no longer fall back to it by default
     (`_GATE_EVIDENCE/legacy_payment_token_lockdown.md`). Tokens remain static
     bearer values; there is no API-driven rotation, expiry or mTLS. A holder of
     one service token can still call the shared refund/job routes, but only the
     API caller can register evidence channels. The network split remains a
     second, non-cryptographic boundary.
   - Evidence: `_GATE_EVIDENCE/payment_caller_tokens.md`; NFR-001/007;
     `services/payment_simulator/app.py`, `database/roles.sql`.

8. **Proxy/SSE scope is narrower than the PRD wording.**
   - Product runs with proxy faults use an in-process proxy. DONE (2026-12-10):
     the standalone proxy forwards the legacy GET back-channel and DELETE
     session termination transparently (no fault injection)
     (`_GATE_EVIDENCE/proxy_transport_passthrough.md`), and when configured with
     `ASL_PROXY_EVIDENCE_URL`/`ASL_PROXY_EVIDENCE_TOKEN`, the standalone proxy
     forwards `proxy.*` events for requests carrying `X-ASL-Run-Id` to the
     control event store through an authenticated internal ingest endpoint
     (allowlisted types, 4 KiB attributes, best-effort queue)
     (`_GATE_EVIDENCE/proxy_evidence_ingest.md`); unconfigured requests remain
     transparent-only.
   - Proxy event correlation records `attempt_no` for `issue_refund` calls
     (attempt targeting is enforced). DONE (2026-12-10): proxy events carry
     `mcp_request_record_id` derived from the explicit header or the JSON-RPC
     `params._meta` identity key, validated against the run, with a
     JSON-RPC-id fallback (`_GATE_EVIDENCE/proxy_request_correlation.md`).
     DONE (2026-12-11): harness identity moved out of business tool arguments
     into `params._meta`; the run-scoped capability is registered through an
     authenticated control channel (`_GATE_EVIDENCE/identity_side_channel.md`).
     DONE (2026-12-10): the
     internal run-proxy hop streams the proxy response instead of buffering it
     (`_GATE_EVIDENCE/run_proxy_streaming.md`).
   - FIXED (2026-12-09): non-object `params` are rejected with JSON-RPC -32602
     (HTTP 200) before forwarding and emit `proxy.request.rejected`
     (`_GATE_EVIDENCE/proxy_invalid_params.md`); `null` stays accepted as
     absent.
   - DONE (2026-12-11): an explicit run cancel now attempts to cancel the run's
     non-terminal provider jobs; a committed effect is not rolled back and the
     worker-crash path still does not auto-cancel
     (`_GATE_EVIDENCE/explicit_cancel_provider.md`). Proxy disconnect evidence
     for the direct-client SSE close path remains out of scope.
   - The modern request-scoped SSE close path is executed directly by the
     worker (no proxy); proxy disconnect evidence remains out of scope for that
     direct-client path.
   - Refs: FR-021/054; `services/proxy/app.py`, `services/proxy/evidence.py`,
     `services/api/app.py`, `services/worker/runner.py`.

9. **UI still has operational gaps.**
   - PARTIAL (2026-12-08 audit-residuals batch). The static demo now uses the
     same source→lane partition as the live Control API timeline (unknown
     producers fall into backend instead of being dropped), and the
     mock-backed browser check runs in the `node` CI job, covering anonymous
     redirect, a wrong bootstrap token, an upstream error state, the UNKNOWN
     fixture and the three-lane demo.
   - Cursor pagination FIXED (2026-12-08 diagnostics batch): the timeline API
     accepts `after_sequence`/`limit` and returns `has_more` /
     `next_after_sequence`; the run page loads further pages into the existing
     lanes with deduplication. The per-lane render cap still bounds DOM nodes.
   - FIXED (2026-12-08): a first-focusable skip link, per-route document
     titles, a polite route announcer and focus-to-main on client navigation
     are in place; workspace probe/create responses no longer reload or set
     state for a project that is no longer selected. DONE (2026-12-09): primary
     nav is labelled and marks the active section with aria-current, thead cells
     carry scope="col", and the workspace/run/matrix tables sit in horizontal
     scroll regions (`_GATE_EVIDENCE/a11y_depth.md`). DONE (2026-12-10): axe-core
     scans the workspace, run detail, login, demo and matrix pages in the browser
     check and fails on serious/critical WCAG 2 A/AA violations; scroll regions
     and raw-data blocks are keyboard-focusable (`_GATE_EVIDENCE/axe_a11y_scan.md`).
     A partial keyboard audit is automated (first Tab stops and visible focus,
     `_GATE_EVIDENCE/keyboard_audit.md`); a full keyboard audit and
     theme-contrast review remain open.
   - Refs: Gate 6/7 UI; `apps/web/app/**`, `apps/web/lib/allowlist.ts`,
     `apps/web/lib/lanes.ts`, `apps/web/tests/browser-check.mjs`,
     `_GATE_EVIDENCE/audit_residuals.md`.

10. **Replay semantics are now configuration-faithful; network determinism is not claimed.**
    - FIXED (Batch 5, 2026-12-05). Replay restores the source run’s agent
      profile/strategy, provider profile, fault plan, attempt plan, observation,
      max duration, cost budget and adapter/LLM identity. `same_seed` restores
      the source seed; `modified_seed` uses an explicit seed or source+1.
    - Proxy-fault replay now executes through the same run-scoped in-process
      proxy instead of being rejected.
    - Each replay stores a canonical `replay_manifest` with source, resolved
      configuration, restored/overridden fields and a SHA-256 digest. Scenario
      content or LLM configuration drift returns 409.
    - Remaining: replay still provisions a fresh sandbox and does not replay a
      historical HTTP request byte-for-byte; the manifest proves configuration
      bytes, not external-service determinism, and makes no exactly-once claim.
    - Refs: FR-068/FR-072; `services/api/app.py`,
      `services/api/replay_manifest.py`.

11. **Pytest export depth improved (2026-12-09).**
    - FIXED: the no-fault export now asserts the absolute contract maximum
      (`max_effects_per_action`) and the tool response status, in addition to the
      delta/amount checks; the fault-plan export now calls the persisted run's
      replay endpoint and asserts `replay_of_run_id`, so the source seed, fault
      plan/attempt plan, observation window and sandbox are restored.
    - Fault-plan export still requires a running Control API/token (inherent);
      the no-fault export remains target-only by design.
    - Evidence: `_GATE_EVIDENCE/pytest_export_depth.md`; FR-068;
      `services/api/export.py`.

12. **Matrix dimensions now match the UX spec (2026-12-09).**
    - FIXED: grouping adds `idempotency_policy` (experiment-arm key delivery,
      else retry key mode, else provider enforcement) and
      `reconciliation_policy` (experiment arm, else agent strategy). The fault
      signature includes each fault's `params` and `max_fires`; array order
      remains intentionally collapsed because the same fault set in a different
      order is the same scenario.
    - Evidence: `_GATE_EVIDENCE/matrix_dimensions.md`; FR-072;
      `services/api/repository.py`, `apps/web/app/matrix/page.tsx`.

13. **Docs/evidence still overstate acceptance in places.**
    - FIXED (2026-12-08). Gate 0–7 are now `PASS`/`SUPERVISOR_REVIEWED` in
      `_GATE_EVIDENCE/GATE_EVIDENCE.json` with independent supervisor artifacts;
      the release checklist no longer claims `UNVERIFIED`/`PARTIAL`. Gate 7 is
      a narrow GO with no broad novelty claim.
    - The gate evidence manifest records commit, command, exit code, artifact and
      SHA-256 per gate, but hashes prove current bytes only, not authorship or
      environment reproducibility.
    - Historical `_GATE_EVIDENCE/raw/github_ci.txt` covers PR #2 only; later
      CI outputs are tracked in issue #33, not stored per PR.
    - Dependency review and an AI reviewer are named as gates in older docs but
      are not configured.
    - Historical test counts
      (152/164/172/173/176/178/179/181/182/183/184/195/234/254/281) are
      point-in-time and require their evidence commit/date; unlabeled counts are
      not current release claims.
    - Refs: `docs/IMPLEMENTATION_STATUS.md`,
      `docs/09_delivery/CI_EVIDENCE.md`,
      `_GATE_EVIDENCE/GATE_EVIDENCE.json`, `_GATE_EVIDENCE/raw/`.

14. **Test coverage gaps remain.**
    - No real paid LLM call in CI (deliberate; mocked only).
    - S-004/S-005/S-006 now run in the real-stack Compose smoke
      (`_GATE_EVIDENCE/real_stack_sse.md`, `_GATE_EVIDENCE/real_stack_s004.md`);
      The workspace now exposes the fault-plan editor (restored from dead state),
      expected effect count and provider profile, and the real-stack check drives
      S-005/S-006 through the UI as well (`_GATE_EVIDENCE/ui_close_scenarios.md`).
    - The two-instance split test for Oracle uses a cloned database; the actual
      overlay is exercised by real-stack CI, not a focused unit/integration test.
    - FIXED (2026-12-09): `test_worker_process_crash.py` spawns the API as a real
      subprocess, starts a long detached-commit run, kills the process, restarts with
      startup recovery and asserts ERROR/UNKNOWN plus `run.recovered` (never PASS).
      See `_GATE_EVIDENCE/worker_process_crash.md`.
    - FIXED (2026-12-10): `test_compose_isolation.py` now resolves the merged
      Compose model with `docker compose config --format json` and asserts
      per-service token wiring, proxy evidence envs and provider-isolation
      routing (`_GATE_EVIDENCE/compose_merged_wiring.md`); hosts without Docker
      skip explicitly, and runtime behavior remains in the real-stack job.

## P2 — polish/documentation

- FIXED (2026-12-08): `control.runs.error_code` is populated on terminal failure
  paths (see `_GATE_EVIDENCE/diagnostics_batch.md`); it is a source-level code,
  not a user-facing error taxonomy.
- DONE (2026-12-10): observation settings (checkpoints, deadline,
  UNKNOWN-on-deadline) are visible and editable for every scenario, with
  client-side validation before the request
  (`_GATE_EVIDENCE/ui_observation_settings.md`).
- DONE (2026-12-11): observation settings are canonical and the deadline flag
  is an invariant: checkpoints are sorted/deduplicated before storage and
  hashing, the same values reach the config snapshot and executor, and
  UNKNOWN-on-deadline cannot be disabled in the UI or API
  (`_GATE_EVIDENCE/observation_invariants.md`).
- DONE (2026-12-10): `docs/09_delivery/RELEASE_NOTES_v0.3.0.md` records the
  current post-gate state and explicitly supersedes the historical v0.2.0
  notes where they differ. Older evidence screenshots remain historical by
  nature and are dated by their commits.
- `apps/web/AGENTS.md` is generated by Next and ignored; not a package artifact.
- DONE (2026-12-10): form controls are 16px (textareas 16px below 600px), and the
  browser check asserts this at a 390px viewport on login and workspace
  (`_GATE_EVIDENCE/mobile_form_controls.md`). A manual accessibility audit
  remains open; the checklist is `docs/05_plan/MANUAL_A11Y_AUDIT.md` (keyboard,
  NVDA/VoiceOver, forms, tables/timeline, dark-theme contrast, zoom and reduced
  motion). Automated axe now uses WCAG 2.0/2.1/2.2 A/AA tags and also scans the
  faults page; it is not a signed audit.

## How to use this register

When asking an external reviewer, give them:
1. this file,
2. `docs/01_product/PRD.md` and `docs/05_plan/acceptance_gates.md`,
3. issue #33 and the PRs through #55.

The honest summary is: the product is runnable and has a strong contract/Oracle
core, but it is **not** a complete implementation of the full fault matrix,
producer-originated evidence model, managed HA, or all Gate/PRD acceptance
claims.
