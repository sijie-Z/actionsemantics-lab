# Release notes — v0.3.0 (2026-12-10)

This release marks the post-gate hardening pass: Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`, and the PRD gap register is closed for the
in-scope items. It supersedes the historical v0.2.0 notes where they differ.

## Product surface

- **MCP stateful-write lifecycle workbench.** Effect contracts, scenario
  authoring (fault plan, expected effect count, provider profile), scripted and
  replay runs, three-lane timeline, Oracle-backed verdicts, and the reliability
  matrix with idempotency/reconciliation dimensions.
- **UI.** The workspace fault-plan editor is restored (it was dead state);
  expected effect count and provider profile are first-class fields; S-005/S-006
  close scenarios can be created and run entirely through the UI.
- **Replay and sandboxing.** Fresh replay sandboxes use deterministic
  `CASE/ORDER/PAY-REPLAY-<suffix>` identifiers; export scripts drive the replay
  endpoint and assert absolute results.

## Reliability and protocol

- **Proxy.** Malformed JSON-RPC `params` are rejected with `-32602` before
  forwarding; the standalone proxy forwards legacy GET back-channel and DELETE
  termination; it streams run-scoped `proxy.*` evidence to an authenticated
  ingest endpoint, fetches a run's proxy fault from the control plane (cached,
  fail-open), and the internal run-proxy hop streams instead of buffering.
- **Correlation.** Proxy events carry `mcp_request_record_id` from an explicit
  header or the wire `asl_request_id`, validated per run, with a JSON-RPC-id
  fallback.
- **Recovery.** A real-process crash test kills the API after the provider
  accepted a call and asserts ERROR/UNKNOWN with `run.recovered`
  (`reason=worker_restart`), never PASS.

## Security and isolation

- Per-caller payment tokens (API/MCP/legacy) with channel scoping; comma-
  separated rotation and an `ASL_PAYMENT_REVOKED_TOKENS` deny list.
- Run-DB configuration fails closed at startup; under the `database` profile a
  missing or malformed run id no longer falls back to the shared database (MCP
  `RUN_DB_REQUIRED`, Oracle UNKNOWN, payment 422). Compose sets the database
  profile everywhere.
- Log redaction by formatting first, then redacting.

## Testing and CI

- Full suite: **541 tests**; line coverage **87%** with an **84% CI gate**.
- axe-core WCAG 2 A/AA scans (serious/critical) on workspace, run detail, login,
  demo and matrix; keyboard Tab-order/focus audit; 16px mobile form controls.
- Pre-commit hooks (ruff, secret scan, prettier); CodeRabbit and Dependabot
  configurations; CodeQL; the full GitHub Actions pipeline (lint, typecheck,
  unit/protocol, integration+coverage, contract, supply-chain, node, real-stack,
  compose).

## Known limits

- Bare local/test runs still default to the shared run-DB profile (Compose is
  the product topology and uses `database`).
- No mTLS, control-plane token rotation API, or token expiry.
- A manual screen-reader/keyboard and theme-contrast review remains open;
  automation covers the main paths.
- Provider-side cancellation of an abandoned delayed commit is not asserted;
  recovery reports UNKNOWN and reconciliation surfaces the effect.
- Out of scope: HA topology, Locus adapter, paid LLM calls in CI, Jenkins.

## Verification

See `docs/IMPLEMENTATION_STATUS.md` and `_GATE_EVIDENCE/` for per-batch commands,
results and reviewer artifacts; `MANIFEST.sha256` covers the release contents.
