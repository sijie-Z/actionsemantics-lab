# Isolation UX/docs polish

**Branch:** `feature/isolation-polish`
**Issue:** #33

## What changed

- Run `config_snapshot` now records non-secret isolation metadata after the
  per-run database is provisioned:
  - profile (`database`)
  - database name
  - whether a separate provider instance is configured
- The run detail page shows an **Isolation** row when present; no credentials
  or admin URLs are exposed.
- Real-stack browser check asserts the Isolation row says
  `separate provider instance`, proving the metadata persists through the
  two-instance Compose topology.
- README (EN/ZH) documents:
  - per-run database default in Compose;
  - the provider-instance overlay command;
  - dry-run-first retention command and its safety scope.

## Verification

```text
uv run pytest -q
182 passed in 163.75s

uv run ruff check .
All checks passed!

uv run mypy services tests
Success: no issues found in 80 source files

pnpm lint
exit 0

pnpm --filter @asl/web test
exit 0

pnpm --filter @asl/web build
exit 0
```
