# Development Pack Build Validation

**QA revision:** 2026-12-03 · Package 1.0.8  
**Latest product commits:** Gate 0–5 on `develop` (see `docs/IMPLEMENTATION_STATUS.md`)

## Automated checks executed

`python scripts/validate_specs.py` (dependencies in `scripts/requirements-validation.txt`) performs:

- Parse all JSON and YAML/YML files; reject duplicate YAML mapping keys.
- Validate JSON Schemas against Draft 2020-12 and validate canonical Contract, Scenario, Scenario Catalogue, Run Report and Run Event examples.
- Check JSONL event uniqueness, monotonic/contiguous sequence, Run ID and report-count consistency.
- Check OpenAPI 3.1 syntax, local references, Bearer security, `/health` opt-out, API-origin parity, Scenario create/persisted-schema parity, Run agent-profile override semantics.
- Check local relative Markdown links.
- Parse SVG previews and verify PNG files open.
- Check database schema/role grant invariants, Oracle column boundaries, append-only restrictions, local auth env vars and protocol header/cancellation wording.
- Check Oracle baseline/final/delta semantics and reject lifetime-only `effect_count` as a Run delta.
- Check unique backlog IDs/dependencies, risk IDs, canonical fault triggers, fingerprint vectors and package version.
- Parse Graphviz `.dot` when installed.
- Verify `MANIFEST.sha256` with `--check-manifest`.

## Runtime checks now executed

| Area | Status | Evidence |
|---|---|---|
| MCP SDK v2.3.0 modern/legacy, SSE cancel, progress | PASS | Gate 0, `_GATE_EVIDENCE/gate0_protocol.md` |
| Transparent proxy + Header/Body + `Mcp-Param-*` | PASS | Gate 2, `_GATE_EVIDENCE/gate2_faults.md` |
| PostgreSQL 17.6, Alembic, roles, seed, Oracle grants | PASS | Gate 1, `_GATE_EVIDENCE/gate1_db_oracle.md` |
| Deterministic faults, late commit/read lag, response loss | PASS | Gate 2 |
| Contract JSON Schema/Pydantic, RFC 8785 fingerprint, evaluator | PASS | Gate 3, `_GATE_EVIDENCE/gate3_contract.md` |
| Run/action/attempt/request/execution/effect IDs, append-only events | PASS | Gate 4, `_GATE_EVIDENCE/gate4_causal.md` |
| Control API CRUD, scripted run, timeline, JSON/HTML/JUnit report | PASS (backend) | Gate 5, `_GATE_EVIDENCE/gate5_e2e.md` |
| Next.js BFF/session/CSRF + workspace/run UI | PASS (mock + real-stack browser check) | Gate 5 UI, `_GATE_EVIDENCE/gate5_ui.md`; `_GATE_EVIDENCE/gate6_security.md` |
| Fresh-sandbox Replay + evaluator report + executable Pytest export | PASS | Gate 5, `_GATE_EVIDENCE/gate5_e2e.md` |
| Gate 6 SSRF/auth/DB-role/BFF/Compose security | PASS (local) | `_GATE_EVIDENCE/gate6_security.md` |
| Gate 7 six-step self-check | PASS 6/6 | `_GATE_EVIDENCE/raw/gate7_self_check.md` |
| Gate 7 competitor parity | DONE (narrow GO) | `_GATE_EVIDENCE/gate7_parity.md` |
| Supply chain / SBOM / secret scan / license | PASS | `docs/09_delivery/SUPPLY_CHAIN.md`; `DEPENDENCY_REVIEW.md`; `RELEASE_CHECKLIST.md` |
| Full local suite | PASS | 44 tests; `uv run pytest -q` |

## Not executed / not claimed

- GitHub Actions: **7/7 jobs green** on PR #2/#3 and `develop`; branch protection enabled on `develop`/`main` with the 7 checks required.

- Full Docker Compose app stack: not started; only PostgreSQL compose is exercised.
- Real LLM adapter, LIMBO/IdempotencyBench executions: not part of Gate 0–5; research only.
- Cross-container Oracle credential isolation and SSRF/cloud-metadata tests: Gate 6.
- GitHub branch protection/required checks: enabled after making the repository public; CodeQL/secret scanning not configured.

A successful static check does not imply runtime correctness. This repository is a partial implementation with Gate evidence, not a completed public product.

## Local CI parity

```powershell
.\scripts\ci.ps1
.\scripts\ci.ps1 -Integration
```

```bash
./scripts/ci.sh
./scripts/ci.sh --integration
```

The scripts run Ruff, format check, Mypy, unit/protocol tests, static spec validation and MANIFEST verification; `-Integration` adds the real PostgreSQL integration suite. `.github/workflows/ci.yml` mirrors this with a PostgreSQL 17.6 service.
