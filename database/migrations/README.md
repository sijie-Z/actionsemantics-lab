# Database migration policy

The implementation uses **Alembic as the single source of truth for schema evolution**. `database/schema.sql` is a reviewed reference snapshot for the initial design; it must be reconciled into the initial Alembic revision (for example `0001_initial_schema.py`) and must not be executed alongside `alembic upgrade head` after migrations exist.

## Bootstrap requirements

1. Provision PostgreSQL; the Compose service starts an empty database and does not mount the SQL snapshot as an automatic init script.
2. Run `alembic upgrade head` using `MIGRATION_DATABASE_URL`, the dedicated local migration/bootstrap owner. This creates schemas and tables.
3. Run `database/roles.sql` once as that same owner, after tables exist, to create disposable application roles and apply grants. Replace placeholder passwords with generated local secrets before any shared use.
4. Start API, Worker, MCP Server, Payment Simulator and Oracle using their own least-privilege login roles.
5. Seed only synthetic data through versioned seed scripts.

## Migration rules

- Commit every Alembic revision and its downgrade (where safely possible).
- Review generated SQL before merging; generated migrations are not automatically trusted.
- Treat data migrations separately from schema migrations.
- Never put local passwords, API keys or HMAC secrets in migration files.
- Test upgrade from an empty database and upgrade from the previous released revision.
- `roles.sql` creates disposable local roles and applies table/column grants after the initial Alembic revision. If a deployment uses a different migration owner, explicitly configure default privileges for that owner. The runtime must not use the migration/bootstrap owner.
- Do not edit an already released migration; add a new revision.
