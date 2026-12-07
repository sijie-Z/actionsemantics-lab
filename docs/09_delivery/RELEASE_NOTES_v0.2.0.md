# ActionSemantics Lab v0.2.0

**Release date:** 2026-12-06
**License:** Apache-2.0
**Repository:** https://github.com/sijie-Z/actionsemantics-lab

This release promotes everything merged into `develop` after `v0.1.0`
(PRs #32–#62) to `main`. It is still a local-first, pre-production test
workbench: not a production multi-user service, not a complete MCP conformance
suite, and not an exactly-once guarantee.

## Highlights

- **Run isolation and retention**: opt-in per-run PostgreSQL database clones,
  explicit retained-database cleanup, and a separate provider PostgreSQL
  instance overlay.
- **Fault execution**: one compiler now owns fault vocabulary, routing and
  idempotency; `control.fault_executions` records one atomic row per run/fault;
  scenario faults execute through worker- or proxy-owned paths with observation
  windows and event gates.
- **Producer evidence**: durable hashed run/producer capabilities, a
  provider-side evidence outbox written in the business transaction, MCP
  execution/downstream/response events, and run-scoped Oracle evidence.
- **Replay**: the replay manifest is schema version 2 and seals the whole
  persisted replay snapshot; replay restores agent/provider/fault/attempt/
  observation/LLM configuration from the source snapshot; normal run snapshots
  carry a `snapshot_seal`; `same_seed` and `modified_seed` are explicit.
- **LLM replay semantics (ADR-005)**: model, sampling limits, pricing and cost
  budget come from the snapshot; the environment supplies only
  `ANTHROPIC_API_KEY` and the endpoint, which must match the recorded base URL.
- **Bounds and integrity**: scenario, dry-run and replay seeds are limited to
  the RFC 8785 JCS safe integer maximum (`2**53 - 1`), enforced by API models,
  OpenAPI/schema and database CHECK constraints (`ck_scenarios_seed_jcs`,
  `ck_runs_seed_jcs`).
- **Payment internals**: every Payment Simulator `/internal/*` route requires
  `Authorization: Bearer <ASL_PAYMENT_INTERNAL_TOKEN>`; blank configuration
  fails closed.
- **Security and platform**: Oracle isolated behind a local HTTP service,
  validated DNS pinning for worker calls, `ASL_LLM_BASE_URL` credential/query/
  fragment rejection, ESLint + jsx-a11y gate, supply-chain snapshot, and a
  schema-validated gate-evidence manifest.
- **UI and docs**: L-series UI/evidence polish, demo datasets, Reliability
  Matrix dimensions, theme/focus/reduced-motion fixes and a cross-platform
  UNKNOWN browser fixture.

## Verification at release

The Batch 6 tip (`ce5aa20`) recorded the following in
`_GATE_EVIDENCE/p0_batch6_replay_integrity.md`; counts are point-in-time
snapshots, not current claims.

- Python full suite: **361 passed** in 355.78s (4 warnings)
- Focused unit files: **77 passed**
- Replay/LLM/isolation/Gate 5 integration subset: **31 passed**
- `ruff check .` and `ruff format --check .`: pass (188 files formatted)
- `mypy services tests packages`: no issues in 103 source files
- `secret_scan.py`: 459 tracked files, no high-confidence patterns
- `supply_chain.py --check`: snapshot is current
- `docker compose -f infra/compose.dev.yml config --quiet`: exit 0
- `validate_specs.py --check-manifest`: all static checks passed (458 files)

The release branch and `develop → main` PRs are gated by the same nine required
checks: `lint`, `typecheck`, `test`, `integration`, `contract`, `compose`,
`node`, `supply-chain`, `real-stack`. The tag target is the merge commit on
`main`.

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
- [Batch 6 replay integrity](../../_GATE_EVIDENCE/p0_batch6_replay_integrity.md)
- [Batch 5 replay/token/evidence](../../_GATE_EVIDENCE/p0_batch5_replay_token_evidence.md)
- [Gate 7 parity](../../_GATE_EVIDENCE/gate7_parity.md)
- [Gate 6 security](../../_GATE_EVIDENCE/gate6_security.md)
- [Supply chain](SUPPLY_CHAIN.md)
- [Dependency review](DEPENDENCY_REVIEW.md)

## Known limitations

- Local single-user workbench; no multi-tenant identity/RLS.
- At the v0.2.0 release, Gate 0 was `UNVERIFIED` and Gates 1–7 `PARTIAL`
  because no independent supervisor artifact was attached. Superseded on
  2026-12-07: Gates 0–7 are now `PASS`/`SUPERVISOR_REVIEWED` with hashed
  artifacts in `_GATE_EVIDENCE/GATE_EVIDENCE.json`.
- Run snapshot seals are tamper-evident, not tamper-proof. The digest is
  unkeyed, so database write access could recompute or delete a seal; without an
  external anchor that cannot be distinguished from a legacy run (ADR-006).
- Legacy v1 replay manifests are accepted with manifest-level integrity only;
  their sibling snapshot fields were never sealed.
- Replay-of-replay chaining (Q9) and cross-`environment_profile`
  `target_override` semantics (Q10) are not defined or tested.
- Migration `0008_seed_jcs_bound` fails its preflight on legacy out-of-range
  seeds instead of rewriting recorded seeds; an operator must inspect and
  correct those rows before upgrading.
- A recorded non-default LLM endpoint must be configured as
  `ASL_LLM_BASE_URL` at replay time; the snapshot cannot redirect the API key.
- Real LLM behavior is mocked in CI; no live paid provider run is part of the
  release gate.
- All PostgreSQL processes are local single-node instances; there is no managed
  HA, failover, replication or backup/restore profile.
- Partial-commit crash is simulated at the worker boundary, not a real process
  kill; automatic reconciliation is not implemented.
- Legacy proxy does not implement GET back-channel/DELETE termination (405);
  POST request/response and cancellation are covered.
- LIMBO has no public harness; IdempotencyBench real-model pilot has not run.
- Reports never convert UNKNOWN to PASS/FAIL, and no exactly-once guarantee is
  made.
