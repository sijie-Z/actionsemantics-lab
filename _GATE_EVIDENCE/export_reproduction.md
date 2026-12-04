# Fault/observation Pytest export reproduction

**Branch:** `feature/export-reproduction`
**Issue:** #33

## What changed

- No-fault runs still export a target-only MCP pytest that asserts the Oracle
  delta.
- Runs with a Scenario fault plan now export a **Control-API replay test**:
  it creates the same persisted Scenario through `POST /api/v1/runs`, polls to a
  terminal state and asserts the same terminal result. This reproduces proxy
  faults, attempt plans and observation windows instead of rejecting them.
- The generated replay test reads `ASL_CONTROL_API_URL` and
  `ASL_CONTROL_API_TOKEN`; it does not contain the token.
- Fixed the generated single-call export's duplicate `import os`.
- Recovery test now checks its own stale run membership rather than assuming the
  shared integration database contains no other orphan.

## Verification

```text
uv run pytest -q
173 passed in 106.77s

uv run ruff check .
All checks passed!

uv run mypy services tests
Success: no issues found in 72 source files
```

The drop-before-forward test exports a fault-plan run, checks that the generated
source contains `ASL_CONTROL_API_URL`, and compiles it.

## Limitations

- The replay test requires a running local Control API and token; it is not a
  standalone target-only test.
- The reported `EXPECTED_RESULT` is the export-time result; a nondeterministic
  regression will fail the test by design.
