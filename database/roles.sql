-- Local reference grants. Run as the migration/bootstrap database owner AFTER Alembic
-- has created the schema. Re-run after each migration that adds a table or changes access.
-- Passwords below are disposable development placeholders; replace with generated secrets
-- outside local development. Never reuse these credentials elsewhere.
--
-- Least-privilege rules:
--   * control.run_events, control.oracle_snapshots, contracts, scenarios and artifacts are
--     append-only/immutable for the application role.
--   * provider.refund_effects is the authoritative append-only business effect ledger.
--   * only the Payment Simulator can write provider-side operational tables.
--   * Oracle has column-scoped SELECT only and cannot inspect HMAC/payload digests.

DO $$ BEGIN CREATE ROLE asl_control_rw NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN CREATE ROLE asl_business_writer NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN CREATE ROLE asl_payment_writer NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN CREATE ROLE asl_oracle_ro NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN CREATE ROLE asl_sandbox_writer NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN CREATE ROLE asl_sandbox_login LOGIN PASSWORD 'local-sandbox-only-change-me'; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
-- Creates only empty database clones from the fixed template; no application data access.
DO $$ BEGIN CREATE ROLE asl_run_admin_login LOGIN PASSWORD 'local-run-admin-only-change-me' CREATEDB; EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- Re-running this local bootstrap deliberately resets these disposable local passwords to
-- the values in .env.example. For shared/staging deployments, provision login roles and
-- passwords through a secret manager; do not run this reference script unchanged.
DO $$ BEGIN
    CREATE ROLE asl_control_login LOGIN PASSWORD 'local-control-only-change-me';
EXCEPTION WHEN duplicate_object THEN
    ALTER ROLE asl_control_login LOGIN PASSWORD 'local-control-only-change-me';
END $$;
DO $$ BEGIN
    CREATE ROLE asl_business_login LOGIN PASSWORD 'local-business-only-change-me';
EXCEPTION WHEN duplicate_object THEN
    ALTER ROLE asl_business_login LOGIN PASSWORD 'local-business-only-change-me';
END $$;
DO $$ BEGIN
    CREATE ROLE asl_payment_login LOGIN PASSWORD 'local-payment-only-change-me';
EXCEPTION WHEN duplicate_object THEN
    ALTER ROLE asl_payment_login LOGIN PASSWORD 'local-payment-only-change-me';
END $$;
DO $$ BEGIN
    CREATE ROLE asl_oracle_login LOGIN PASSWORD 'local-oracle-only-change-me';
EXCEPTION WHEN duplicate_object THEN
    ALTER ROLE asl_oracle_login LOGIN PASSWORD 'local-oracle-only-change-me';
END $$;

GRANT asl_control_rw TO asl_control_login;
GRANT asl_business_writer TO asl_business_login;
GRANT asl_payment_writer TO asl_payment_login;
GRANT asl_oracle_ro TO asl_oracle_login;
GRANT asl_sandbox_writer TO asl_sandbox_login;

-- Reset role attributes and remove cross-role memberships left by earlier local runs.
ALTER ROLE asl_control_rw NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS INHERIT;
ALTER ROLE asl_business_writer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS INHERIT;
ALTER ROLE asl_payment_writer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS INHERIT;
ALTER ROLE asl_oracle_ro NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS INHERIT;
ALTER ROLE asl_sandbox_writer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS INHERIT;
ALTER ROLE asl_control_login LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS INHERIT;
ALTER ROLE asl_business_login LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS INHERIT;
ALTER ROLE asl_payment_login LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS INHERIT;
ALTER ROLE asl_oracle_login LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS INHERIT;
ALTER ROLE asl_run_admin_login LOGIN NOSUPERUSER CREATEDB NOCREATEROLE NOBYPASSRLS INHERIT;
REVOKE asl_payment_writer FROM asl_control_login, asl_business_login, asl_oracle_login;
REVOKE asl_control_rw FROM asl_business_login, asl_payment_login, asl_oracle_login;
REVOKE asl_business_writer FROM asl_control_login, asl_payment_login, asl_oracle_login;
REVOKE asl_oracle_ro FROM asl_control_login, asl_business_login, asl_payment_login;

