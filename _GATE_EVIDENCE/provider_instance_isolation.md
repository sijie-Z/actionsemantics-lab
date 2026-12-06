# Separate provider PostgreSQL instance profile

**Branch:** `feature/provider-instance`
**Issue:** #33 isolation follow-up

## Design

`infra/compose.provider-isolated.yml` is an optional Compose overlay:

```bash
docker compose -f infra/compose.dev.yml -f infra/compose.provider-isolated.yml up -d --build --wait
```

It adds a second PostgreSQL instance (`postgres_provider`, separate volume) and
`migrate_provider`. The provider ledger, provider jobs and the read-model
projection live on that instance.

- Payment Simulator `PAYMENT_DATABASE_URL` points at `postgres_provider`.
- MCP server reads `business.refund_read_model` from the provider instance via
  `BUSINESS_READ_MODEL_DATABASE_URL`; business-case validation stays on the main
  instance.
- Oracle service keeps `ORACLE_DATABASE_URL` for `business.refund_cases` and
  reads provider jobs/effects/read-model from `ORACLE_PROVIDER_DATABASE_URL`.
- Per-run database isolation clones templates on both instances; API creates
  both databases. Replay copies its fresh sandbox to both.
- `postgres_provider` joins `asl-local` and `asl-oracle` only; it has no
  published port. Target services cannot reach the Oracle service, and the
  Oracle service can reach both PostgreSQL instances.
- CI compose validation covers the overlay, and real-stack CI starts it.

## Verification

```text
uv run pytest -q
181 passed in 135.05s

uv run pytest tests/integration/test_provider_instance_split.py -q
1 passed

uv run pytest tests/integration/test_compose_isolation.py -q
2 passed

uv run ruff check .
All checks passed!

uv run mypy services tests
Success: no issues found in 77 source files

docker compose -f infra/compose.dev.yml -f infra/compose.provider-isolated.yml config --quiet
exit 0
```

`test_provider_instance_split.py` inserts a committed provider effect in a
cloned database and proves the split Oracle sees it while the main connection
does not. Real-stack CI exercises the actual two-instance Compose topology.

## Limitations

- This separates the provider data plane from the control/business database,
  but the PostgreSQL processes are still local single-node instances; it is not
  a managed HA or cross-region failure domain.
- Run databases are retained; no retention/cleanup job is implemented.
- The base Compose file remains the single-instance profile for fast local runs.
MD
