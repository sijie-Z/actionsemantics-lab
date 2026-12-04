# Post-v0.1.0 audit fixes — batch 1

**Branch:** `fix/audit-critical`
**Issue:** #33
**Date:** 2026-12-04

## Fixed in this batch

- **H1 evidence integrity:** real-stack now waits for the exact headline `PASS`
  badge and Oracle `Final effects = 1`, not the static page sentence; screenshots
  are written to a CI-only path and uploaded only on success.
- **H2 cancellation:** `RunStore.start_run` no longer overwrites
  `CANCEL_REQUESTED`; the worker checks cancellation before/between attempts and
  finalizes `CANCELLED` with append-only evidence; the UI disables and relabels
  the Cancel button.
- **H3 auth loop:** BFF maps upstream 401 to `UPSTREAM_UNAUTHORIZED` 502 instead
  of a browser login redirect loop.
- **M3 malformed IDs:** BFF allowlist only accepts UUID-shaped run/contract/
  scenario IDs.
- **M4 error messages:** `ApiError` now carries the backend message/detail and UI
  surfaces it instead of numeric codes.
- **M5 rate limiting:** no longer trusts client X-Forwarded-For by default;
  expired buckets are pruned/capped; 429 includes `Retry-After`; successful login
  clears the bucket.
- **M6 evidence artifact:** real-stack artifact no longer reuses a tracked
  screenshot; upload runs only on success.
- **Verdict correctness:** worker uses baseline/final delta, authoritative
  terminal Oracle outcomes only, and emits neither committed nor rejected when
  evidence is UNKNOWN/IN_FLIGHT; report duplicate count uses delta.
- **Contract evaluator:** missing/non-terminal outcome, low confidence, or weak
  link method now returns UNKNOWN instead of PASS.
- **Transport failure:** sequential worker failures take a final Oracle snapshot
  and finalize ERROR/UNKNOWN, not ERROR/ERROR.
- **Payment safety:** authorization must match `order_id`; advisory lock
  serializes capacity/idempotency; existing idempotency is consulted before a
  fresh capacity rejection.
- **Public demo:** all write routes now reject when `ASL_PUBLIC_DEMO=true`.
- **LLM transport:** `trust_env=False`, no redirects, HTTPS required except
  loopback base URLs.
- **Protocol revision:** scenario profile selects legacy/auto MCP client and is
  recorded on generated events.
- **Unsupported fault plan:** `POST /runs` and replay now reject fault types that
  the product run path cannot execute instead of silently ignoring them.
- **Proxy hardening:** modern profile can require `MCP-Protocol-Version`;
  arguments take precedence over decoy top-level params; duplicate security
  headers are rejected; Base64 sentinels use strict validation; the package
  exports the strict builder.
- **Budgets/timeout:** worker runs under `asyncio.timeout(max_duration_seconds)`;
  LLM request budget is validated and applied; timeout ends ERROR/UNKNOWN.
- **Supply chain:** any DISALLOWED license fails the gate even with `--write`.
- **Events/report:** `run.recovered` added to the schema/catalog; JUnit renders
  CANCELLED as skipped; crash simulation no longer emits a contradictory
  downstream-accepted response event.
- **UI state:** matrix/runs only show empty state after a successful load;
  workspace clears stale project data and ignores stale responses; fault dry-run
  clears stale results on edits/failure.
- **Workspace scenario builder:** fault-plan JSON, target selector and
  scripted/llm adapter selector are now exposed; protocol profile follows the
  selected target. Demo/live timeline lane mappings are aligned and unmapped
  demo sources fail loudly.
- **Compose env names:** web origin/host variables now match `.env.example`.

## Audit findings still open

Blockers from the PRD audit requiring architectural/product decisions:
- execute Scenario fault plans/observation windows end-to-end;
- make causal evidence originate from Proxy/server/provider, not worker-synthesized events;
- expose late commit/read lag/changed-payload through the MCP product path;
- one authoritative verdict and run-scoped Oracle/case semantics.

Additional open findings are tracked in issue #33:
UI fault-plan builder/timeline completeness/demo datasets, proxy missing-version
rejection, detached-commit restart recovery, Oracle token fail-closed/network
isolation, DNS rebinding pinning, blocking async DB calls, event pagination,
status/bookkeeping inconsistencies, and docs/count corrections.

## Verification

```text
uv run pytest -q
162 passed

uv run pytest -m integration -q
72 passed

uv run pytest -m "unit or protocol" -q
90 passed

pnpm --filter @asl/web exec tsc --noEmit
exit 0

pnpm lint
All matched files use Prettier code style!
```

GitHub CI for this branch is pending; this evidence is local only.
