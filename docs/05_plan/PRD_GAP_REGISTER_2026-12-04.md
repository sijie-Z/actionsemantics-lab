# PRD gap register — 2026-12-04

This is an honest, PRD/Gate-based register of what is **not** finished. It is not
a release claim. Status references: `docs/05_plan/acceptance_gates.md`,
`docs/05_plan/GATE_MAP.md`, `docs/01_product/PRD_TRACEABILITY.md`, issue #33.

## Fixed foundations (for context)

- Gate 0–2 protocol/proxy/refund reference path; Gate 5 CRUD/run/report/UI;
  Compose stack; BFF auth; Oracle service isolation.
- Gate 6 CI has nine jobs, including a two-instance real-stack Playwright run.
  Gate 6 itself is the Security and packaging checklist; the nine jobs are the
  CI pipeline, not a second Gate definition.
- Gate 7 competitor parity was run narrowly; no broad novelty claim.
- Per-run DB clone profile, separate provider PostgreSQL instance, Oracle
  business/provider split, run retention CLI, DNS pinning, proxy capability,
  report/verdict reconciliation, demo datasets and basic UI/a11y fixes are in
  the tree (PRs through #55).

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
   - Remaining: a live event-driven scheduler; S-004's full two-attempt
     blind-retry combination; S-005/S-006 `close_client_sse`; standalone proxy
     per-run fault configuration.
   - Refs: FR-020/021/025/029; `services/faults/compiler.py`,
     `services/worker/runner.py`, `services/proxy/app.py`,
     `docs/03_architecture/fault_capability_matrix.md`.

2. **Causal evidence is now producer-backed in component mode, with fallbacks.**
   - With `ASL_COMPONENT_EVIDENCE=1`, the MCP server and Payment Simulator append
     `server.downstream.accepted` / `provider.effect.committed` through a
     per-run capability endpoint, and the worker skips its duplicate events.
   - Without that mode (including most unit tests), the worker records
     provenance-labelled fallback events. Crash/recovery paths still use
     Oracle-derived provider evidence.
   - Proxy-originated evidence exists only for the three in-process proxy faults;
     the standalone proxy does not feed the control event log per run.
   - Refs: FR-054/Gate 3–4; `docs/03_architecture/event_catalog.md`,
     `services/worker/runner.py`, `services/proxy/app.py`.

3. **Run-scoped Oracle coverage is fail-closed; physical isolation remains opt-in.**
   - PARTIAL (Batch 1, 2026-12-05). Run-scoped snapshots count unscoped
     effects/jobs and return UNKNOWN (`UNSCOPED_EFFECTS_PRESENT` /
     `UNSCOPED_JOBS_PRESENT`) instead of silently omitting them; foreign-run
     rows are reported separately and never counted. `PENDING_VISIBILITY` and
     read-model visibility are produced, and drop-before-forward cannot
     synthesize PASS over incomplete coverage.
   - Remaining: the default profile is still shared, so unscoped rows are
     detected but not eliminated; making per-run isolation the product default
     and removing direct/unscoped write paths remain open.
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
   - Remaining: the UI does not yet display verdict version/history; it reads the
     latest projection only.
   - Refs: Gate 3/4; `services/worker/store.py`,
     `database/migrations/versions/0005_run_verdicts.py`,
     `services/api/reporting.py`.

5. **The full S-004 multi-attempt blind-retry strategy is not implemented.**
   - Single-attempt detached commit/read lag and changed-payload retry work;
     retry after timeout with status polling, attempt-targeted simulated faults,
     and delayed commit across attempts are not a complete product path.
   - Refs: FR-025/026/028; scenario S-004.

## P1 — correctness/security/operability gaps

6. **Managed failure domain / HA is not provided.**
   - Two PostgreSQL processes are local single-node instances; no replication,
     failover, backup/restore profile, or cross-instance attestation.
   - Run databases are retained; retention is an explicit CLI, not a scheduler.
   - Refs: NFR-008/014; `infra/compose.provider-isolated.yml`,
     `services/runtime/run_db_retention.py`. Managed HA is outside the
     single-node self-hosted MVP boundary; do not claim multi-node availability.

7. **Payment boundary is network-isolated but unauthenticated.**
   - The Payment Simulator has no bearer auth; a process on `asl-payment`
     (MCP) can call `/internal/refunds` directly. The network split limits
     exposure but is not a cryptographic boundary.
   - Local default credentials remain fixed placeholders; roles.sql resets them
     on bootstrap.
   - Refs: NFR-001/007; `services/payment_simulator/app.py`, `database/roles.sql`.

8. **Proxy/SSE scope is narrower than the PRD wording.**
   - Product runs with proxy faults use an in-process, buffered proxy; the
     standalone proxy has no GET back-channel and does not stream product
     evidence into the control DB.
   - Proxy event correlation is run-level, not attempt/request-level.
   - Malformed `params` and some cancellation paths still return generic
     errors/500 or leave upstream cleanup incomplete.
   - Refs: FR-021/054; `services/proxy/app.py`, `services/api/app.py`.

9. **UI still has operational gaps.**
   - Event/timeline views are capped at 1000 rows; “show more” slices only the
     fetched page; no cursor pagination from the UI.
   - Per-route titles/route-announcer/focus management, skip link, full
     keyboard/a11y pass, theme contrast and stacked-table layouts are incomplete.
   - Some client requests (workspace probe/create) can still race a project
     switch; run detail now sequences, other forms do not.
   - Refs: Gate 6/7 UI; `apps/web/app/**`, `apps/web/lib/allowlist.ts`.

10. **Replay semantics are incomplete.**
    - Replay uses scenario seed/profile and a hard-coded timeout; it does not
      fully rebuild the original run’s agent override/budget/`replay_mode`.
    - Proxy-fault replay is rejected rather than executed.
    - Refs: FR-068/FR-072; `services/api/app.py`.

11. **Pytest export is honest but limited.**
    - No-fault export is target-only and ignores absolute contract maxima/tool
      status; control replay export asserts the report result but uses the run
      creation endpoint, not the replay/sandbox endpoint.
    - Fault-plan export requires a running Control API/token.
    - Refs: FR-068; `services/api/export.py`.

12. **Matrix dimensions are still incomplete versus the UX spec.**
    - Grouping includes project/protocol/adapter/model/environment/contract/fault
      signature, but not idempotency/reconciliation dimensions; fault
      parameters/order/max_fires are collapsed into the type signature.
    - Refs: FR-072; `docs/07_ui/ux_spec.md`,
      `services/api/repository.py`.

13. **Docs/evidence still overstate acceptance in places.**
    - Gate 0 status table says a supervisor re-run passed, but the supervisor
      artifact is not attached; the status table is executor-claimed.
    - Historical `_GATE_EVIDENCE/raw/github_ci.txt` covers PR #2 only; later
      CI outputs are not stored per PR.
    - Dependency review and an AI reviewer are named as gates in older docs but
      are not configured.
    - Several historical test counts (152/172/173/176/178/179/181/182/183) are
      point-in-time and not distinguishable without commit/date context.
    - Refs: `docs/IMPLEMENTATION_STATUS.md`,
      `docs/09_delivery/CI_EVIDENCE.md`,
      `_GATE_EVIDENCE/raw/`.

14. **Test coverage gaps remain.**
    - No real paid LLM call in CI (deliberate; mocked only).
    - No full S-004/S-005 product-path test.
    - The two-instance split test for Oracle uses a cloned database; the actual
      overlay is exercised by real-stack CI, not a focused unit/integration test.
    - Worker recovery test creates a stale row but does not start/kill a real
      worker.
    - `test_compose_isolation.py` parses YAML; it does not assert merged Compose
      runtime wiring beyond the real-stack smoke.

## P2 — polish/documentation

- `control.runs.error_code` is never populated; run error details live only in
  events.
- Observation settings are hidden in the UI when a fault plan is empty.
- Some demo/evidence screenshots and release notes are historical/contradictory.
- `apps/web/AGENTS.md` is generated by Next and ignored; not a package artifact.
- Theme/contrast and mobile form control sizing (iOS zoom) remain.

## How to use this register

When asking an external reviewer, give them:
1. this file,
2. `docs/01_product/PRD.md` and `docs/05_plan/acceptance_gates.md`,
3. issue #33 and the PRs through #55.

The honest summary is: the product is runnable and has a strong contract/Oracle
core, but it is **not** a complete implementation of the full fault matrix,
producer-originated evidence model, managed HA, or all Gate/PRD acceptance
claims.
