## Issue / Gate

- Closes: #
- Gate: Gate `<0-7>`
- Task: `ASL-____`
- Branch: `feature/ASL-____-<slug>`

## What changed

<!-- One paragraph. Name files/areas. -->

## Verification (exact commands + observed result)

Paste the command and the last lines of real output. A green checkbox without output is not evidence.

```text
$ uv run ruff check .
...
$ uv run ruff format --check .
...
$ uv run mypy services tests packages
...
$ uv run pytest -m "unit or protocol" -q
...
$ uv run pytest -m integration -q
...
$ python scripts/validate_specs.py --check-manifest
...
```

- [ ] Unit / protocol tests pass
- [ ] Integration tests pass (real PostgreSQL)
- [ ] Ruff check + format check pass
- [ ] Mypy passes
- [ ] `validate_specs.py` passes; MANIFEST is current
- [ ] Negative/security cases tested (401, role grants, allowlist, UNKNOWN handling)
- [ ] `docs/IMPLEMENTATION_STATUS.md` updated
- [ ] `_GATE_EVIDENCE/` evidence file added or updated

## Evidence

- Evidence file:
- Raw output:
- Commit:

## Invariants / security review

- [ ] No real payment/production system touched
- [ ] Oracle credentials never reach Agent/Proxy/browser
- [ ] No `UNKNOWN` converted to `PASS`/`FAIL`
- [ ] Money is integer minor units or Decimal
- [ ] Events remain append-only; no evidence UPDATE/DELETE
- [ ] No secrets/tokens in logs, HTML, reports, source maps or localStorage
- [ ] Default networking remains loopback/internal only

## Limitations / deferred

<!-- What this PR does NOT prove. Link OPEN_QUESTIONS.md if applicable. -->

## Rollback

<!-- Revert commit/branch; no destructive migration. -->
