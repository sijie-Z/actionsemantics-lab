-- ActionSemantics Lab initial PostgreSQL schema reference snapshot.
-- Implementation must translate/reconcile this baseline into Alembic revision 0001.
-- Once Alembic is active, apply migrations only; do NOT run this snapshot as a second schema writer.
-- Database is local test-only. Use separate service roles for control plane, payment simulator and read-only Oracle.
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE SCHEMA IF NOT EXISTS control;
CREATE SCHEMA IF NOT EXISTS business;
CREATE SCHEMA IF NOT EXISTS provider;

CREATE TABLE IF NOT EXISTS control.projects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    description TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS control.targets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES control.projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    target_type TEXT NOT NULL DEFAULT 'mcp_streamable_http',
    endpoint_url TEXT NOT NULL,
    protocol_profile TEXT NOT NULL CHECK (protocol_profile IN ('mcp-http-2026-07-28', 'mcp-http-2025-11-25')),
    auth_ref TEXT,
    environment_profile TEXT NOT NULL DEFAULT 'local' CHECK (environment_profile IN ('local','docker_compose','approved_staging')),
    approved_at TIMESTAMPTZ,
    server_name TEXT,
    server_version TEXT,
    protocol_version TEXT,
    capabilities JSONB NOT NULL DEFAULT '{}'::jsonb,
    instructions TEXT,
    last_seen_at TIMESTAMPTZ,
    last_probe_error TEXT,
    probe_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (environment_profile <> 'approved_staging' OR approved_at IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS control.effect_contracts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES control.projects(id) ON DELETE CASCADE,
    contract_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    operation TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    contract_json JSONB NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, contract_id, version)
);

CREATE TABLE IF NOT EXISTS control.scenarios (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES control.projects(id) ON DELETE CASCADE,
    target_id UUID NOT NULL REFERENCES control.targets(id),
    contract_id UUID NOT NULL REFERENCES control.effect_contracts(id),
    name TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    protocol_profile TEXT NOT NULL CHECK (protocol_profile IN ('mcp-http-2026-07-28', 'mcp-http-2025-11-25')),
    seed BIGINT NOT NULL CONSTRAINT ck_scenarios_seed_jcs CHECK (seed >= 0 AND seed <= 9007199254740991),
    scenario_json JSONB NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, name, version)
);

CREATE TABLE IF NOT EXISTS control.runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES control.projects(id),
    scenario_id UUID NOT NULL REFERENCES control.scenarios(id),
    state TEXT NOT NULL CHECK (state IN ('QUEUED','PREPARING','RUNNING','CANCEL_REQUESTED','FINALIZING','COMPLETED','FAILED','UNKNOWN','ERROR','CANCELLED')),
    result TEXT CHECK (result IN ('PASS','FAIL','UNKNOWN','ERROR','CANCELLED')),
    protocol_profile TEXT NOT NULL CHECK (protocol_profile IN ('mcp-http-2026-07-28','mcp-http-2025-11-25')),
    agent_adapter TEXT NOT NULL CHECK (agent_adapter IN ('scripted','llm')),
    model_provider TEXT,
    model_name TEXT,
    model_version TEXT,
    model_parameters JSONB NOT NULL DEFAULT '{}'::jsonb,
    seed BIGINT NOT NULL CONSTRAINT ck_runs_seed_jcs CHECK (seed >= 0 AND seed <= 9007199254740991),
    config_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    last_sequence BIGINT NOT NULL DEFAULT 0 CHECK (last_sequence >= 0),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    error_code TEXT,
    error_message_redacted TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS control.logical_actions (
    id TEXT PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES control.runs(id) ON DELETE CASCADE,
    operation TEXT NOT NULL,
    business_identity JSONB NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('CREATED','DISPATCHED','IN_FLIGHT','PENDING_VISIBILITY','COMMITTED','FAILED_CONFIRMED','CANCELLED_BEFORE_COMMIT','UNKNOWN')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS control.attempts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    logical_action_id TEXT NOT NULL REFERENCES control.logical_actions(id) ON DELETE CASCADE,
    attempt_no INTEGER NOT NULL CHECK (attempt_no > 0),
    status TEXT NOT NULL,
    idempotency_key_fingerprint TEXT,
    attempt_origin TEXT NOT NULL DEFAULT 'UNKNOWN' CHECK (attempt_origin IN ('AGENT','CLIENT_SDK','PROXY_FAULT','TEST_DRIVER','OPERATOR','UNKNOWN')),
    parent_attempt_id UUID REFERENCES control.attempts(id) ON DELETE SET NULL,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    UNIQUE (logical_action_id, attempt_no)
);

