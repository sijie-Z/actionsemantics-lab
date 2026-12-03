# Release polish — 2026-12-03

**Final merge:** PR #10 → develop `f8cfa49`, PR #11 → main `40893e1`; 8/8 Actions green; CodeQL open alerts 0.
**Scope:** supply chain, secret scanning, CodeQL, release checklist, external benchmark feasibility.

---

## 1. Supply chain

Generated with `uv run python scripts/supply_chain.py --write`:

- Python SBOM: `docs/09_delivery/sbom/python.cdx.json` — CycloneDX 1.5, 41 runtime components.
- Node inventory: `docs/09_delivery/sbom/web-licenses.json` — 28 package entries after
  excluding OS-specific optional binaries.
- Human report: `docs/09_delivery/SUPPLY_CHAIN.md`.

Python licenses: MIT 21, BSD-3-Clause 10, Apache-2.0 4, PSF-2.0 2,
LGPL-3.0-only 2 (psycopg/psycopg-binary), MIT-0 1, Apache-2.0 OR BSD 1.
Node: MIT 18, Apache-2.0 6, ISC 2, BSD-3-Clause 1, CC-BY-4.0 1 (caniuse-lite).

Review decisions in `docs/09_delivery/DEPENDENCY_REVIEW.md`:

- psycopg / psycopg-binary LGPL-3.0-only: unmodified dynamic dependency; ship LGPL
  text/source offer with redistributed artifacts.
- sharp optional binaries (LGPL) and caniuse-lite (CC-BY): notices required.
- `httpx2-jsfetch` BSD-3-Clause from PyPI metadata.
- No AGPL/GPL/SSPL/BUSL dependency.

`uv run python scripts/supply_chain.py --check` passes locally; CI `supply-chain`
job passes on commit `37cb4ed` after the cross-platform snapshot fix.

## 2. Secret scanning

- Local: `uv run python scripts/secret_scan.py` → **267 tracked files, no
  high-confidence patterns** (then 274 after adding these docs).
- GitHub:
  - secret scanning: **enabled**
  - push protection: **enabled**
  - non-provider patterns / validity checks: unavailable or disabled on this plan
  - Dependabot alerts + automated security updates: **enabled**
- No token/private-key pattern found in tracked files.

## 3. CodeQL

- Default setup configured for `actions` + `python` (JS/TS not present in GitHub
  language stats at setup time).
- First analysis run `47113322986`: **success** (Analyze actions, Analyze python).
- One alert was raised: `py/clear-text-logging-sensitive-data` at
  `scripts/validate_specs.py:773`. The validator printed a config-key name in an
  error message; commit `82bbe96` removes the key from the logged message.
  Next CodeQL scan must confirm the alert is closed. If it remains, dismiss only
  after reviewing the SARIF data path and recording the reason.
- Branch protection requires the 8 checks; CodeQL is an additional PR signal, and
  the main scan after release shows **0 open CodeQL alerts**.

## 4. IdempotencyBench / LIMBO

- **IdempotencyBench** (`8d1c19c`): scripted harness actually run.
  - `python -I run_tests.py` → 46 tests OK.
  - `PYTHONPATH=src python src/harness.py` → 320 tasks, 180 IVR rows.
  - Key cells: timeout-after-commit/tool_retry/no mitigation IVR 1.0;
    idem_keys 0.0; agent_retry + idem_keys 1.0; runtime_receipts 0.0.
  - Real-model pilot not run (needs `ANTHROPIC_API_KEY`/budget).
- **LIMBO** (arXiv:2609.29095): no public code/data/harness link; not run.
- Notes: `docs/02_research/limbo_idempotencybench_feasibility.md`.

## 5. Repository hygiene

- Branch protection: `develop` and `main` now require 8 checks:
  `lint,typecheck,test,integration,contract,compose,node,supply-chain`.
- Release checklist: `docs/09_delivery/RELEASE_CHECKLIST.md`.
- Validator `all_files()` now prunes ignored directories with `os.walk`; this
  fixes a Windows access-violation when `.venv` contained a problematic symlink.
- MANIFEST regenerated (274 files at the implementation commit); final main is `40893e1`.

## 6. Limitations

- CodeQL does not yet analyze JS/TS because GitHub language stats did not list
  it; add a dedicated CodeQL workflow if TS coverage is required.
- GitHub secret-scanning non-provider patterns/validity checks are not available
  on the current plan.
- SBOM is a lockfile snapshot; no signed attestation/SLSA yet.
- Platform-specific optional binaries are reviewed manually in
  `DEPENDENCY_REVIEW.md`, not in the cross-platform inventory.
- CI logs host had intermittent TLS failures from this Windows host; release
  evidence records actual runs, not assumptions.
