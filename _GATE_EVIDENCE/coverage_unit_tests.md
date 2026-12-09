# Unit tests for evidence and run-database helpers

**Date:** 2026-12-10
**Branch:** `feat/coverage-unit-tests` (base `develop`, merged with `3300f30`)
**Scope:** raise tested surface in the weakest runtime modules, following the
testing-strategy/TDD direction and the CI coverage gate. Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `tests/unit/test_component_evidence_helpers.py` (new, 12 tests):
  `env_flag` truthy/falsey parsing, URL-safe unique token minting,
  hash/verify (including wrong token), TTL defaults/invalid values/clamping to
  60 s and 7 days, evidence host parsing (case, trailing dot, blanks,
  defaults), loopback detection, and `validate_evidence_url` acceptance and
  rejection (scheme, credentials, fragment, host allowlist, empty URL,
  surrounding whitespace, loopback without an allowlist entry).
- `tests/unit/test_run_db_helpers.py` (new, 12 tests): deterministic run
  database names (case/None/invalid UUID), shared vs database profile flags,
  `url_for_database` path replacement and `psycopg` driver normalisation
  (including query preservation), `database_url_for_run`, template URL,
  provider-instance flag, and the admin-URL error/normalisation.

Neither test touches a database; both run in the unit lane.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/unit/test_component_evidence_helpers.py tests/unit/test_run_db_helpers.py -q` | 24 passed |
| `uv run pytest -q --cov=services --cov=packages` | 514 passed, 4 warnings in 582.59 s |
| Coverage total | 87% (5485 statements, 725 missed), up from the 86% baseline |
| ruff / format / mypy | exit 0 |
| CI | runs the full suite and the new 84% coverage gate |

## Limits

- These are helper-level tests; database creation/drop paths in `run_db.py`
  and HTTP posting in `component_evidence.py` remain covered by integration
  paths (or not at all), not by these tests.
- Coverage is line coverage; branch coverage is not measured.