CREATE TABLE IF NOT EXISTS control.mcp_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    attempt_id UUID REFERENCES control.attempts(id) ON DELETE SET NULL,
    protocol_profile TEXT NOT NULL,
    jsonrpc_request_id JSONB CHECK (jsonrpc_request_id IS NULL OR jsonb_typeof(jsonrpc_request_id) IN ('string','number')),
    method TEXT NOT NULL,
    tool_name TEXT,
    header_method TEXT,
    header_name TEXT,
    headers_redacted JSONB NOT NULL DEFAULT '{}'::jsonb,
    body_fingerprint TEXT,
    request_started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    response_finished_at TIMESTAMPTZ,
    client_disconnect_at TIMESTAMPTZ,
    upstream_disconnect_at TIMESTAMPTZ,
    cancellation_observed BOOLEAN,
    protocol_violation_code TEXT
);

CREATE TABLE IF NOT EXISTS control.server_executions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    mcp_request_record_id UUID REFERENCES control.mcp_requests(id) ON DELETE SET NULL,
    component_name TEXT NOT NULL,
    phase TEXT NOT NULL,
    phase_started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    phase_finished_at TIMESTAMPTZ,
    cancellation_observed_at TIMESTAMPTZ,
    commit_marker TEXT,
    attributes JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS control.run_events (
    event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES control.runs(id) ON DELETE CASCADE,
    sequence_no BIGINT NOT NULL CHECK (sequence_no > 0),
    event_type TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    source_component TEXT NOT NULL CHECK (source_component IN ('agent','client','client_sdk','proxy','mcp_server','payment_simulator','business_backend','oracle','orchestrator','test_driver','fault_scheduler','ui')),
    attempt_origin TEXT NOT NULL DEFAULT 'UNKNOWN' CHECK (attempt_origin IN ('AGENT','CLIENT_SDK','PROXY_FAULT','TEST_DRIVER','OPERATOR','UNKNOWN')),
    logical_action_id TEXT,
    attempt_id UUID,
    mcp_request_record_id UUID REFERENCES control.mcp_requests(id) ON DELETE SET NULL,
    jsonrpc_request_id JSONB CHECK (jsonrpc_request_id IS NULL OR jsonb_typeof(jsonrpc_request_id) IN ('string','number')),
    server_execution_id UUID,
    effect_id UUID,
    trace_id TEXT,
    span_id TEXT,
    protocol_revision TEXT,
    link_method TEXT NOT NULL DEFAULT 'UNKNOWN' CHECK (link_method IN ('EXPLICIT','CONTRACT','HEURISTIC','UNKNOWN')),
    confidence TEXT NOT NULL DEFAULT 'UNKNOWN' CHECK (confidence IN ('HIGH','MEDIUM','LOW','UNKNOWN')),
    redacted BOOLEAN NOT NULL DEFAULT TRUE,
    client_event_id TEXT,
    attributes JSONB NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (run_id, sequence_no)
);
CREATE INDEX IF NOT EXISTS ix_run_events_action ON control.run_events(logical_action_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_run_events_client_event
    ON control.run_events(run_id, source_component, client_event_id)
    WHERE client_event_id IS NOT NULL;

-- Append-only evidence: the API/store never update or delete events, and the
-- application roles lack those grants. These triggers close the owner-role
-- path too, and require each insert's sequence number to match the run's
-- atomic watermark so a direct SQL writer cannot bypass the API ordering.
CREATE OR REPLACE FUNCTION control.enforce_run_event_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'control.run_events is append-only: UPDATE and DELETE are not permitted';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION control.enforce_run_event_sequence() RETURNS trigger AS $$
DECLARE
    watermark BIGINT;
BEGIN
    SELECT last_sequence INTO watermark FROM control.runs WHERE id = NEW.run_id;
    IF watermark IS NULL THEN
        RAISE EXCEPTION 'run event references a run that does not exist';
    END IF;
    IF NEW.sequence_no <> watermark THEN
        RAISE EXCEPTION 'run event sequence must equal the run watermark';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_run_events_no_update ON control.run_events;
CREATE TRIGGER trg_run_events_no_update
BEFORE UPDATE ON control.run_events
FOR EACH ROW EXECUTE FUNCTION control.enforce_run_event_append_only();

DROP TRIGGER IF EXISTS trg_run_events_no_delete ON control.run_events;
CREATE TRIGGER trg_run_events_no_delete
BEFORE DELETE ON control.run_events
FOR EACH ROW EXECUTE FUNCTION control.enforce_run_event_append_only();

DROP TRIGGER IF EXISTS trg_run_events_sequence ON control.run_events;
CREATE TRIGGER trg_run_events_sequence
BEFORE INSERT ON control.run_events
FOR EACH ROW EXECUTE FUNCTION control.enforce_run_event_sequence();

-- Row triggers do not fire for TRUNCATE. Close the statement-level owner path
-- as well, so a run's evidence cannot be erased wholesale.
CREATE OR REPLACE FUNCTION control.prevent_run_event_truncate() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'control.run_events is append-only: TRUNCATE is not permitted';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_run_events_no_truncate ON control.run_events;
CREATE TRIGGER trg_run_events_no_truncate
BEFORE TRUNCATE ON control.run_events
FOR EACH STATEMENT EXECUTE FUNCTION control.prevent_run_event_truncate();

-- Durable, run-scoped producer capabilities. Tokens are stored only as hashes;
-- expiry (not process memory) revokes them.
CREATE TABLE IF NOT EXISTS control.component_capabilities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES control.runs(id) ON DELETE CASCADE,
    producer TEXT NOT NULL CHECK (producer IN ('mcp_server', 'payment_simulator', 'oracle')),
    token_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    revoked_by TEXT,
    revoked_reason TEXT,
    UNIQUE (run_id, producer)
);
CREATE INDEX IF NOT EXISTS ix_component_capabilities_expiry
    ON control.component_capabilities(expires_at);