-- Remove any broader direct grants left on LOGIN roles by a previous local run. Effective
-- application permissions are inherited only from the four narrow NOLOGIN group roles above.
REVOKE ALL PRIVILEGES ON SCHEMA control, business, provider FROM
    asl_control_login, asl_business_login, asl_payment_login, asl_oracle_login;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA control FROM
    asl_control_login, asl_business_login, asl_payment_login, asl_oracle_login;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA business FROM
    asl_control_login, asl_business_login, asl_payment_login, asl_oracle_login;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA provider FROM
    asl_control_login, asl_business_login, asl_payment_login, asl_oracle_login;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA control FROM
    asl_control_login, asl_business_login, asl_payment_login, asl_oracle_login;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA business FROM
    asl_control_login, asl_business_login, asl_payment_login, asl_oracle_login;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA provider FROM
    asl_control_login, asl_business_login, asl_payment_login, asl_oracle_login;

-- Remove broader group grants from a previous local run before applying this policy.
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA control FROM asl_control_rw;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA control FROM asl_control_rw;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA business FROM asl_business_writer;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA business FROM asl_business_writer;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA provider FROM asl_payment_writer;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA business FROM asl_payment_writer;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA provider FROM asl_payment_writer;
REVOKE ALL PRIVILEGES ON business.refund_read_model FROM asl_payment_writer;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA provider FROM asl_oracle_ro;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA business FROM asl_oracle_ro;

GRANT USAGE ON SCHEMA control TO asl_control_rw;
-- Mutable control records. No application DELETE privilege: use explicit retention tooling.
GRANT SELECT, INSERT, UPDATE ON
    control.projects,
    control.targets,
    control.runs,
    control.logical_actions,
    control.attempts,
    control.mcp_requests,
    control.server_executions,
    control.fault_executions,
    control.component_capabilities
TO asl_control_rw;
-- Immutable or append-only records: SELECT + INSERT only.
GRANT SELECT, INSERT ON
    control.effect_contracts,
    control.scenarios,
    control.run_events,
    control.oracle_snapshots,
    control.run_verdicts,
    control.artifacts
TO asl_control_rw;
-- Current schema uses UUID defaults and defines no sequences. Do not grant blanket
-- sequence access; if a migration introduces a sequence, grant that exact sequence only.
-- Default privileges are fail-closed. Revoke any stale default ACL before granting SELECT.
ALTER DEFAULT PRIVILEGES IN SCHEMA control REVOKE ALL ON TABLES FROM asl_control_rw;
ALTER DEFAULT PRIVILEGES IN SCHEMA control REVOKE ALL ON SEQUENCES FROM asl_control_rw;
ALTER DEFAULT PRIVILEGES IN SCHEMA control GRANT SELECT ON TABLES TO asl_control_rw;

-- Reference MCP Server's local business records. It cannot write the provider ledger.
GRANT USAGE ON SCHEMA business TO asl_business_writer;
GRANT SELECT, INSERT, UPDATE ON business.orders, business.refund_cases TO asl_business_writer;
GRANT SELECT ON business.refund_read_model TO asl_business_writer;
ALTER DEFAULT PRIVILEGES IN SCHEMA business REVOKE ALL ON TABLES FROM asl_business_writer;
ALTER DEFAULT PRIVILEGES IN SCHEMA business REVOKE ALL ON SEQUENCES FROM asl_business_writer;
ALTER DEFAULT PRIVILEGES IN SCHEMA business GRANT SELECT ON TABLES TO asl_business_writer;

