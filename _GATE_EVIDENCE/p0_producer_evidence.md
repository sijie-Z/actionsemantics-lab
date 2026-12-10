# P0 Batch 3 — producer evidence completion

**Branch:** `feat/p0-producer-evidence`
**Issue:** #33

## What changed

### Durable, producer-scoped evidence capabilities

- `control.component_capabilities` stores SHA-256 token hashes per
  `(run_id, producer)` with an expiry (default 24h). The API no longer keeps
  tokens in an in-process dict, so an API restart or a second API process does
  not invalidate a producer retroactively. The target-held `mcp_server`
  capability is additionally rejected 60s after run finalization
  (`ASL_MCP_CAPABILITY_TERMINAL_GRACE_SECONDS`); payment late-commit and Oracle
  evidence keep their expiry window.
- `POST /internal/run-events/{run_id}` now accepts the canonical Server,
  Backend and Oracle event set. The event type selects the producer; a token
  for one producer cannot append another producer's event.
- Producers may supply `client_event_id`; the unique
  `(run_id, source_component, client_event_id)` index makes retries idempotent.
  Duplicates return the original event id and do not consume a new sequence.
- `occurred_at` is preserved as producer time; `observed_at` remains collection
  time. The previous unconditional `EXPLICIT/HIGH` envelope was removed; link
  method and confidence are derived from actual linkage or supplied explicitly.
- A stale `mcp_request_record_id`, `attempt_id` or `logical_action_id` is
  recorded as `unlinked_*` in attributes and not applied, instead of losing the
  whole event to a foreign-key failure or attaching evidence to another run's
  records.

### Payment Simulator durable outbox

- `provider.evidence_channels` is installed by the control plane before
  dispatch. The provider token is stored only in the provider database and is
  never placed in an MCP tool argument. Channel registration fails closed
  without `ASL_PAYMENT_EVIDENCE_TOKEN` and accepts only the exact
  `/internal/run-events/{run_id}` path (Compose and the integration suite set
  the token).
- `provider.evidence_outbox` rows are written in the same transaction as the
  durable job (`provider.effect.accepted`), the effect
  (`provider.effect.committed`), cancellation
  (`provider.job.cancelled_before_commit`) and read-model refresh
  (`read_model.effect.visible`). No outbox row is written when the run has no
  evidence channel, and the response reports `disabled` rather than `queued`.
- A background flusher delivers pending rows in outbox order, retries failures,
  and records `attempts`/`last_error`. Delivery is at least once; ingest-side
  `client_event_id` deduplication absorbs a repeated POST. Rows are ordered by
  attempt count so a poison channel cannot starve fresh evidence, and each
  outbox post has a 1s timeout. Rows are not abandoned after a fixed attempt
  count; a permanently failing row retains `last_error` for inspection.
- The in-process detached-commit timer and the restart sweeper both use the
  same commit path, so recovery after a crash emits committed evidence.
- Read-model refresh has a durable `read_model_due_at` and a claim via
  `read_model_refreshed_at`, so a lost timer is finished by the sweeper without
  duplicate visibility events. `update_read_model` and `read_model_delay_ms`
  are persisted on the job so restart recovery honors the scenario's disabled
  or delayed visibility setting.
- Idempotent replays return `provider_evidence.status=duplicate` and do not
  enqueue a second event.

### MCP server producer events

- Emits `server.execution.accepted` at handler start,
  `server.downstream.accepted` or `custom.server.downstream.rejected` after the
  downstream response (including HTTP >= 400 rejection),
  `server.response.started` before returning, and
  `server.execution.cancel_observed` with a shielded delivery before re-raising
  `CancelledError`.
- `get_refund_summary` emits `read_model.query.completed` when given a run
  component capability.
- The evidence URL is taken from `ASL_COMPONENT_EVIDENCE_BASE_URL` when set;
  a supplied URL must pass the evidence host allowlist. The provider token is
  no longer accepted or forwarded.

### Oracle producer events

- The Oracle service accepts `x-asl-evidence-url` / `x-asl-evidence-token` and
  emits `oracle.snapshot.completed` and `oracle.outcome.classified` after the
  scoped query, using the snapshot's own `link_method`/`confidence` (including
  `UNKNOWN`) rather than hardcoding `CONTRACT`/`HIGH`. Failure is reported in
  `producer_evidence` and does not alter the snapshot or its outcome.
- In `postgres` mode the worker wraps the in-process adapter with
  `OracleEvidenceAdapter` and emits the same events with
  `provenance=oracle_query`.
- The Oracle database role remains SELECT-only; the evidence token only
  authorizes control-plane event appends.

### Worker fallback discipline

- Server fallbacks are attempt-scoped: two attempts can each have their own
  downstream event, while a retried producer POST is still deduplicated.
- A fallback is emitted only when no matching producer event exists in the
  database; the worker does not trust a target's `component_evidence_events`
  self-report to suppress its own observation.
- In component mode, a missing final provider event after a bounded wait
  (default 2s, `ASL_PRODUCER_EVIDENCE_WAIT_SECONDS`) produces
  `custom.evidence.producer_missing`; the worker does not fabricate a commit.
