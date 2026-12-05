# ActionSemantics Lab v0.1.0

**Release date:** 2026-12-04
**License:** Apache-2.0
**Repository:** https://github.com/sijie-Z/actionsemantics-lab

This is the first stable local-first release of the MCP stateful-write lifecycle
and commit-boundary testing workbench. It promotes the `v0.1.0-rc.1` candidate
plus all post-RC P1 work. It is not a production multi-user service and does not
claim full MCP conformance or exactly-once execution.

## Highlights

- Modern 2026-07-28 and legacy 2025-11-25 MCP Streamable HTTP paths, including
  request-scoped SSE cancellation evidence.
- Protocol-aware proxy with strict header/body and `Mcp-Param-*` validation.
- Deterministic commit-boundary faults: before-forward drop, post-commit
  response loss, timeout-after-commit, detached late commit, read-model lag and
  pre-commit cancellation.
- Duplicate/concurrent attempts with linked attempt/request IDs:
  - same-key retry -> one effect/PASS;
  - new-key retry -> two effects/FAIL;
  - `concurrent_*` faults use wall-clock parallel MCP calls;
  - crash-after-backend-success leaves Oracle effect=1 but local UNKNOWN.
- Synthetic refund sandbox with separate DB roles and an independent,
  column-scoped Oracle; pluggable PostgreSQL or local HTTP Oracle adapter with
  run/order scope fencing.
- Effect Contract validation, RFC 8785 fingerprints and PASS/FAIL/UNKNOWN
  evaluator.
- Six-level causal IDs, append-only events, three-lane timeline.
- Control API + Next.js BFF/UI, JSON/HTML/JUnit/Pytest reports, fresh-sandbox
  replay provisioning, Reliability Matrix, fault-plan dry-run and `/faults` UI.
- Target discovery probe persists MCP server name/version, negotiated protocol,
  capabilities, instructions and last-seen.
- Static `/demo` replay of a synthetic FAIL run with no API key or target
  execution.
- Optional Anthropic Messages API LLM adapter with server-side key, finite
  budget/timeout, model/version/usage recording and pre-execution scope
  validation. Mocked tests only; not a required CI lane.
- Apache-2.0, full Compose stack, SSRF policy, 401 matrix, DB-role negative
  matrix, SBOM, secret scanning, Dependabot, CodeQL (actions/python/JS/TS) and
  a real-stack Playwright CI job.

## Verification at release

Recorded for the v0.1.0 release tag `d97975c` (2026-12-04) from the
release-readiness evidence. Counts are historical snapshots, not current claims.

- Python full suite: **152 passed** (90 unit/protocol + 62 integration) at the
  readiness snapshot; it was not re-run on the tag by this note
- Web tests: **19 passed** here; `release_readiness_v0.1.0.md` records 17 for a
  different snapshot — treat both as historical
- Gate 7 six-step self-check: **6/6**
- GitHub Actions: **9/9 required checks green** at release time; the only stored
  per-PR raw artifact is PR #2's seven-job snapshot in
  `_GATE_EVIDENCE/raw/github_ci.txt`, later runs are tracked in issue #33
- CodeQL open alerts: **0**
- Full Compose and clean-volume Compose stacks: healthy
- Real-stack Playwright browser workflow: **PASS** in CI

## Quick start

```bash
git clone https://github.com/sijie-Z/actionsemantics-lab.git
cd actionsemantics-lab
cp .env.example .env
docker compose --env-file .env -f infra/compose.dev.yml up -d --build --wait
```

Open `http://127.0.0.1:3000/login`, enter `ASL_UI_BOOTSTRAP_TOKEN`, and register
the Compose MCP target `http://mcp:58001/mcp` with environment `docker_compose`.

## Evidence

- [Gate map](../05_plan/GATE_MAP.md)
- [Implementation status](../IMPLEMENTATION_STATUS.md)
- [Release readiness](../../_GATE_EVIDENCE/release_readiness_v0.1.0.md)
- [Gate 7 parity](../../_GATE_EVIDENCE/gate7_parity.md)
- [Gate 6 security](../../_GATE_EVIDENCE/gate6_security.md)
- [Supply chain](SUPPLY_CHAIN.md)
- [Dependency review](DEPENDENCY_REVIEW.md)

## Known limitations

- Local single-user workbench; no multi-tenant identity/RLS.
- In Compose, the API/worker has no Oracle database credential; a separate
  `oracle_service` holds the read-only credential and is the only Oracle DB
  client. The in-process host adapter remains for non-Compose postgres mode.
  Every PostgreSQL process is a local single-node instance; there is no managed
  HA, failover, replication or backup/restore profile.
- CSP uses inline Next bootstrap; nonce/hash CSP is deferred.
- Real LLM adapter is implemented but no live paid provider run was made in CI.
- Partial-commit crash is simulated at the worker boundary, not a real process
  kill; automatic reconciliation is not implemented.
- Oracle `run_id` is scope metadata only because the synthetic provider ledger
  has no run_id column; DB filtering uses case + order_id.
- Legacy proxy does not implement GET back-channel/DELETE termination (405);
  POST request/response and cancellation are covered.
- LIMBO has no public harness; IdempotencyBench real-model pilot has not run.
- Reports never convert UNKNOWN to PASS/FAIL, and no exactly-once guarantee is
  made.