-- Payment Simulator owns provider-side effects and provider-side idempotency.
GRANT USAGE ON SCHEMA provider, business TO asl_payment_writer;
-- Authorization rows are fixture/bootstrap-owned and read-only to the simulator.
GRANT SELECT ON provider.payment_authorizations TO asl_payment_writer;
-- Durable jobs and key reservations transition state; they are never deleted by the app role.
GRANT SELECT, INSERT, UPDATE ON provider.refund_jobs, provider.idempotency_records TO asl_payment_writer;
-- The authoritative business effect ledger is append-only for the runtime role.
GRANT SELECT, INSERT ON provider.refund_effects TO asl_payment_writer;
-- Durable outbox and per-run channel configuration. The outbox sequence is the
-- only provider sequence the simulator may advance.
GRANT SELECT, INSERT, UPDATE ON
    provider.evidence_channels,
    provider.evidence_outbox
TO asl_payment_writer;
GRANT USAGE, SELECT ON SEQUENCE provider.evidence_outbox_id_seq TO asl_payment_writer;
-- Current reference schemas use UUID defaults otherwise. Payment Simulator
-- receives no blanket sequence privileges; future sequence access must be granted per exact object.
GRANT SELECT, INSERT, UPDATE ON business.refund_read_model TO asl_payment_writer;
ALTER DEFAULT PRIVILEGES IN SCHEMA provider REVOKE ALL ON TABLES FROM asl_payment_writer;
ALTER DEFAULT PRIVILEGES IN SCHEMA provider REVOKE ALL ON SEQUENCES FROM asl_payment_writer;
ALTER DEFAULT PRIVILEGES IN SCHEMA provider GRANT SELECT ON TABLES TO asl_payment_writer;

-- Oracle is deliberately read-only. It can inspect durable provider job state, authoritative
-- effect rows and the eventually-consistent read model, but not HMAC/payload digests or key records.
GRANT USAGE ON SCHEMA provider, business TO asl_oracle_ro;
GRANT SELECT (effect_id, refund_case_id, order_id, provider_payment_id, amount_minor, currency, provider_scope, provider_operation_id, run_id, committed_at)
    ON provider.refund_effects TO asl_oracle_ro;
GRANT SELECT (provider_operation_id, refund_case_id, order_id, provider_payment_id, amount_minor, currency, run_id, state, accepted_at, scheduled_commit_at, completed_at, completed_effect_id)
    ON provider.refund_jobs TO asl_oracle_ro;
GRANT SELECT ON business.refund_cases, business.refund_read_model TO asl_oracle_ro;

-- Default privileges are scoped to the role that runs migrations. Production bootstrap must
-- configure default privileges for its dedicated migration owner and explicitly review grants.
--
-- Known local single-user limitations (documented, not hidden):
--   * no RLS: control roles can read all projects; project_id is not a security boundary.
--   * asl_control_rw can INSERT evidence rows and UPDATE control.runs.result; append-only
--     prevents UPDATE/DELETE of evidence but does not make evidence tamper-proof.
--   * retention/purge is owner-operated; no application DELETE role exists.
-- These are accepted for the local single-user MVP and must be revisited before shared use.


-- Sandbox provisioning role: test-only INSERT-only scope for fresh Replay sandboxes.
-- Never grant this role to the Agent, Proxy, MCP server, Payment Simulator or Oracle.
REVOKE asl_sandbox_writer FROM asl_control_login, asl_business_login, asl_payment_login, asl_oracle_login;
GRANT USAGE ON SCHEMA provider, business TO asl_sandbox_writer;
GRANT SELECT ON business.refund_cases, business.orders, provider.payment_authorizations TO asl_sandbox_writer;
GRANT INSERT ON business.orders, business.refund_cases, provider.payment_authorizations TO asl_sandbox_writer;
ALTER DEFAULT PRIVILEGES IN SCHEMA provider REVOKE ALL ON TABLES FROM asl_sandbox_writer;
ALTER DEFAULT PRIVILEGES IN SCHEMA business REVOKE ALL ON TABLES FROM asl_sandbox_writer;