- The crash-after-backend-success path follows the same rule in component mode:
  a missing provider commit becomes `custom.evidence.producer_missing`, so a
  later outbox delivery cannot duplicate `provider.effect.committed`. The
  non-component crash fallback remains Oracle-derived and is labelled
  `producer_evidence=false`; `custom.worker.crash_after_backend_success` is
  attributed to the orchestrator rather than the MCP server.

### Proxy sink completeness

- The in-process run proxy now sends `proxy.header_body.mismatch`,
  `proxy.upstream.request.started` and `proxy.response.first_byte` to the
  control sink in addition to the events already forwarded.

## Verification

```text
uv run pytest -q --basetemp=.scratch/pytest/batch3-final-4
254 passed in 162.29s

uv run ruff check .
All checks passed!

uv run ruff format --check .
177 files already formatted

uv run mypy services tests packages
Success: no issues found in 96 source files
```

Focused evidence:

- `tests/integration/test_component_evidence_ingest.py` — producer ownership,
  duplicate `client_event_id` (including the concurrent race), producer time
  preservation, foreign/stale linkage, expired and finalized-run capabilities,
  invalid payloads.
- `tests/integration/test_provider_evidence_outbox.py` — inline commit,
  idempotent replay, cancel-before-commit, restart recovery, delivery retry,
  no-channel disabled behavior, per-run outbox conflict scope, read-model claim
  idempotency, disabled read-model recovery, and rejection of
  unauthenticated/non-ingest channel registration.
- `tests/integration/test_run_executor_faults.py::test_component_evidence_originates_from_mcp`
  — one component-reported event per producer plus Oracle and read-model
  evidence in a real run, with no spurious `producer_missing`.
- `tests/unit/test_mcp_producer_evidence.py` — cancellation evidence,
  non-JSON downstream rejection evidence, and the absence of a
  provider-capability argument in the MCP tool.
- `tests/integration/test_oracle_service.py` — Oracle-owned events (including
  snapshot link/confidence), and snapshot survival when evidence delivery
  fails.

## Real-stack corrections (2026-12-05)

The first CI real-stack run exposed two integration defects that unit and
in-process integration tests could not see:

- `services/payment_simulator/app.py::_candidate_database_urls` used
  `LIKE 'asl_run_%'` inside a query that also carried a bound parameter.
  psycopg parses a bare `%` as a placeholder marker and raised
  `ProgrammingError`, so the sweeper only scanned the primary database and
  provider outbox rows written to isolated run databases were never delivered.
  The pattern is now `asl_run_%%`; `test_per_run_database_clone_is_isolated`
  asserts that an isolated run database appears in the candidate list.
- The API ran each scenario job on its own event loop. The Oracle service
  delivers its two producer events synchronously inside `GET /snapshot`; those
  posts come back to the same API event loop, which was blocked waiting for the
  snapshot. The baseline and final snapshots therefore hit the 5s client
  read timeout and the run could not reach PASS. Background jobs now run on a
  dedicated loop in a threadpool thread (`_run_job_in_worker_thread`), so the
  API can serve the Oracle callback while the job waits. Oracle evidence
  delivery additionally has a 2s overall budget (1s per post, one attempt);
  expiry of that budget is reported as `evidence_budget_exhausted` and the
  worker appends its labelled fallback instead of extending the snapshot call
  past the caller's timeout.

Verification: `tests/integration/test_run_db_isolation.py`,
`test_oracle_service.py` and `test_provider_evidence_outbox.py` — 22 passed;
full suite 254 passed in 162.42s; ruff check/format, mypy (96 files), web lint,
build and 20 web unit tests pass.

## Honest limits

- The standalone Compose Proxy still has no per-run identity, fault delivery or
  evidence sink; only the in-process product proxy is covered.
- The Payment Simulator emits provider events for accepted/committed/cancelled/
  read-model transitions. **Superseded 2026-12-11:** a business rejection before
  a durable job now produces `custom.provider.effect.rejected` with
  `rejection_phase=pre_job` and `job_created=false`
  (`_GATE_EVIDENCE/provider_pre_job_rejection.md`).
- Provider delivery is at-least-once, not exactly-once. Duplicate commitment is
  prevented for injection and ingest evidence; the product still does not claim
  exactly-once business execution. **Superseded 2026-12-11:** a permanently
  failing channel now has exponential backoff, attempt/window budgets,
  dead-letter state, status metrics and authenticated manual replay
  (`_GATE_EVIDENCE/evidence_outbox_dead_letter.md`). Dead letters retain their
  payload and are never silently deleted.
- The target-held `mcp_server` capability is rejected 60s after finalization,
  but a malicious target can still append mcp_server evidence during that grace
  window (or before finalization); the verdict remains Oracle-based and is not
  changed by those events.
- Capability revocation is expiry-based; there is no explicit revoke endpoint.
  Tokens are random, run-scoped, producer-scoped and stored hashed.
- Oracle evidence delivery is best-effort and reported; it is not outboxed.
- In component mode the crash path records missing provider evidence instead of
  inventing a commit; a provider outbox event that arrives later is still
  appended by the ingest path and is not duplicated by the worker. The
  non-component fallback remains Oracle-derived and labelled; the run cannot
  become PASS on it.
