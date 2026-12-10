# Per-run database isolation profile

**Branch:** `feature/run-db-isolation`
**Issue:** #33 (physical isolation follow-up)

## Design

`ASL_RUN_DB_PROFILE=database` opts into one PostgreSQL database per control-plane
run. The database is cloned from `asl_run_template`, which is created after
migrations/seed by `scripts/bootstrap_db.py`. The template owner is the
dedicated `asl_run_admin_login` role (CREATEDB only); target services keep their
existing narrow roles.

- `services/runtime/run_db.py` derives `asl_run_<run uuid without dashes>` and
  swaps the database path in the configured URL.
- Control API creates the run database before starting the worker; replay also
  provisions its fresh sandbox inside the isolated database.
- MCP server, Payment Simulator and Oracle derive the same database from
  `run_id` (previously passed as `asl_run_id`, now in JSON-RPC `params._meta`);
  the default shared profile is unchanged.
- Detached-commit recovery scans the primary database plus all isolated run
  databases, so a restart can still commit due jobs.
- Compose enables the profile for migrate/api/mcp/payment/oracle.

## Verification

```text
uv run pytest -q
179 passed in 125.69s

uv run pytest tests/integration/test_run_db_isolation.py -q
1 passed

uv run ruff check .
All checks passed!

uv run mypy services tests
Success: no issues found in 77 source files

docker compose -f infra/compose.dev.yml config --quiet
exit 0
```

The integration test clones a template, proves the seed is present only in the
run database, runs an MCP/Payment refund with `asl_run_id`, asserts the Oracle
run snapshot sees one effect, and asserts the primary database remains at zero.

## Limitations

- Databases share the local PostgreSQL instance; this is physical data
  separation, not a separate failure domain or separate PostgreSQL instance.
- Run databases are retained for inspection; cleanup/retention is an operational
  policy, not implemented in this local profile.
- The default profile remains `shared`; Compose explicitly enables `database`.