CREATE INDEX IF NOT EXISTS ix_component_capabilities_revoked
    ON control.component_capabilities(revoked_at) WHERE revoked_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS control.oracle_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES control.runs(id) ON DELETE CASCADE,
    logical_action_id TEXT,
    checkpoint TEXT NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    source TEXT NOT NULL,
    confidence TEXT NOT NULL CHECK (confidence IN ('HIGH','MEDIUM','LOW','UNKNOWN')),
    snapshot_hash TEXT,
    snapshot_json JSONB NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('NOT_DISPATCHED','IN_FLIGHT','PENDING_VISIBILITY','COMMITTED','FAILED_CONFIRMED','CANCELLED_BEFORE_COMMIT','UNKNOWN'))
);

-- Append-only verdict history. control.runs.result is a denormalized projection of
-- the latest version; readers must not disagree about which verdict is authoritative.
CREATE TABLE IF NOT EXISTS control.run_verdicts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES control.runs(id) ON DELETE CASCADE,
    version INTEGER NOT NULL CHECK (version > 0),
    status TEXT NOT NULL CHECK (status IN ('PASS','FAIL','UNKNOWN','ERROR','CANCELLED')),
    reason TEXT NOT NULL DEFAULT 'finalize',
    oracle_snapshot_id UUID REFERENCES control.oracle_snapshots(id) ON DELETE SET NULL,
    event_watermark BIGINT NOT NULL DEFAULT 0 CHECK (event_watermark >= 0),
    contract_hash TEXT,
    issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    supersedes_verdict_id UUID REFERENCES control.run_verdicts(id) ON DELETE SET NULL,
    UNIQUE (run_id, version)
);
CREATE INDEX IF NOT EXISTS ix_run_verdicts_run ON control.run_verdicts(run_id, version DESC);

CREATE TABLE IF NOT EXISTS control.fault_executions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES control.runs(id) ON DELETE CASCADE,
    fault_id TEXT NOT NULL,
    injection_layer TEXT NOT NULL CHECK (injection_layer IN ('CLIENT','CLIENT_SDK','PROXY','REFERENCE_SERVER','PAYMENT_SIMULATOR','BUSINESS_BACKEND','READ_MODEL','AGENT','TEST_DRIVER')),
    fault_type TEXT NOT NULL,
    scheduled_at TIMESTAMPTZ,
    fired_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    seed BIGINT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('SCHEDULED','FIRED','SKIPPED','FAILED','COMPLETED')),
    outcome_json JSONB NOT NULL DEFAULT '{}'::jsonb
);
-- One ledger row per fault per run. The unique index is the fire-idempotency
-- claim: only one worker/proxy may move SCHEDULED -> FIRED.
CREATE UNIQUE INDEX IF NOT EXISTS ux_fault_executions_run_fault
    ON control.fault_executions(run_id, fault_id);
