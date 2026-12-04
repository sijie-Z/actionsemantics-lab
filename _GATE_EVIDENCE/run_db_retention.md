# Run database retention/cleanup

**Branch:** `feature/run-db-retention`
**Issue:** #33

## Design

Run databases are retained for inspection by default. Cleanup is an explicit
maintenance operation, never an implicit side effect of a run.

```bash
# dry run
python scripts/run_db_retention.py --days 14

# actually drop eligible databases
python scripts/run_db_retention.py --days 14 --apply
```

Eligibility is intentionally narrow:

- the control run is terminal (`COMPLETED`, `FAILED`, `ERROR`, `CANCELLED`
  or `UNKNOWN`);
- `finished_at` is older than the cutoff;
- the database name exactly matches `asl_run_<32 hex>`;
- only databases present on configured admin targets are considered;
- databases with no matching control run are reported as `orphaned`, never
  dropped automatically.

`asl_run_template`, active runs and non-run databases are rejected. Drops use
`WITH (FORCE)` only after selection. Control evidence (events, snapshots,
reports) is never deleted by this command.

Both the primary and provider-instance admin URLs are scanned when configured;
per-instance and per-database failures are returned in JSON and do not stop the
rest of the run. The template is recreated by bootstrap after migrations so new
runs cannot clone an old schema.

## Verification

```text
uv run pytest -q
182 passed in 284.04s

uv run pytest tests/integration/test_run_db_retention.py -q
1 passed

uv run ruff check .
All checks passed!

uv run mypy services tests
Success: no issues found in 80 source files
```

The test creates a run database, proves dry-run does not drop it, applies
retention, verifies the database is gone, and verifies the template is rejected.

## Limitations

- No scheduler is installed; operators run the command as a maintenance job.
- Orphan run databases without a control run row are not dropped automatically;
  they require manual review.
- Control evidence retention is independent of run-database retention.
MD
