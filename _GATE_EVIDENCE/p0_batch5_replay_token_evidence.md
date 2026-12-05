# P0 Batch 5 — replay manifest, payment internal token, gate evidence

Date: 2026-12-05. Branch: `feat/p0-batch5-replay-token-evidence`.
All results are executor evidence from this checkout; no supervisor re-run is
attached.

## 1. Replay restores the source configuration

`POST /api/v1/runs/{run_id}/replay` previously rebuilt the replay from the
current scenario document, used a hard-coded 180 s timeout and rejected
proxy-layer faults. It now reads the source run's
`control.runs.config_snapshot` and restores:

- agent profile, strategy and strategy config;
- provider profile, fault plan and the compiled attempt plan;
- observation window, `max_duration_seconds`, adapter and cost budget;
- for LLM runs: provider, model, prompt version, tool-schema hash, sampling /
  timeout / pricing parameters and the enforced budget.

Fail-closed checks:

- missing or incomplete source snapshot → 409;
- scenario content hash or protocol profile changed → 409;
- agent strategy or fault plan no longer compiles to the source attempt plan →
  409;
- LLM model/prompt/tool-schema or a behavior-affecting parameter changed → 409.

Seed handling:

- `same_seed` reuses `control.runs.seed`; an explicit `seed` in that mode is 422;
- `modified_seed` uses the supplied seed or source seed + 1.

Proxy-layer faults are no longer rejected in replay mode. The API installs the
same run-scoped in-process proxy used by a new run and passes the proxy fault to
the worker. The replay run stores a canonical `replay_manifest` in
`config_snapshot`:

- `source` run/scenario/seed and a SHA-256 of the source snapshot;
- resolved replay configuration;
- sorted `restored` and `overridden` field lists;
- `manifest_sha256` over canonical JSON (sorted keys, compact separators).

`verify_replay_manifest` recomputes the digest and rejects tampering. The GET run
response exposes the manifest through `config_snapshot`.

Product tests: `tests/integration/test_run_executor_faults.py`
`test_replay_executes_proxy_faults_with_a_manifest`,
`test_replay_restores_source_config_and_modified_seed`,
`test_replay_rejects_a_stale_scenario_hash`; unit tests in
`tests/unit/test_replay_manifest.py`; Gate 5 end-to-end assertions extended.
The manifest proves configuration bytes, not external-service determinism.

## 2. Payment Simulator internal bearer

Every `/internal/*` route now depends on `require_internal_bearer`:

- blank `ASL_PAYMENT_INTERNAL_TOKEN` → 503 `PAYMENT_AUTH_NOT_CONFIGURED`;
- missing, wrong or non-Bearer `Authorization` → 401 with
  `WWW-Authenticate: Bearer`;
- valid bearer → route proceeds; the evidence route still additionally checks
  `ASL_PAYMENT_EVIDENCE_TOKEN` via `x-asl-internal-token`.

Callers updated: `services/mcp_refund_server/app.py` sends the bearer on refund
create, cancel and job status; `services/api/app.py` sends it when registering
the provider evidence channel and fails closed before the request if the token
is blank. Compose, `.env.example`, the integration fixture and direct test
callers are wired.

Tests: `tests/integration/test_payment_internal_auth.py` covers all four routes
for missing/wrong/malformed credentials (401), unset server token (503) and a
valid create/list/cancel flow. The existing evidence-channel test now checks the
bearer gate and the second-factor path.

## 3. Gate evidence manifest

Added `_GATE_EVIDENCE/GATE_EVIDENCE.json` and
`docs/04_api/gate-evidence.schema.json`. Each gate records status, full commit,
captured time, evidence Markdown, supervisor flag, commands with exit code,
artifact path and SHA-256. Delivery CI provenance records PR #2's seven-job
historical snapshot.

`scripts/validate_specs.py` now validates the manifest schema, exactly Gates
0–7, the commit reference inside each evidence file, artifact existence and
hashes, and PASS preconditions (supervisor verified, all exit codes 0, no
contradicting evidence text). With no supervisor re-run attached, Gate 0 is
`UNVERIFIED` and Gates 1–7 are `PARTIAL`; no gate claims PASS.

## 4. Documentation corrections

- Gate 6 is the Security and packaging checklist, not the nine-job CI pipeline;
  historical 7/8/9-job counts are labeled with their context.
- `ASL_COMPONENT_EVIDENCE=true` is the canonical Compose value; `env_flag` also
  accepts `1`/`yes`/`on`, so the older literal-only claim was corrected.
- The scenario catalog is exactly 19 scenarios, S-001–S-019; S-004's variants
  are one scenario.
- Release-facing docs state that all PostgreSQL processes are local single-node
  instances with no managed HA/failover/backup profile.
- Historical test counts and CI results carry their evidence commit/date and are
  not current release claims.

## Verification

```text
pytest -q → 309 passed in 189.35s
focused Batch 5 files → 66 passed in 2.88s; replay subset → 7 passed in 20.71s
ruff check . → All checks passed (exit 0)
ruff format --check . → 185 files already formatted (exit 0)
mypy services tests packages → Success: no issues found in 102 source files
secret_scan.py → 415 tracked files, no high-confidence patterns
supply_chain.py --check → snapshot is current
docker compose -f infra/compose.dev.yml config --quiet → exit 0
validate_specs.py --check-manifest → ALL STATIC SPECIFICATION CHECKS PASSED
```

Earlier full-suite runs exposed two pre-existing timing flakes:
`test_worker_recovery.py::test_recover_orphaned_running_run` (a second stale
QUEUED run swept in the same pass) and
`test_provider_evidence_outbox.py::test_restart_recovery_commit_writes_and_delivers_provider_evidence`
(the payment simulator's own 1 s sweeper can commit the injected job before the
explicit recovery call). The worker-recovery test passed in isolation and in the
final full run; the restart-recovery test now asserts durable job state and
outbox rows instead of requiring the explicit call to win that race.

Raw: `_GATE_EVIDENCE/raw/batch5_*.txt` (pytest, focused, ruff, mypy, validator,
secret scan, supply chain, compose).

## Honest limits

- These are integration product paths; the real-stack Compose smoke does not
  yet drive a replay or the payment token matrix.
- LLM replay is implemented and guarded against configuration drift, but no paid
  LLM replay was executed; its tests use the scripted path or unit-level checks.
  Replay still requires the process environment to hold an LLM API key, model and
  budget; the source snapshot alone is not sufficient.
- Source snapshots written before this batch lack `llm.base_url` (and older
  snapshots are otherwise incomplete), so LLM replay of those runs fails closed
  instead of silently substituting today's environment.
- The replay manifest proves the recorded configuration and its digest; the
  digest covers the manifest body, not every sibling `config_snapshot` field,
  and it does not prove network determinism, provider behavior or exactly-once
  execution.
- The gate evidence manifest proves artifact bytes and recorded commands, not
  who ran them; every gate remains PARTIAL/UNVERIFIED without a supervisor
  re-run.
- Payment internal auth is one shared static bearer with no rotation,
  revocation, per-service identity or mTLS.