CREATE INDEX IF NOT EXISTS ix_fault_executions_run_status
    ON control.fault_executions(run_id, status);

CREATE TABLE IF NOT EXISTS control.artifacts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES control.runs(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('HTML_REPORT','JSON_REPORT','JUNIT_XML','REPLAY_BUNDLE','EVENT_EXPORT')),
    storage_key TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    redaction_profile TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- A PASS verdict must be backed by an authoritative final Oracle snapshot.
-- The application enforces this as well; the trigger is the last line of defence
-- for direct SQL writers and test fixtures.
CREATE OR REPLACE FUNCTION control.enforce_run_pass_evidence() RETURNS trigger AS $$
BEGIN
    IF NEW.result = 'PASS' AND NOT EXISTS (
        SELECT 1 FROM control.oracle_snapshots s
        WHERE s.run_id = NEW.id
          AND s.checkpoint = 'final'
          AND s.outcome IN ('NOT_DISPATCHED','COMMITTED','FAILED_CONFIRMED','CANCELLED_BEFORE_COMMIT')
          AND s.confidence IN ('HIGH','MEDIUM')
          AND COALESCE(s.snapshot_json->>'link_method', 'UNKNOWN') IN ('EXPLICIT','CONTRACT')
    ) THEN
        NEW.result := 'UNKNOWN';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_run_pass_evidence ON control.runs;
CREATE TRIGGER trg_run_pass_evidence
BEFORE INSERT OR UPDATE ON control.runs
FOR EACH ROW EXECUTE FUNCTION control.enforce_run_pass_evidence();

