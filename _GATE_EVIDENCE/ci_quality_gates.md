# CI quality gates, bots and testing strategy

**Date:** 2026-12-10
**Branch:** `feat/ci-quality-gates` (base `develop` `8098366`)
**Scope:** make CI the merge gate and add automated review bots, per the
standing direction that merges depend on CI passing and bots must review.
Not a Gate; Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `.coderabbit.yaml` (new): CodeRabbit was installed but reported “reviews are
  disabled for this base branch”. The config enables automatic reviews for PRs
  targeting `main`/`develop`, high-level summaries, and excludes raw evidence
  artifacts. All keys were checked against the published schema
  (`coderabbit.ai/integrations/schema.v2.json`).
- `.github/dependabot.yml` (new): weekly grouped updates for pip, npm,
  GitHub Actions and Docker.
- `.github/workflows/ci.yml`: the full-suite integration job now runs with
  coverage (`pytest-cov`, `--cov=services --cov=packages`), enforces
  `--cov-fail-under=<THRESHOLD>`, and uploads `coverage.xml` as an artifact.
- `pyproject.toml`/`uv.lock`: `pytest-cov>=6` added to the dev group (CI uses
  `uv sync --frozen`).
- `docs/05_plan/TESTING_STRATEGY.md` (new): TDD red-green-refactor loop, test
  markers/pyramid, exclusive-suite rule, CI jobs, merge criteria, bot policy
  and the flake policy.

## Verification


| Check | Result |
|---|---|
| YAML parse of all three configs | exit 0; integration steps include the coverage gate |
| `docker compose config --quiet` (both files) | exit 0 |
| Coverage baseline (full suite with `--cov`) | 86% (5388 statements, 738 missed); 480 passed in 706.85 s; gate set to 84% |
| `validate_specs.py` | ALL STATIC CHECKS PASSED |
| ruff / format / mypy | exit 0 |

## Limits

- Coverage is line coverage, not branch coverage; the threshold is set below
  the measured baseline to allow refactors, and should be raised over time.
- CodeRabbit activation also depends on the app's dashboard settings; the
  config file is necessary but the app must be enabled for the repository. The
  first PR after merge will show whether reviews start.
- A Jenkins pipeline was not added: GitHub Actions is this repository's CI/CD
  (the user allowed "Jenkins or something else"); duplicating the pipeline in
  an unhosted Jenkinsfile would be unverifiable.
- Dependabot PRs still go through the same CI and review gates; it does not
  auto-merge.
