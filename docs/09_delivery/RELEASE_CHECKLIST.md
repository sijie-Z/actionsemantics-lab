# Release checklist

**Target:** local-first developer workbench v0.2.0 (post-v0.1.0 batches 1–6)
**Date:** 2026-12-06
**License:** Apache-2.0 (`LICENSE`, `NOTICE`)

## Repository state

- [x] Public repository: https://github.com/sijie-Z/actionsemantics-lab
- [x] Apache-2.0 LICENSE + NOTICE, package metadata, GitHub license detection
- [x] `develop` and `main` branch protection: PR required, force-push/deletion disabled
- [x] Required checks: `lint`, `typecheck`, `test`, `integration`, `contract`, `compose`, `node`, `supply-chain`, `real-stack`
- [x] GitHub Actions green on PRs and `develop`/`main`
- [x] GitHub secret scanning + push protection enabled (non-provider patterns / validity checks unavailable on this plan)
- [x] Dependabot alerts + security updates enabled
- [x] CodeQL default setup covers `actions`, `python` and `javascript-typescript`; open alerts = 0
- [x] CodeQL first analysis run observed (run 47113322986; `actions` + `python` success); one validator logging alert was fixed; after the main scan, open CodeQL alerts = 0
- [x] `supply-chain` and `real-stack` are the eighth/ninth required checks
- [x] Tag `v0.1.0-rc.1` as a GitHub pre-release
- [x] Final `v0.1.0` tag/release approved and created from `main`

## Supply chain

- [x] Python SBOM: `docs/09_delivery/sbom/python.cdx.json` (CycloneDX 1.5)
- [x] Node license inventory: `docs/09_delivery/sbom/web-licenses.json`
- [x] Generated inventory: `docs/09_delivery/SUPPLY_CHAIN.md`
- [x] Human review decisions: `docs/09_delivery/DEPENDENCY_REVIEW.md`
- [x] `scripts/supply_chain.py --check` passes locally
- [x] `scripts/secret_scan.py` passes locally
- [ ] Re-run both after any dependency update
- [ ] Ship LGPL/CC-BY notices with redistributed artifacts

Known flagged dependencies: psycopg / psycopg-binary (LGPL-3.0-only),
`@img/sharp-win32-x64` (Apache-2.0 AND LGPL-3.0-or-later), caniuse-lite
(CC-BY-4.0). See `DEPENDENCY_REVIEW.md`.

## Verification

```powershell
.\scripts\ci.ps1 -Integration
uv run python scripts/supply_chain.py --check
uv run python scripts/secret_scan.py
python scripts/validate_specs.py --check-manifest
```

- [x] Full Python suite: 183 passed (historical audit batch, merge `ddc51ac`, 2026-12-04; not a current release claim)
- [x] Gate 7 self-check: 6/6
- [x] Full Compose stack healthy
- [x] Clean-volume Compose stack healthy
- [x] Real-stack browser run PASS
- [x] GitHub Actions 9/9 required checks green on PRs and `develop` (historical; PR #2's seven-job snapshot is in `_GATE_EVIDENCE/raw/github_ci.txt`, later runs are tracked in issue #33)
- [x] Final release PR `develop` → `main` with 9/9 checks (release merge `d97975c`, 2026-12-04)
- [x] Web tests/build/lint green; `real-stack` Playwright job green

Post-release work after the v0.1.0 tag: batches 1–6 were merged into `develop`
and then `main` through PR #63 (`735692c`, 2026-12-06); see
`RELEASE_NOTES_v0.2.0.md` and issue #33.

## v0.2.0 release scope

- [x] Batches 1–6 merged into `main` (PRs #32–#63)
- [x] Version `0.2.0` in `pyproject.toml`, `package.json`,
  `apps/web/package.json`, `uv.lock`, service version constants and OpenAPI
- [x] `CHANGELOG.md` and `docs/09_delivery/RELEASE_NOTES_v0.2.0.md`
- [x] Release branch → `develop` PR #64: nine required checks green
- [x] `develop` → `main` release PR #65: nine required checks green
- [x] Tag `v0.2.0` from `main` (`8e55b3e`) and publish the GitHub release
- [x] Gate status recorded honestly: all gates 0–7 are `PASS` with independent
  supervisor artifacts (updated 2026-12-08; see `_GATE_EVIDENCE/GATE_EVIDENCE.json`)

## Release steps

1. Run the verification block above on the release commit.
2. Open a PR from the release branch to `develop`; required checks must be green.
3. Open `develop` → `main` release PR; required checks must be green.
4. Merge; verify GitHub license and CodeQL/secret-scanning status.
5. Attach or link `SUPPLY_CHAIN.md`, SBOM and Gate evidence in the release notes.
6. Record known limitations: local single-user, host-run Oracle adapter,
   CSP allows inline Next bootstrap, browser screenshot check is local/mock,
   no full MCP conformance claim, no exactly-once guarantee.
7. Verify `_GATE_EVIDENCE/GATE_EVIDENCE.json`: every Gate PASS has a full
   commit, command, exit code, artifact path and SHA-256; PASS also requires the
   independent supervisor re-run marker. As of 2026-12-08, Gates 0–7 are
   `PASS`/`SUPERVISOR_REVIEWED`.

## Known limitations added for v0.2.0

- Run snapshot seals are tamper-evident, not tamper-proof (ADR-006). The digest
  is unkeyed, so database write access could recompute or delete a seal.
- Legacy v1 replay manifests are verified at manifest level only.
- Replay-of-replay (Q9) and cross-`environment_profile` `target_override` (Q10)
  are not defined or tested.
- Migration `0008_seed_jcs_bound` fails its preflight on legacy out-of-range
  seeds; it does not rewrite recorded seeds.
- A recorded non-default LLM endpoint must still be configured as
  `ASL_LLM_BASE_URL` at replay time; the snapshot cannot redirect the API key.

## Known limitations at v0.1.0 readiness

- Optional real LLM lane is implemented and mocked; no real paid provider call
  was made in CI.
- LIMBO has no public harness; IdempotencyBench real-model pilot needs an
  API key/budget.
- Worker partial-commit crash is simulated after backend success, not an actual
  process kill; reconciliation/auto-retry is out of scope.
- Legacy GET back-channel/DELETE session termination are not proxied (405);
  POST request/response and cancellation are covered.
- Oracle run_id is recorded as scope metadata because the synthetic provider
  ledger has no run_id column; DB filtering uses case + order_id.
- All PostgreSQL processes are local single-node instances; there is no managed
  HA, failover, replication or backup/restore profile. Do not claim multi-node
  availability or a physical failure domain.
- No SBOM attestation/signed release.