-- Business reference environment. Use distinct DB role from the control plane.
CREATE TABLE IF NOT EXISTS business.orders (
    order_id TEXT PRIMARY KEY,
    currency CHAR(3) NOT NULL,
    total_minor BIGINT NOT NULL CHECK (total_minor >= 0),
    status TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS business.refund_cases (
    refund_case_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL REFERENCES business.orders(order_id),
    requested_amount_minor BIGINT NOT NULL CHECK (requested_amount_minor > 0),
    currency CHAR(3) NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('OPEN','PENDING','COMMITTED','FAILED','CANCELLED_BEFORE_COMMIT','UNKNOWN')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The reference MCP Server is intentionally a thin adapter in the MVP 2x2 experiment.
-- It does not deduplicate locally; provider idempotency is the isolated key-delivery factor.
-- A local MCP-server ledger can be added as a separate P1 experimental profile, never silently
-- enabled in the baseline because it would confound the provider-idempotency comparison.

-- Provider simulator is a separate service/process and DB login boundary. The MVP shares
-- one local PostgreSQL instance, so this is not physical database failure-domain isolation.
-- The simulator owns payment authorizations, key digests and the authoritative effect ledger.
-- Raw idempotency keys are never persisted; store a keyed HMAC digest in idempotency_key_digest.
CREATE TABLE IF NOT EXISTS provider.payment_authorizations (
    provider_payment_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    currency CHAR(3) NOT NULL,
    captured_amount_minor BIGINT NOT NULL CHECK (captured_amount_minor > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS provider.refund_jobs (
    provider_operation_id TEXT PRIMARY KEY,
    refund_case_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    provider_payment_id TEXT NOT NULL REFERENCES provider.payment_authorizations(provider_payment_id),
    amount_minor BIGINT NOT NULL CHECK (amount_minor > 0),
    currency CHAR(3) NOT NULL,
    idempotency_key_digest TEXT,
    idempotency_key_version INTEGER CHECK (idempotency_key_version IS NULL OR idempotency_key_version >= 1),
    payload_hash TEXT NOT NULL,
    run_id TEXT,
    state TEXT NOT NULL CHECK (state IN ('ACCEPTED','IN_PROGRESS','COMMITTED','FAILED_CONFIRMED','CANCELLED_BEFORE_COMMIT','UNKNOWN')),
    accepted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    scheduled_commit_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    completed_effect_id UUID,
    read_model_due_at TIMESTAMPTZ,
    read_model_refreshed_at TIMESTAMPTZ,
    update_read_model BOOLEAN NOT NULL DEFAULT TRUE,
    read_model_delay_ms INTEGER NOT NULL DEFAULT 0 CHECK (read_model_delay_ms >= 0),
    asl_attempt_id TEXT,
    asl_mcp_request_id TEXT,
    asl_logical_action_id TEXT
);
CREATE INDEX IF NOT EXISTS ix_provider_refund_jobs_case ON provider.refund_jobs(refund_case_id, accepted_at);
CREATE INDEX IF NOT EXISTS ix_provider_refund_job_run ON provider.refund_jobs(run_id, refund_case_id);
CREATE INDEX IF NOT EXISTS ix_provider_refund_jobs_read_model_due
    ON provider.refund_jobs(read_model_due_at)
    WHERE read_model_due_at IS NOT NULL AND read_model_refreshed_at IS NULL;

-- Durable evidence delivery. Rows are inserted in the same transaction as the
-- job/effect/read-model state they describe and delivered by the outbox flusher.
CREATE TABLE IF NOT EXISTS provider.evidence_channels (
    run_id TEXT PRIMARY KEY,
    evidence_url TEXT NOT NULL,
    token TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS provider.evidence_outbox (
    id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    client_event_id TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    payload JSONB NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    dead_lettered_at TIMESTAMPTZ,
    dead_letter_reason TEXT,
    replay_count INTEGER NOT NULL DEFAULT 0,
    last_replayed_at TIMESTAMPTZ,
    last_error TEXT,
    delivered_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (run_id, client_event_id)
);
CREATE INDEX IF NOT EXISTS ix_evidence_outbox_pending
    ON provider.evidence_outbox(id) WHERE delivered_at IS NULL;
CREATE INDEX IF NOT EXISTS ix_evidence_outbox_retry
    ON provider.evidence_outbox(next_attempt_at, id)
    WHERE delivered_at IS NULL AND dead_lettered_at IS NULL;

CREATE TABLE IF NOT EXISTS provider.idempotency_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_scope TEXT NOT NULL,
    idempotency_key_digest TEXT NOT NULL,
    idempotency_key_version INTEGER NOT NULL DEFAULT 1 CHECK (idempotency_key_version >= 1),
    refund_case_id TEXT,
    payload_hash TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('IN_PROGRESS','COMMITTED','REJECTED')),
    effect_id UUID,
    response_json JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (provider_scope, idempotency_key_digest)
);

CREATE TABLE IF NOT EXISTS provider.refund_effects (
    effect_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    refund_case_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    provider_payment_id TEXT NOT NULL REFERENCES provider.payment_authorizations(provider_payment_id),
    amount_minor BIGINT NOT NULL CHECK (amount_minor > 0),
    currency CHAR(3) NOT NULL,
    provider_scope TEXT NOT NULL,
    provider_idempotency_key_digest TEXT,
    provider_idempotency_key_version INTEGER CHECK (provider_idempotency_key_version IS NULL OR provider_idempotency_key_version >= 1),
    provider_payload_hash TEXT NOT NULL,
    provider_operation_id TEXT NOT NULL UNIQUE REFERENCES provider.refund_jobs(provider_operation_id),
    run_id TEXT,
    committed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_provider_refund_effect_case ON provider.refund_effects(refund_case_id, committed_at);
CREATE INDEX IF NOT EXISTS ix_provider_refund_effect_run ON provider.refund_effects(run_id, refund_case_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_provider_refund_effect_idempotency_key
    ON provider.refund_effects(provider_scope, provider_idempotency_key_digest)
    WHERE provider_idempotency_key_digest IS NOT NULL;
DO $$ BEGIN
    ALTER TABLE provider.idempotency_records
      ADD CONSTRAINT fk_provider_idempotency_effect
      FOREIGN KEY (effect_id) REFERENCES provider.refund_effects(effect_id);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN
    ALTER TABLE provider.refund_jobs
      ADD CONSTRAINT fk_provider_refund_job_completed_effect
      FOREIGN KEY (completed_effect_id) REFERENCES provider.refund_effects(effect_id);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS business.refund_read_model (
    refund_case_id TEXT PRIMARY KEY REFERENCES business.refund_cases(refund_case_id),
    visible_effect_count INTEGER NOT NULL DEFAULT 0 CHECK (visible_effect_count >= 0),
    visible_amount_minor BIGINT NOT NULL DEFAULT 0 CHECK (visible_amount_minor >= 0),
    visible_status TEXT NOT NULL DEFAULT 'NOT_VISIBLE' CHECK (visible_status IN ('NOT_VISIBLE','VISIBLE','STALE')),
    refreshed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Service LOGIN roles and grants are defined in database/roles.sql.
