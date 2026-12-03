# Dependency license review

**Snapshot:** 2026-12-03 · generated inventory: `docs/09_delivery/SUPPLY_CHAIN.md`
**SBOM:** `docs/09_delivery/sbom/python.cdx.json` + `web-licenses.json`

The inventory is generated from `uv.lock` and the pnpm workspace. This review
records the human decisions for the non-permissive/unknown entries. It is not
legal advice.

## Flagged entries

| Package | License | Decision / action |
|---|---|---|
| psycopg 3.3.9 / psycopg-binary 3.3.9 | LGPL-3.0-only | Accepted as an unmodified dynamically-loaded Python dependency. Ship the LGPL text and a source/relink offer in redistributed artifacts; do not statically relicense it. |
| @img/sharp-win32-x64 0.35.6 | Apache-2.0 AND LGPL-3.0-or-later | Optional Windows binary for Next image processing. Ship the LGPL notice with the web image; a Linux deployment uses its own platform binary. |
| caniuse-lite 1.0.30001829 | CC-BY-4.0 | Browser-support data. Preserve attribution in the dependency notice file; it is data, not project source. |
| httpx2-jsfetch 1.0 | BSD-3-Clause | Optional package not installed by `uv sync`; license read from PyPI metadata and pinned in `scripts/supply_chain.py`. |
| cffi 2.1.1 | MIT-0 | Permissive; no action beyond the standard notice. |
| cryptography 51.0.0 | Apache-2.0 OR BSD-3-Clause | Permissive alternative; choose Apache-2.0 for the notice. |

No AGPL/GPL/SSPL/BUSL/Commons-Clause dependency was found.

## Release actions

1. Include `LICENSE`, `NOTICE`, `SUPPLY_CHAIN.md` and the SBOM in release artifacts.
2. Include third-party license texts for LGPL/CC-BY entries in the packaged web image
   and container notice directory.
3. Re-run `uv run python scripts/supply_chain.py --write` after dependency changes;
   CI runs `--check`.
4. Re-run `uv run python scripts/secret_scan.py` and GitHub secret scanning before release.
5. If the project later becomes a hosted service rather than a distributed workbench,
   re-evaluate LGPL obligations with counsel.
