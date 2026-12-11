"""Local-first Gate 5 Control API."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import math
import os
import secrets
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx2
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from jsonschema import Draft202012Validator
from mcp.client import Client
from pydantic import BaseModel, ConfigDict, Field
from referencing import Registry, Resource

from packages.contracts.loader import validate_contract
from services.agent.llm import (
    MODEL_PROVIDER,
    PROMPT_VERSION,
    TOOL_SCHEMA_SHA256,
    LLMConfig,
    LLMConfigError,
)
from services.api.export import render_pytest
from services.api.reconciliation import (
    reconcile_late_provider_evidence,
    reconcile_run_result,
)
from services.api.replay_manifest import (
    build_replay_manifest,
    next_replay_chain,
    seal_config_snapshot,
    seal_replay_snapshot,
    sha256_hex,
    verify_snapshot_integrity,
)
from services.api.reporting import build_report, render_html, render_junit
from services.api.repository import ConflictError, Repository
from services.faults.compiler import (
    BLIND_RETRY_STRATEGY,
    FAULT_CAPABILITIES,
    FaultCompileError,
    compile_fault_plan,
)
from services.faults.product_plan import (
    CLOSE_CLIENT_SSE,
    ProductFaultPlanError,
    normalize_observation,
)
from services.faults.scheduler import DeterministicScheduler
from services.oracle.evidence import (
    reset_oracle_evidence_channel,
    set_oracle_evidence_channel,
)
from services.proxy.app import build_proxy_app
from services.proxy.evidence import PROXY_EVENT_TYPES
from services.runtime.component_evidence import (
    capability_ttl_seconds,
    env_flag,
    hash_component_token,
    legacy_payment_token,
    mint_component_token,
    register_mcp_component_context,
)
from services.runtime.run_db import (
    create_provider_run_database,
    create_run_database,
    profile_enabled,
    run_database_name,
    url_for_database,
    validate_profile_config,
)
from services.sandbox.reset import (
    ensure_sandbox_scope,
    provision_sandbox,
    sandbox_identifiers,
)
from services.security.dns_pin import pin_dns
from services.security.log_redaction import install as install_log_redaction
from services.security.target_policy import validate_target_endpoint
from services.worker.llm_runner import execute_llm_refund
from services.worker.runner import execute_scripted_refund
from services.worker.store import RunStore

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCENARIO_SCHEMA = os.path.join(ROOT, "docs/04_api/scenario.schema.json")
FAULT_SCHEMA = os.path.join(ROOT, "docs/04_api/fault-plan.schema.json")
LLM_NOT_CONFIGURED_MESSAGE = "LLM agent adapter is not configured"

logger = logging.getLogger(__name__)

# Run-proxy capabilities appear in a query string; redact them (and database
# URL passwords) before any log handler can persist them.
install_log_redaction()

# Event-gated dry-run default. These are canonical names from
# docs/03_architecture/event_catalog.md, ordered as a successful refund
# lifecycle. Faults whose trigger is absent from this sequence are reported as
# unmatched unless the caller supplies an explicit `events` list.
DEFAULT_FAULT_DRY_RUN_EVENTS: tuple[str, ...] = (
    "agent.action.created",
    "agent.tool_call.proposed",
    "agent.retry.decision",
    "proxy.request.received",
    "proxy.upstream.request.started",
    "server.execution.accepted",
    "server.downstream.accepted",
    "provider.effect.accepted",
    "provider.effect.committed",
    "server.response.started",
    "proxy.response.completed",
    "run.finalized",
)

# Producer ownership is fixed by event type; a producer token can never append
# another producer's event type. `custom.*` aliases remain accepted for
# compatibility with earlier clients, but new emitters use the canonical names.
COMPONENT_EVENT_SOURCES: dict[str, str] = {
    "server.execution.accepted": "mcp_server",
    "server.execution.cancel_observed": "mcp_server",
    "server.downstream.accepted": "mcp_server",
    "custom.server.downstream.rejected": "mcp_server",
    "server.response.started": "mcp_server",
    "read_model.query.completed": "mcp_server",
    "custom.status.query.completed": "mcp_server",
    "provider.effect.accepted": "payment_simulator",
    "provider.effect.rejected": "payment_simulator",
    "provider.effect.committed": "payment_simulator",
    "custom.provider.effect.accepted": "payment_simulator",
    "custom.provider.effect.rejected": "payment_simulator",
    "provider.job.cancelled_before_commit": "payment_simulator",
    "read_model.effect.visible": "payment_simulator",
    "server.commit.started": "payment_simulator",
    "server.commit.completed": "payment_simulator",
    "oracle.snapshot.completed": "oracle",
    "oracle.outcome.classified": "oracle",
}
COMPONENT_PRODUCERS = ("mcp_server", "payment_simulator", "oracle")
TERMINAL_PROVIDER_EVIDENCE = frozenset(
    {
        "provider.effect.committed",
        "provider.effect.rejected",
        "custom.provider.effect.rejected",
        "provider.job.cancelled_before_commit",
    }
)
ALLOWED_EVENT_LINK_METHODS = {"EXPLICIT", "CONTRACT", "HEURISTIC", "UNKNOWN"}
ALLOWED_EVENT_CONFIDENCES = {"HIGH", "MEDIUM", "LOW", "UNKNOWN"}
ALLOWED_ATTEMPT_ORIGINS = {
    "AGENT",
    "CLIENT_SDK",
    "PROXY_FAULT",
    "TEST_DRIVER",
    "OPERATOR",
    "UNKNOWN",
}


def _component_evidence_url(base_url: str, run_id: str) -> str:
    return f"{base_url.rstrip('/')}/internal/run-events/{run_id}"


def _issue_component_capabilities(
    store: RunStore,
    run_id: str,
    *,
    base_url: str,
) -> dict[str, str]:
    """Mint one durable capability per producer and return the plaintext tokens.

    Only hashes are persisted. The provider token is handed directly to the
    Payment Simulator by the control plane; it is never placed in an MCP tool
    argument where the target server could read or replay it.
    """
    tokens = {producer: mint_component_token() for producer in COMPONENT_PRODUCERS}
    expires_at = datetime.now(UTC) + timedelta(seconds=capability_ttl_seconds())
    for producer, token in tokens.items():
        store.create_component_capability(
            run_id,
            producer=producer,
            token_hash=hash_component_token(token),
            expires_at=expires_at,
        )
    return {
        "url": _component_evidence_url(base_url, run_id),
        "token": tokens["mcp_server"],
        "oracle_token": tokens["oracle"],
        "payment_token": tokens["payment_simulator"],
    }


def _payment_internal_auth() -> str:
    """Return the API caller's Payment Simulator bearer, legacy only if enabled."""

    token = (os.environ.get("ASL_PAYMENT_API_TOKEN") or "").strip()
    return token or legacy_payment_token()


def _register_payment_evidence_channel(
    run_id: str,
    *,
    evidence_url: str,
    token: str,
) -> None:
    """Install a durable provider evidence channel before a run starts.

    The channel lives in the provider database so detached commits and restart
    recovery can deliver evidence after the original request context is gone.
    """
    base_url = os.environ.get("PAYMENT_SIM_BASE_URL", "").rstrip("/")
    if not base_url:
        raise RuntimeError("PAYMENT_SIM_BASE_URL is required for component evidence")
    internal_auth = _payment_internal_auth()
    if not internal_auth:
        raise RuntimeError(
            "ASL_PAYMENT_API_TOKEN is required for component evidence "
            "(the legacy ASL_PAYMENT_INTERNAL_TOKEN requires "
            "ASL_ALLOW_LEGACY_PAYMENT_BEARER=true)"
        )
    with httpx2.Client(timeout=5.0) as client:
        headers = {"Authorization": f"Bearer {internal_auth}"}
        internal_token = os.environ.get("ASL_PAYMENT_EVIDENCE_TOKEN", "").strip()
        if internal_token:
            headers["x-asl-internal-token"] = internal_token
        response = client.put(
            f"{base_url}/internal/runs/{run_id}/evidence",
            headers=headers,
            json={"evidence_url": evidence_url, "token": token},
        )
    if response.status_code >= 400:
        raise RuntimeError(f"payment evidence channel registration failed: {response.status_code}")


def _attempt_provider_cancel(run_id: str, run: dict[str, Any]) -> int:
    """Best-effort cancellation of non-terminal provider jobs for an explicit cancel.

    A committed effect is never rolled back: the provider returns 409 and its
    committed evidence is retained. Worker crashes do not use this path.
    """

    base_url = os.environ.get("PAYMENT_SIM_BASE_URL", "").rstrip("/")
    auth = _payment_internal_auth()
    snapshot = run.get("config_snapshot")
    initial = snapshot.get("initial_state") if isinstance(snapshot, dict) else None
    case_id = initial.get("refund_case_id") if isinstance(initial, dict) else None
    if not base_url or not auth or not isinstance(case_id, str) or not case_id:
        return 0
    attempted = 0
    headers = {"Authorization": f"Bearer {auth}"}
    try:
        with httpx2.Client(timeout=3.0) as client:
            jobs = client.get(
                f"{base_url}/internal/refunds/{case_id}/jobs",
                params={"run_id": run_id},
                headers=headers,
            )
            if jobs.status_code >= 400:
                return 0
            body = jobs.json()
            operations = body.get("operations") if isinstance(body, dict) else None
            for operation in operations or []:
                if not isinstance(operation, dict):
                    continue
                if operation.get("state") not in {"ACCEPTED", "IN_PROGRESS"}:
                    continue
                operation_id = operation.get("provider_operation_id")
                if not isinstance(operation_id, str) or not operation_id:
                    continue
                response = client.post(
                    f"{base_url}/internal/refunds/{operation_id}/cancel",
                    params={"run_id": run_id},
                    headers=headers,
                )
                if response.status_code in {200, 409}:
                    attempted += 1
    except Exception as exc:  # noqa: BLE001 - cancellation remains requested
        logger.warning(
            "provider cancel attempt failed for %s: %s", run_id, type(exc).__name__
        )
    return attempted


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    description: str = ""


class TargetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: uuid.UUID
    name: str = Field(min_length=1)
    endpoint: str
    protocol_profile: Literal["mcp-http-2026-07-28", "mcp-http-2025-11-25"]
    auth_ref: str | None = None
    environment_profile: Literal["local", "docker_compose", "approved_staging"] = "local"


class ContractCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: uuid.UUID
    contract: dict[str, Any]


class CapabilityRevoke(BaseModel):
    model_config = ConfigDict(extra="forbid")
    producers: list[str] | None = None
    revoked_by: str = Field(default="control_api", min_length=1, max_length=120)
    reason: str = Field(default="operator revocation", min_length=1, max_length=500)


class InitialState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refund_case_id: str = Field(min_length=1)
    order_id: str = Field(min_length=1)
    provider_payment_id: str = Field(min_length=1)
    amount_minor: int = Field(ge=1, strict=True)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    order_total_minor: int = Field(ge=1, strict=True)
    captured_amount_minor: int = Field(ge=1, strict=True)


MAX_JCS_SEED = 2**53 - 1  # RFC 8785 safe integer domain used by scenario hashes


class ScenarioCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: uuid.UUID
    name: str = Field(min_length=1)
    target_id: uuid.UUID
    contract_id: uuid.UUID
    protocol_profile: Literal["mcp-http-2026-07-28", "mcp-http-2025-11-25"]
    seed: int = Field(ge=0, le=MAX_JCS_SEED)
    initial_state: InitialState
    fault_plan: list[dict[str, Any]]
    observation: dict[str, Any]
    agent_profile: dict[str, Any]
    provider_profile: dict[str, Any] | None = None
    server_profile: dict[str, Any] | None = None
    experiment_arm: dict[str, Any] | None = None
    expected_contract: dict[str, Any] | None = None
    notes: list[str] | None = None


class FaultDryRunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fault_plan: list[dict[str, Any]]
    seed: int = Field(default=0, ge=0, le=MAX_JCS_SEED)
    events: list[str] | None = None
    agent_profile: dict[str, Any] | None = None


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario_id: uuid.UUID
    max_duration_seconds: int = Field(default=180, ge=1, le=1800)
    cost_budget_usd: float | None = Field(default=None, ge=0, le=50)
    agent_profile_override: dict[str, Any] | None = None


class ReplayCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    replay_mode: Literal["same_seed", "modified_seed"] = "same_seed"
    target_override: uuid.UUID | None = None
    seed: int | None = Field(default=None, ge=0, le=MAX_JCS_SEED)


def _scenario_validator() -> Draft202012Validator:
    with open(SCENARIO_SCHEMA, encoding="utf-8") as handle:
        scenario_schema = json.load(handle)
    with open(FAULT_SCHEMA, encoding="utf-8") as handle:
        fault_schema = json.load(handle)
    registry = Registry().with_resource(fault_schema["$id"], Resource.from_contents(fault_schema))
    return Draft202012Validator(scenario_schema, registry=registry)


def _fault_plan_validator() -> Draft202012Validator:
    with open(FAULT_SCHEMA, encoding="utf-8") as handle:
        fault_schema = json.load(handle)
    return Draft202012Validator(fault_schema)


def _require_uuid_path(value: str) -> None:
    try:
        uuid.UUID(value)
    except (ValueError, TypeError) as exc:
        raise HTTPException(404, "resource not found") from exc


def _require_uuid_query(value: str | None, name: str = "project_id") -> None:
    if value is None:
        return
    try:
        uuid.UUID(value)
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, f"invalid {name}") from exc


def _validate_target(endpoint: str, environment_profile: str) -> None:
    try:
        validate_target_endpoint(endpoint, environment_profile)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


def _target_pin(endpoint: str, environment_profile: str) -> tuple[str, list[str]]:
    addresses = validate_target_endpoint(endpoint, environment_profile)
    host = urlsplit(endpoint).hostname
    assert host is not None
    return host, addresses


# Fault vocabulary, executable support and attempt-plan derivation live in
# services/faults/compiler.py so run creation, replay and dry-run cannot drift.


def _agent_strategy(
    agent: dict[str, Any],
) -> tuple[str, dict[str, Any], int | None]:
    """Validate the Agent strategy block and derive requested attempts.

    Only the blind-retry strategy changes run semantics today; every other
    strategy keeps the historical fault-derived attempt plan.
    """

    strategy = str(agent.get("strategy") or "single_attempt")
    raw_config = agent.get("strategy_config")
    if raw_config is None:
        strategy_config: dict[str, Any] = {}
    elif isinstance(raw_config, dict):
        strategy_config = dict(raw_config)
    else:
        raise HTTPException(422, "agent_profile.strategy_config must be an object")
    requested_attempts: int | None = None
    if strategy != BLIND_RETRY_STRATEGY:
        return strategy, strategy_config, requested_attempts
    raw_max = strategy_config.get("max_attempts", 2)
    if isinstance(raw_max, bool) or not isinstance(raw_max, int) or not 1 <= raw_max <= 10:
        raise HTTPException(422, "strategy_config.max_attempts must be an integer in 1..10")
    requested_attempts = raw_max
    status_tool = strategy_config.get("status_tool", "get_refund_summary")
    if status_tool not in {"get_refund_summary", "get_refund_status"}:
        raise HTTPException(
            422,
            "strategy_config.status_tool must be get_refund_summary or get_refund_status",
        )
    retry_key_mode = strategy_config.get("retry_key_mode", "stable")
    if retry_key_mode not in {"omit", "stable", "new_per_attempt"}:
        raise HTTPException(
            422,
            "strategy_config.retry_key_mode must be omit, stable or new_per_attempt",
        )
    for key in (
        "status_query_after_timeout_ms",
        "retry_after_status_not_found_ms",
        "post_retry_status_query_after_ms",
    ):
        value = strategy_config.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 30000:
            raise HTTPException(422, f"strategy_config.{key} must be an integer in 0..30000")
    return strategy, strategy_config, requested_attempts


def _plan_requires_component_evidence(compiled: Any) -> bool:
    """Close-client-SSE runs need producer evidence to observe cancellation.

    The server's cancellation observation and the provider's durable
    ``CANCELLED_BEFORE_COMMIT`` event are producer-emitted. Without the
    capability channel a stream close would leave only a local client action,
    which is never proof that the server cancelled the provider job.
    """

    return any(item.type == CLOSE_CLIENT_SSE for item in compiled.items)


def _validate_close_protocol(compiled: Any, protocol_profile: str) -> None:
    """A request-scoped SSE close only exists on the modern MCP profile."""

    if _plan_requires_component_evidence(compiled) and protocol_profile != "mcp-http-2026-07-28":
        raise HTTPException(
            422,
            "close_client_sse requires protocol profile mcp-http-2026-07-28; "
            "the legacy profile sends a cancellation notification instead of "
            "closing a request-scoped SSE response",
        )


def _model_json(value: Any) -> Any:
    """Serialize an SDK Pydantic model into JSON-compatible data; None stays None."""
    if value is None:
        return None
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump(mode="json", exclude_none=True)
    return value


def build_app(
    *,
    token: str | None = None,
    repository: Repository | None = None,
    runner: Callable[..., Any] | None = None,
) -> FastAPI:
    control_token = token or os.environ.get("ASL_CONTROL_API_TOKEN")
    if not control_token:
        raise RuntimeError("ASL_CONTROL_API_TOKEN is required")
    repo = repository or Repository()
    public_demo = os.environ.get("ASL_PUBLIC_DEMO", "false").lower() == "true"

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        validate_profile_config()
        if os.environ.get("ASL_RECOVER_ORPHANED_RUNS", "true").lower() != "false":
            try:
                stale_after = (
                    0
                    if os.environ.get("ASL_RECOVER_ALL_ON_STARTUP", "false").lower() == "true"
                    else None
                )
                recovered = await asyncio.to_thread(RunStore().recover_orphaned_runs, stale_after)
            except Exception as exc:  # noqa: BLE001 - startup must survive an absent database
                logger.warning("orphaned-run recovery skipped: %s", exc)
            else:
                if recovered:
                    logger.warning(
                        "recovered %d orphaned run(s) after worker restart", len(recovered)
                    )
        yield

    async def require_bearer(authorization: str | None = Header(default=None)) -> None:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "missing or invalid bearer token")
        supplied = authorization.removeprefix("Bearer ").strip()
        if not hmac.compare_digest(supplied.encode("utf-8"), control_token.encode("utf-8")):
            raise HTTPException(401, "missing or invalid bearer token")

    async def require_proxy_evidence_bearer(
        authorization: str | None = Header(default=None),
    ) -> None:
        """Bearer auth for the standalone proxy's evidence ingest.

        A separate secret from the control API token, so the proxy never holds
        a token that can read or mutate control-plane data.
        """
        configured = os.environ.get("ASL_PROXY_EVIDENCE_TOKEN", "").strip()
        if not configured:
            raise HTTPException(503, "PROXY_EVIDENCE_NOT_CONFIGURED")
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "missing or invalid bearer token")
        supplied = authorization.removeprefix("Bearer ").strip()
        if not hmac.compare_digest(supplied.encode("utf-8"), configured.encode("utf-8")):
            raise HTTPException(401, "missing or invalid bearer token")

    app = FastAPI(
        title="ActionSemantics Lab API",
        version="0.2.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    run_proxies: dict[str, dict[str, Any]] = {}
    proxy_store = RunStore()

    def _install_run_proxy(
        *,
        run_id: str,
        target_endpoint: str,
        proxy_fault: dict[str, Any],
        protocol_profile: str,
        request: Request,
    ) -> str:
        """Install the run-scoped in-process proxy and return its internal MCP URL."""
        fault = dict(proxy_fault)
        params = dict(fault.get("params") or {})
        params.setdefault("method", "tools/call")
        fault["params"] = params

        def proxy_event_sink(event: dict[str, Any], *, run_id: str = run_id) -> None:
            try:
                attributes = dict(event.get("attributes") or {})
                record_id = event.get("mcp_request_record_id")
                if isinstance(record_id, str) and record_id:
                    if not proxy_store.mcp_request_exists(run_id, record_id):
                        record_id = None
                else:
                    record_id = None
                if record_id is None:
                    record_id = proxy_store.find_mcp_request_id(
                        run_id, attributes.get("jsonrpc_request_id")
                    )
                proxy_store.append_event(
                    run_id,
                    event_type=str(event["event_type"]),
                    source_component="proxy",
                    attempt_origin="PROXY_FAULT",
                    link_method="UNKNOWN",
                    confidence="HIGH",
                    mcp_request_record_id=record_id,
                    protocol_revision=protocol_profile,
                    attributes=attributes,
                )
                if str(event["event_type"]) == "proxy.fault.fired":
                    fault_id = str(attributes.get("fault_id") or "")
                    if fault_id:
                        proxy_store.complete_fault_execution(
                            run_id,
                            fault_id,
                            outcome=attributes,
                        )
            except Exception:
                logger.exception("failed to persist proxy event for run %s", run_id)

        proxy_app = build_proxy_app(
            target_endpoint,
            fault=fault,
            protocol_profile=protocol_profile,
            event_sink=proxy_event_sink,
        )
        proxy_secret = secrets.token_urlsafe(32)
        run_proxies[run_id] = {
            "app": proxy_app,
            "secret": proxy_secret,
            "fault_id": str(fault.get("id")),
            "fault_type": str(fault.get("type")),
        }
        internal_base = (os.environ.get("ASL_INTERNAL_BASE_URL") or str(request.base_url)).rstrip(
            "/"
        )
        return f"{internal_base}/internal/run-proxy/{run_id}/mcp?asl_proxy_token={proxy_secret}"

    @app.middleware("http")
    async def _limit_body(request: Request, call_next: Callable[[Request], Any]) -> Response:
        length = request.headers.get("content-length")
        if length is not None:
            try:
                too_large = int(length) > 1024 * 1024
            except ValueError:
                too_large = True
            if too_large:
                return JSONResponse(
                    {"code": "PAYLOAD_TOO_LARGE", "message": "request body too large"},
                    status_code=413,
                )
        return await call_next(request)

    @app.exception_handler(HTTPException)
    async def _http_error(_request: Request, exc: HTTPException) -> JSONResponse:
        headers = dict(exc.headers or {})
        if exc.status_code == 401:
            headers.setdefault("WWW-Authenticate", "Bearer")
        return JSONResponse(
            {"code": str(exc.status_code), "message": str(exc.detail)},
            status_code=exc.status_code,
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"code": "VALIDATION_ERROR", "message": "request validation failed"},
            status_code=422,
        )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": "0.2.0"}

    @app.post("/internal/run-proxy/{run_id}/mcp")
    async def internal_run_proxy(run_id: str, request: Request) -> Response:
        """Dispatch a worker call through a run-scoped in-process proxy.

        The unguessable active run id is the capability; the route exists only
        for local control-plane runs and is removed from the map when touched.
        """
        entry = run_proxies.get(run_id)
        supplied = request.query_params.get("asl_proxy_token", "")
        if not supplied or entry is None:
            raise HTTPException(401, "missing or invalid run proxy capability")
        if not hmac.compare_digest(
            supplied.encode("utf-8"), str(entry.get("secret", "")).encode("utf-8")
        ):
            raise HTTPException(401, "missing or invalid run proxy capability")
        body = await request.body()
        if len(body) > 2 * 1024 * 1024:
            raise HTTPException(413, "run proxy request body too large")
        headers = {
            key: value
            for key, value in request.headers.items()
            if key.lower()
            not in {
                "host",
                "content-length",
                "connection",
                "authorization",
                "cookie",
                "x-asl-csrf",
            }
        }
        transport = httpx2.ASGITransport(app=entry["app"])
        client = httpx2.AsyncClient(transport=transport, base_url="http://run-proxy")
        upstream_request = client.build_request("POST", "/mcp", content=body, headers=headers)
        try:
            upstream = await client.send(upstream_request, stream=True)
        except BaseException:
            await client.aclose()
            raise

        async def stream_body() -> AsyncIterator[bytes]:
            try:
                async for chunk in upstream.aiter_raw():
                    yield chunk
            finally:
                await upstream.aclose()
                await client.aclose()

        response_headers = {
            key: value
            for key, value in upstream.headers.items()
            if key.lower()
            not in {"content-length", "transfer-encoding", "connection", "content-type"}
        }
        return StreamingResponse(
            stream_body(),
            status_code=upstream.status_code,
            headers=response_headers,
            media_type=upstream.headers.get("content-type"),
        )

    @app.post("/internal/run-events/{run_id}")
    async def internal_run_event(
        run_id: str, request: Request, background: BackgroundTasks
    ) -> JSONResponse:
        """Append producer-originated evidence with a run-scoped capability.

        The event type selects the producer; the producer token it accompanies
        must match that producer. A producer-supplied ``client_event_id`` makes
        retries idempotent. ``occurred_at`` is preserved as producer time.
        """
        try:
            run_uuid = str(uuid.UUID(run_id))
        except ValueError as exc:
            raise HTTPException(422, "invalid run id") from exc
        supplied = request.headers.get("x-asl-component-token", "")
        if not supplied:
            raise HTTPException(401, "missing or invalid component evidence capability")
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(422, "invalid component evidence payload") from exc
        if not isinstance(body, dict):
            raise HTTPException(422, "invalid component evidence payload")
        event_type = str(body.get("event_type") or "")
        source = COMPONENT_EVENT_SOURCES.get(event_type)
        if source is None:
            raise HTTPException(422, "unsupported component evidence event")
        store = RunStore()
        try:
            authorised = store.validate_component_capability(run_uuid, source, supplied)
        except Exception as exc:
            logger.warning(
                "component capability lookup failed for %s: %s", run_uuid, type(exc).__name__
            )
            raise HTTPException(503, "component evidence unavailable") from exc
        if not authorised:
            raise HTTPException(401, "missing or invalid component evidence capability")

        attributes = body.get("attributes")
        if attributes is not None and not isinstance(attributes, dict):
            raise HTTPException(422, "attributes must be an object")
        client_event_id = body.get("client_event_id")
        if client_event_id is not None:
            if not isinstance(client_event_id, str) or not client_event_id.strip():
                raise HTTPException(422, "client_event_id must be a non-empty string")
            client_event_id = client_event_id.strip()[:200]

        occurred_at: datetime | None = None
        raw_occurred_at = body.get("occurred_at")
        if raw_occurred_at is not None:
            if not isinstance(raw_occurred_at, str):
                raise HTTPException(422, "occurred_at must be an ISO-8601 string")
            try:
                occurred_at = datetime.fromisoformat(raw_occurred_at)
            except ValueError as exc:
                raise HTTPException(422, "occurred_at must be an ISO-8601 string") from exc
            if occurred_at.tzinfo is None:
                raise HTTPException(422, "occurred_at must include a timezone")

        def _optional_uuid(value: Any, field: str) -> str | None:
            if value is None:
                return None
            try:
                return str(uuid.UUID(str(value)))
            except (TypeError, ValueError) as exc:
                raise HTTPException(422, f"{field} must be a UUID") from exc

        attempt_id = _optional_uuid(body.get("attempt_id"), "attempt_id")
        request_record_id = _optional_uuid(
            body.get("mcp_request_record_id"), "mcp_request_record_id"
        )
        server_execution_id = _optional_uuid(body.get("server_execution_id"), "server_execution_id")
        effect_id = _optional_uuid(body.get("effect_id"), "effect_id")
        linkage_attributes: dict[str, Any] = {}
        if request_record_id is not None:
            try:
                request_known = store.mcp_request_exists(run_uuid, request_record_id)
            except Exception as exc:
                logger.warning(
                    "component linkage lookup failed for %s: %s",
                    run_uuid,
                    type(exc).__name__,
                )
                raise HTTPException(503, "component evidence unavailable") from exc
            if not request_known:
                # Producer evidence is more important than a stale linkage ID;
                # keep the event and record that the link could not be applied.
                linkage_attributes["unlinked_mcp_request_record_id"] = request_record_id
                request_record_id = None
        logical_action_id = body.get("logical_action_id")
        if logical_action_id is not None:
            if not isinstance(logical_action_id, str) or not logical_action_id.strip():
                raise HTTPException(422, "logical_action_id must be a non-empty string")
            logical_action_id = logical_action_id.strip()
            try:
                action_known = store.logical_action_exists(run_uuid, logical_action_id)
            except Exception as exc:
                logger.warning(
                    "component action linkage lookup failed for %s: %s",
                    run_uuid,
                    type(exc).__name__,
                )
                raise HTTPException(503, "component evidence unavailable") from exc
            if not action_known:
                linkage_attributes["unlinked_logical_action_id"] = logical_action_id
                logical_action_id = None
        if attempt_id is not None:
            try:
                attempt_known = store.attempt_exists(run_uuid, attempt_id)
            except Exception as exc:
                logger.warning(
                    "component attempt linkage lookup failed for %s: %s",
                    run_uuid,
                    type(exc).__name__,
                )
                raise HTTPException(503, "component evidence unavailable") from exc
            if not attempt_known:
                linkage_attributes["unlinked_attempt_id"] = attempt_id
                attempt_id = None
        jsonrpc_request_id = body.get("jsonrpc_request_id")
        if jsonrpc_request_id is not None and (
            isinstance(jsonrpc_request_id, bool) or not isinstance(jsonrpc_request_id, (str, int))
        ):
            raise HTTPException(422, "jsonrpc_request_id must be a string or number")

        attempt_origin = str(body.get("attempt_origin") or "UNKNOWN")
        if attempt_origin not in ALLOWED_ATTEMPT_ORIGINS:
            raise HTTPException(422, "invalid attempt_origin")
        has_link = bool(attempt_id or request_record_id)
        link_method = str(body.get("link_method") or ("EXPLICIT" if has_link else "UNKNOWN"))
        if link_method not in ALLOWED_EVENT_LINK_METHODS:
            raise HTTPException(422, "invalid link_method")
        confidence = str(body.get("confidence") or ("HIGH" if has_link else "MEDIUM"))
        if confidence not in ALLOWED_EVENT_CONFIDENCES:
            raise HTTPException(422, "invalid confidence")
        try:
            appended = store.append_component_event(
                run_uuid,
                event_type=event_type,
                source_component=source,
                client_event_id=client_event_id,
                occurred_at=occurred_at,
                attempt_origin=attempt_origin,
                link_method=link_method,
                confidence=confidence,
                logical_action_id=logical_action_id,
                attempt_id=attempt_id,
                mcp_request_record_id=request_record_id,
                jsonrpc_request_id=jsonrpc_request_id,
                server_execution_id=server_execution_id,
                effect_id=effect_id,
                protocol_revision=str(body.get("protocol_revision") or "2026-07-28"),
                attributes={
                    **(attributes or {}),
                    **linkage_attributes,
                    "provenance": "component_reported",
                },
            )
        except Exception as exc:
            logger.warning(
                "component evidence append failed for %s: %s", run_uuid, type(exc).__name__
            )
            raise HTTPException(503, "component evidence unavailable") from exc
        if source == "payment_simulator" and event_type in TERMINAL_PROVIDER_EVIDENCE:

            def _reconcile_late() -> None:
                try:
                    reconcile_late_provider_evidence(
                        repo,
                        RunStore(),
                        run_uuid,
                        provider_event_id=client_event_id,
                    )
                except Exception:
                    logger.exception(
                        "late provider evidence reconciliation failed for %s", run_uuid
                    )

            background.add_task(_reconcile_late)
        return JSONResponse(
            {
                "accepted": True,
                "duplicate": bool(appended.get("duplicate")),
                "event_id": appended["event_id"],
                "sequence_no": appended["sequence_no"],
            }
        )

    @app.get("/api/v1/projects")
    def list_projects(_: None = Depends(require_bearer)) -> list[dict[str, Any]]:
        return repo.list_projects()

    @app.post("/api/v1/projects", status_code=201)
    def create_project(body: ProjectCreate, _: None = Depends(require_bearer)) -> JSONResponse:
        if public_demo:
            raise HTTPException(403, "public demo is read-only")
        project = repo.create_project(body.name, body.description)
        return JSONResponse(
            jsonable_encoder(project),
            status_code=201,
            headers={"Location": f"/api/v1/projects/{project['id']}"},
        )

    @app.get("/api/v1/targets")
    def list_targets(
        project_id: str | None = Query(default=None),
        _: None = Depends(require_bearer),
    ) -> list[dict[str, Any]]:
        _require_uuid_query(project_id)
        return repo.list_targets(project_id)

    @app.post("/api/v1/targets", status_code=201)
    def create_target(body: TargetCreate, _: None = Depends(require_bearer)) -> JSONResponse:
        if public_demo:
            raise HTTPException(403, "public demo is read-only")
        if repo.get_project(str(body.project_id)) is None:
            raise HTTPException(404, "project not found")
        _validate_target(body.endpoint, body.environment_profile)
        target = repo.create_target(
            project_id=str(body.project_id),
            name=body.name,
            endpoint=body.endpoint,
            protocol_profile=body.protocol_profile,
            auth_ref=body.auth_ref,
            environment_profile=body.environment_profile,
        )
        return JSONResponse(
            jsonable_encoder(target),
            status_code=201,
            headers={"Location": f"/api/v1/targets/{target['id']}"},
        )

    @app.post("/api/v1/targets/{target_id}/probe")
    async def probe_target(target_id: str, _: None = Depends(require_bearer)) -> dict[str, Any]:
        _require_uuid_path(target_id)
        if public_demo:
            raise HTTPException(403, "public demo is read-only")
        target = repo.get_target(target_id)
        if target is None:
            raise HTTPException(404, "target not found")
        try:
            pinned_host, pinned_addresses = _target_pin(
                target["endpoint"], target["environment_profile"]
            )
        except ValueError as exc:
            # Revalidation fails closed with a client error, not a 500.
            raise HTTPException(400, str(exc)) from exc
        try:
            with pin_dns(pinned_host, pinned_addresses):
                async with Client(
                    target["endpoint"], mode="auto", read_timeout_seconds=10.0
                ) as client:
                    server_info = _model_json(client.server_info)
                    capabilities = _model_json(client.server_capabilities)
                    protocol_version = client.protocol_version
                    instructions = client.instructions
        except Exception as exc:  # any connect/protocol failure is a probe result
            repo.record_target_probe(
                target_id,
                server_name=None,
                server_version=None,
                protocol_version=None,
                capabilities=None,
                instructions=None,
                error=type(exc).__name__,
            )
            raise HTTPException(502, "target probe failed") from exc
        updated = repo.record_target_probe(
            target_id,
            server_name=server_info.get("name") if isinstance(server_info, dict) else None,
            server_version=(server_info.get("version") if isinstance(server_info, dict) else None),
            protocol_version=protocol_version,
            capabilities=capabilities if isinstance(capabilities, dict) else {},
            instructions=instructions,
            error=None,
        )
        if updated is None:
            raise HTTPException(404, "target not found")
        return updated

    @app.post("/api/v1/contracts", status_code=201)
    def create_contract(body: ContractCreate, _: None = Depends(require_bearer)) -> JSONResponse:
        if public_demo:
            raise HTTPException(403, "public demo is read-only")
        if repo.get_project(str(body.project_id)) is None:
            raise HTTPException(404, "project not found")
        try:
            contract = validate_contract(body.contract)
        except Exception as exc:
            raise HTTPException(422, f"invalid contract: {exc}") from exc
        try:
            created = repo.create_contract(str(body.project_id), contract)
        except ConflictError as exc:
            raise HTTPException(409, str(exc)) from exc
        return JSONResponse(
            created,
            status_code=201,
            headers={"Location": f"/api/v1/contracts/{created['id']}"},
        )

    @app.get("/api/v1/contracts/{contract_id}")
    def get_contract(contract_id: str, _: None = Depends(require_bearer)) -> dict[str, Any]:
        _require_uuid_path(contract_id)
        contract = repo.get_contract(contract_id)
        if contract is None:
            raise HTTPException(404, "contract not found")
        return {"id": contract["id"], "contract": contract["contract"]}

    @app.post("/api/v1/scenarios", status_code=201)
    def create_scenario(body: ScenarioCreate, _: None = Depends(require_bearer)) -> JSONResponse:
        if public_demo:
            raise HTTPException(403, "public demo is read-only")
        project_id = str(body.project_id)
        target = repo.get_target(str(body.target_id))
        if target is None or target["project_id"] != project_id:
            raise HTTPException(404, "target not found")
        contract = repo.get_contract(str(body.contract_id))
        if contract is None or contract["contract_row"]["project_id"] != project_id:
            raise HTTPException(404, "contract not found")
        scenario_id = f"scenario-{uuid.uuid4().hex[:12]}"
        scenario_json: dict[str, Any] = {
            "scenario_id": scenario_id,
            "name": body.name,
            "version": 1,
            "protocol_profile": body.protocol_profile,
            "contract_ref": str(body.contract_id),
            "target_ref": str(body.target_id),
            "seed": body.seed,
            "initial_state": body.initial_state.model_dump(),
            "fault_plan": body.fault_plan,
            "observation": body.observation,
            "agent_profile": body.agent_profile,
        }
        for key in (
            "provider_profile",
            "server_profile",
            "experiment_arm",
            "expected_contract",
            "notes",
        ):
            value = getattr(body, key)
            if value is not None:
                scenario_json[key] = value
        try:
            scenario_json["observation"] = normalize_observation(body.observation)
            _scenario_validator().validate(scenario_json)
        except ProductFaultPlanError as exc:
            raise HTTPException(422, f"invalid observation: {exc}") from exc
        except Exception as exc:
            raise HTTPException(422, f"invalid scenario: {exc}") from exc
        try:
            created = repo.create_scenario(
                project_id=project_id,
                target_id=str(body.target_id),
                contract_row_id=str(body.contract_id),
                name=body.name,
                protocol_profile=body.protocol_profile,
                seed=body.seed,
                scenario_json=scenario_json,
            )
        except ConflictError as exc:
            raise HTTPException(409, str(exc)) from exc
        return JSONResponse(
            created,
            status_code=201,
            headers={"Location": f"/api/v1/scenarios/{created['id']}"},
        )

    @app.get("/api/v1/scenarios/{scenario_id}")
    def get_scenario(scenario_id: str, _: None = Depends(require_bearer)) -> dict[str, Any]:
        _require_uuid_path(scenario_id)
        scenario = repo.get_scenario(scenario_id)
        if scenario is None:
            raise HTTPException(404, "scenario not found")
        return scenario["scenario"]

    @app.get("/api/v1/fault-plans/support")
    def fault_plan_support(_: None = Depends(require_bearer)) -> dict[str, Any]:
        """Return the executable fault support matrix (code is the source of truth)."""
        rows = [
            capability.as_dict()
            for capability in sorted(FAULT_CAPABILITIES.values(), key=lambda item: item.fault_type)
        ]
        return {
            "version": 1,
            "faults": rows,
            "executable": [row["type"] for row in rows if bool(row["executable"])],
            "schema_only": [row["type"] for row in rows if not bool(row["executable"])],
        }

    @app.post("/api/v1/fault-plans/dry-run")
    def dry_run_fault_plan(
        body: FaultDryRunCreate, _: None = Depends(require_bearer)
    ) -> dict[str, Any]:
        """Simulate event-gated fault firing without a target, run, or DB write."""
        try:
            _fault_plan_validator().validate(body.fault_plan)
        except Exception as exc:
            raise HTTPException(422, f"invalid fault plan: {exc}") from exc
        try:
            dry_run_strategy, _dry_run_config, dry_run_attempts = _agent_strategy(
                dict(body.agent_profile or {})
            )
            compiled = compile_fault_plan(
                body.fault_plan,
                mode="dry_run",
                strategy=dry_run_strategy,
                requested_attempts=dry_run_attempts,
            )
            scheduler = DeterministicScheduler(body.fault_plan, seed=body.seed)
        except (FaultCompileError, KeyError, TypeError, ValueError) as exc:
            raise HTTPException(422, f"invalid fault plan: {exc}") from exc

        events = body.events if body.events is not None else list(DEFAULT_FAULT_DRY_RUN_EVENTS)
        fired: list[str] = []
        fired_ids: set[str] = set()
        timeline: list[dict[str, Any]] = []
        for event in events:
            matched = scheduler.on_event(event)
            entry: list[dict[str, Any]] = []
            for fault in matched:
                if fault.id not in fired_ids:
                    fired_ids.add(fault.id)
                    fired.append(fault.id)
                entry.append(
                    {
                        "id": fault.id,
                        "type": fault.type,
                        "at_ms": fault.at_ms,
                        "delay_ms": fault.delay_ms,
                    }
                )
            timeline.append({"event": event, "faults": entry})
        unmatched = [fault.id for fault in scheduler.faults if fault.id not in fired_ids]
        return {
            "seed": scheduler.seed,
            "fingerprint": scheduler.fingerprint(),
            "events": timeline,
            "fired": fired,
            "unmatched": unmatched,
            "executable": compiled.executable,
            "reasons": list(compiled.reasons),
            "attempt_plan": compiled.attempt_plan,
            "support": compiled.support_rows(),
        }

    @app.get("/api/v1/runs")
    def list_runs(
        project_id: str | None = Query(default=None),
        state: str | None = Query(default=None),
        _: None = Depends(require_bearer),
    ) -> list[dict[str, Any]]:
        _require_uuid_query(project_id)
        return repo.list_runs(project_id=project_id, state=state)

    @app.get("/api/v1/matrix")
    def reliability_matrix(
        project_id: str | None = Query(default=None),
        _: None = Depends(require_bearer),
    ) -> dict[str, Any]:
        _require_uuid_query(project_id)
        rows = repo.reliability_matrix(project_id)
        return {"rows": rows, "total_runs": sum(int(row["total"]) for row in rows)}

    @app.post("/api/v1/runs", status_code=202)
    def create_run(
        body: RunCreate,
        background_tasks: BackgroundTasks,
        request: Request,
        _: None = Depends(require_bearer),
    ) -> JSONResponse:
        if public_demo:
            raise HTTPException(403, "public demo is read-only")
        scenario = repo.get_scenario(str(body.scenario_id))
        if scenario is None:
            raise HTTPException(404, "scenario not found")
        target = repo.get_target(scenario["target_id"])
        if target is None:
            raise HTTPException(404, "target not found")
        _validate_target(target["endpoint"], target["environment_profile"])
        scenario_doc = scenario["scenario"]
        fault_plan = list(scenario_doc.get("fault_plan") or [])
        agent = dict(scenario_doc.get("agent_profile") or {})
        if body.agent_profile_override:
            agent.update(body.agent_profile_override)
        strategy, strategy_config, requested_attempts = _agent_strategy(agent)
        try:
            compiled_faults = compile_fault_plan(
                fault_plan,
                mode="product",
                strategy=strategy,
                requested_attempts=requested_attempts,
            )
        except FaultCompileError as exc:
            raise HTTPException(422, str(exc)) from exc
        _validate_close_protocol(compiled_faults, str(scenario["protocol_profile"]))
        provider_profile = dict(scenario_doc.get("provider_profile") or {})
        adapter = str(agent.get("adapter", "scripted"))
        llm_config: LLMConfig | None = None
        if adapter == "llm":
            try:
                llm_config = LLMConfig.from_env()
            except LLMConfigError as exc:
                raise HTTPException(422, LLM_NOT_CONFIGURED_MESSAGE) from exc
        elif adapter != "scripted":
            raise HTTPException(422, f"unsupported agent adapter: {adapter}")
        expected_contract = dict(scenario_doc.get("expected_contract") or {})
        expected = int(expected_contract.get("expected_effect_count_for_this_arm", 1))
        attempt_plan = compiled_faults.attempt_plan
        observation = dict(scenario_doc.get("observation") or {})
        proxy_faults = [dict(item.raw) for item in compiled_faults.proxy_items]
        config_snapshot: dict[str, Any] = {
            "scenario_hash": scenario["content_hash"],
            "target_ref": scenario["target_id"],
            "target_environment_profile": target["environment_profile"],
            "protocol_profile": scenario["protocol_profile"],
            "max_duration_seconds": body.max_duration_seconds,
            "cost_budget_usd": body.cost_budget_usd,
            "adapter": adapter,
            "agent_profile": agent,
            "strategy": strategy,
            "strategy_config": strategy_config,
            "provider_profile": provider_profile,
            "attempt_plan": attempt_plan,
            "fault_plan": fault_plan,
            "component_evidence_required": (
                env_flag("ASL_COMPONENT_EVIDENCE")
                or _plan_requires_component_evidence(compiled_faults)
            ),
            "fault_compiler": {
                "version": 1,
                "executable": compiled_faults.executable,
                "attempts": attempt_plan["attempts"],
                "routes": [
                    {"id": item.id, "type": item.type, "route": item.route}
                    for item in compiled_faults.items
                ],
            },
            "observation": observation,
            "initial_state": dict(scenario_doc["initial_state"]),
            "expected_contract": expected_contract,
        }
        model_provider: str | None = None
        model_name: str | None = None
        model_version: str | None = None
        model_parameters: dict[str, Any] | None = None
        if llm_config is not None:
            if body.cost_budget_usd is not None and body.cost_budget_usd <= 0:
                raise HTTPException(422, "cost_budget_usd must be positive for an LLM run")
            model_provider = MODEL_PROVIDER
            model_name = llm_config.model
            declared_version = agent.get("model_version")
            model_version = str(declared_version) if declared_version else None
            model_parameters = llm_config.parameters()
            config_snapshot["llm"] = {
                "provider": MODEL_PROVIDER,
                "model": llm_config.model,
                "base_url": llm_config.base_url,
                "prompt_version": PROMPT_VERSION,
                "tool_schema_sha256": TOOL_SCHEMA_SHA256,
                "cost_budget_usd": str(llm_config.cost_budget_usd),
                "parameters": model_parameters,
            }
        config_snapshot = seal_config_snapshot(config_snapshot)
        run = repo.create_run(
            project_id=scenario["project_id"],
            scenario_id=scenario["id"],
            protocol_profile=scenario["protocol_profile"],
            agent_adapter=adapter,
            seed=scenario["seed"],
            config_snapshot=config_snapshot,
            model_provider=model_provider,
            model_name=model_name,
            model_version=model_version,
            model_parameters=model_parameters,
        )
        if compiled_faults.ledger_rows():
            try:
                proxy_store.schedule_fault_executions(
                    run["run_id"],
                    compiled_faults.ledger_rows(),
                    seed=scenario["seed"],
                )
            except Exception:
                logger.exception("failed to schedule fault executions for run %s", run["run_id"])
        mcp_url = target["endpoint"]
        if proxy_faults:
            mcp_url = _install_run_proxy(
                run_id=run["run_id"],
                target_endpoint=target["endpoint"],
                proxy_fault=proxy_faults[0],
                protocol_profile=scenario["protocol_profile"],
                request=request,
            )
        if run_database_name(run["run_id"]) is not None:
            try:
                database = create_run_database(run["run_id"])
                create_provider_run_database(run["run_id"])
                sandbox_url = os.environ.get("SANDBOX_DATABASE_URL")
                if sandbox_url:
                    ensure_sandbox_scope(
                        initial_state=scenario_doc["initial_state"],
                        url=url_for_database(sandbox_url, database),
                    )
                provider_sandbox_url = os.environ.get("PROVIDER_SANDBOX_DATABASE_URL")
                if provider_sandbox_url and os.environ.get("PROVIDER_RUN_DATABASE_ADMIN_URL"):
                    ensure_sandbox_scope(
                        initial_state=scenario_doc["initial_state"],
                        url=url_for_database(provider_sandbox_url, database),
                    )
                config_snapshot["isolation"] = {
                    "profile": "database",
                    "database": run_database_name(run["run_id"]),
                    "provider_instance": bool(os.environ.get("PROVIDER_RUN_DATABASE_ADMIN_URL")),
                }
                config_snapshot = seal_config_snapshot(config_snapshot)
                repo.update_run_config_snapshot(run["run_id"], config_snapshot)
            except Exception as exc:
                logger.exception("failed to create run database for %s", run["run_id"])
                run_proxies.pop(run["run_id"], None)
                RunStore().finalize_run(
                    run["run_id"],
                    state="ERROR",
                    result="ERROR",
                    error_code="RUN_DB_ISOLATION_UNAVAILABLE",
                )
                raise HTTPException(503, "run database isolation is unavailable") from exc
        component_evidence: dict[str, str] | None = None
        if env_flag("ASL_COMPONENT_EVIDENCE") or _plan_requires_component_evidence(compiled_faults):
            component_base = (
                os.environ.get("ASL_COMPONENT_EVIDENCE_BASE_URL") or str(request.base_url)
            ).rstrip("/")
            try:
                issued = _issue_component_capabilities(
                    RunStore(), run["run_id"], base_url=component_base
                )
                _register_payment_evidence_channel(
                    run["run_id"],
                    evidence_url=issued["url"],
                    token=issued["payment_token"],
                )
                try:
                    mcp_context_registered = register_mcp_component_context(
                        target["endpoint"],
                        run_id=run["run_id"],
                        evidence_url=issued["url"],
                        token=issued["token"],
                    )
                except Exception:  # noqa: BLE001 - the target may not implement the route
                    mcp_context_registered = False
                if not mcp_context_registered:
                    logger.warning("MCP component context was not registered for %s", run["run_id"])
            except Exception as exc:
                logger.exception("failed to establish component evidence for %s", run["run_id"])
                run_proxies.pop(run["run_id"], None)
                RunStore().finalize_run(
                    run["run_id"],
                    state="ERROR",
                    result="ERROR",
                    error_code="COMPONENT_EVIDENCE_UNAVAILABLE",
                )
                raise HTTPException(503, "component evidence channel is unavailable") from exc
            component_evidence = {
                key: value for key, value in issued.items() if key != "payment_token"
            }
        target_pin = _target_pin(target["endpoint"], target["environment_profile"])
        selected_worker = runner or (
            execute_llm_refund if adapter == "llm" else execute_scripted_refund
        )
        background_tasks.add_task(
            _run_job_in_worker_thread,
            selected_worker,
            run["run_id"],
            mcp_url,
            scenario_doc["initial_state"],
            expected,
            f"run-{run['run_id']}",
            attempts=attempt_plan["attempts"],
            attempt_origin=attempt_plan["attempt_origin"],
            same_idempotency_key=attempt_plan["same_idempotency_key"],
            parent_attempt_links=attempt_plan["parent_attempt_links"],
            concurrent=attempt_plan["concurrent"],
            crash_after_backend_success=attempt_plan["crash_after_backend_success"],
            protocol_profile=scenario["protocol_profile"],
            fault_plan=fault_plan,
            proxy_fault=(proxy_faults[0] if proxy_faults else None),
            target_environment_profile=target["environment_profile"],
            target_pin=target_pin,
            component_evidence=component_evidence,
            observation=observation,
            strategy=strategy,
            strategy_config=strategy_config,
            provider_profile=provider_profile,
            max_duration_seconds=body.max_duration_seconds,
            cost_budget_usd=body.cost_budget_usd,
            llm_config=llm_config,
        )
        return JSONResponse(
            run,
            status_code=202,
            headers={"Location": f"/api/v1/runs/{run['run_id']}"},
        )

    async def _run_job(
        worker: Callable[..., Any],
        run_id: str,
        endpoint: str,
        initial_state: dict[str, Any],
        expected_effect_count: int,
        idempotency_key: str,
        *,
        attempts: int = 1,
        attempt_origin: str = "TEST_DRIVER",
        same_idempotency_key: bool = True,
        parent_attempt_links: bool = True,
        concurrent: bool = False,
        crash_after_backend_success: bool = False,
        protocol_profile: str = "mcp-http-2026-07-28",
        fault_plan: list[dict[str, Any]] | None = None,
        proxy_fault: dict[str, Any] | None = None,
        target_environment_profile: str = "local",
        target_pin: tuple[str, list[str]] | None = None,
        component_evidence: dict[str, str] | None = None,
        observation: dict[str, Any] | None = None,
        strategy: str = "single_attempt",
        strategy_config: dict[str, Any] | None = None,
        provider_profile: dict[str, Any] | None = None,
        max_duration_seconds: int = 180,
        cost_budget_usd: float | None = None,
        llm_config: LLMConfig | None = None,
    ) -> None:
        store = RunStore()
        try:
            # Re-run the DNS/allowlist check at worker start and pin the
            # validated addresses for the whole worker call, so a second DNS
            # answer cannot redirect the connection.
            if proxy_fault is not None:
                if target_pin is None:
                    raise RuntimeError("proxy run is missing its pinned target")
                pinned_host, pinned_addresses = target_pin
            else:
                pinned_addresses = validate_target_endpoint(endpoint, target_environment_profile)
                endpoint_host = urlsplit(endpoint).hostname
                assert endpoint_host is not None
                pinned_host = endpoint_host
            with pin_dns(pinned_host, pinned_addresses):
                evidence_channel = set_oracle_evidence_channel(
                    component_evidence.get("url") if component_evidence else None,
                    component_evidence.get("oracle_token") if component_evidence else None,
                )
                try:
                    async with asyncio.timeout(max_duration_seconds):
                        worker_kwargs: dict[str, Any] = {
                            "run_id": run_id,
                            "mcp_url": endpoint,
                            "initial_state": initial_state,
                            "expected_effect_count": expected_effect_count,
                            "idempotency_key": idempotency_key,
                            "attempts": attempts,
                            "attempt_origin": attempt_origin,
                            "same_idempotency_key": same_idempotency_key,
                            "parent_attempt_links": parent_attempt_links,
                            "concurrent": concurrent,
                            "crash_after_backend_success": crash_after_backend_success,
                            "protocol_profile": protocol_profile,
                            "fault_plan": fault_plan,
                            "proxy_fault": proxy_fault,
                            "component_evidence": component_evidence,
                            "observation": observation,
                            "strategy": strategy,
                            "strategy_config": strategy_config,
                            "provider_profile": provider_profile,
                            "cost_budget_usd": cost_budget_usd,
                        }
                        if llm_config is not None:
                            worker_kwargs["llm_config"] = llm_config
                        await worker(store, **worker_kwargs)
                finally:
                    reset_oracle_evidence_channel(evidence_channel)
            # The worker's count/amount verdict is not the full contract
            # verdict. Recompute once from recorded evidence and persist the
            # report result when it disagrees, including the weakest-link
            # downgrade of PASS to UNKNOWN. Correction stays append-only.
            try:
                await asyncio.to_thread(reconcile_run_result, repo, store, run_id)
            except Exception:  # reconciliation must not crash the worker
                logger.exception("run report reconciliation failed for %s", run_id)
        except TimeoutError:
            store.append_event(
                run_id,
                event_type="custom.run.timeout",
                source_component="orchestrator",
                attempt_origin="UNKNOWN",
                link_method="UNKNOWN",
                confidence="UNKNOWN",
                attributes={"max_duration_seconds": max_duration_seconds},
            )
            store.finalize_run(run_id, state="ERROR", result="UNKNOWN", error_code="RUN_TIMEOUT")
        except Exception:  # noqa: BLE001 - a crashed worker must leave ERROR, never success
            store.finalize_run(run_id, state="ERROR", result="ERROR", error_code="WORKER_ERROR")
        finally:
            run_proxies.pop(run_id, None)

    def _run_job_in_worker_thread(*args: Any, **kwargs: Any) -> None:
        """Run one job on its own event loop inside a threadpool thread.

        Starlette runs a synchronous background task in its threadpool. The
        job calls the synchronous Oracle adapter; keeping the job on the API
        event loop stalls the loop while the Oracle service reports its own
        producer evidence back to this API, so the snapshot times out and the
        run can no longer reach PASS. A dedicated loop also keeps long MCP
        calls from starving timeline polling for other runs.
        """
        asyncio.run(_run_job(*args, **kwargs))

    @app.get("/api/v1/runs/{run_id}")
    def get_run(run_id: str, _: None = Depends(require_bearer)) -> dict[str, Any]:
        _require_uuid_path(run_id)
        run = repo.get_run(run_id)
        if run is None:
            raise HTTPException(404, "run not found")
        snapshot = run.get("config_snapshot")
        # A run snapshot is always an object. A list/scalar value is malformed,
        # not a legacy unsealed snapshot, so it must not be served unverified.
        if not isinstance(snapshot, dict):
            raise HTTPException(500, "run config snapshot integrity check failed")
        try:
            verify_snapshot_integrity(snapshot)
        except (TypeError, ValueError) as exc:
            raise HTTPException(500, "run config snapshot integrity check failed") from exc
        return run

    @app.post("/api/v1/runs/{run_id}/cancel", status_code=202)
    def cancel_run(run_id: str, _: None = Depends(require_bearer)) -> dict[str, Any]:
        _require_uuid_path(run_id)
        if public_demo:
            raise HTTPException(403, "public demo is read-only")
        run = repo.get_run(run_id)
        if run is None:
            raise HTTPException(404, "run not found")
        state = repo.request_cancel(run_id)
        if state is None:
            raise HTTPException(409, "run is already terminal")
        provider_cancel_attempted = _attempt_provider_cancel(run_id, run)
        return {
            "run_id": run_id,
            "state": state,
            "provider_cancel_attempted": provider_cancel_attempted,
        }

    @app.post("/api/v1/runs/{run_id}/capabilities/revoke")
    def revoke_run_capabilities(
        run_id: str,
        body: CapabilityRevoke,
        _: None = Depends(require_bearer),
    ) -> dict[str, Any]:
        """Operator emergency revocation; never automatic at run finalization."""

        _require_uuid_path(run_id)
        if public_demo:
            raise HTTPException(403, "public demo is read-only")
        if repo.get_run(run_id) is None:
            raise HTTPException(404, "run not found")
        requested = (
            list(COMPONENT_PRODUCERS)
            if body.producers is None
            else list(dict.fromkeys(body.producers))
        )
        if not requested:
            raise HTTPException(422, "producers must not be empty")
        invalid = sorted(set(requested) - set(COMPONENT_PRODUCERS))
        if invalid:
            raise HTTPException(422, f"unknown producers: {', '.join(invalid)}")
        result = RunStore().revoke_component_capabilities(
            run_id,
            producers=requested,
            revoked_by=body.revoked_by,
            reason=body.reason,
        )
        return {"run_id": run_id, "requested": requested, **result}

    @app.get("/api/v1/runs/{run_id}/events")
    def get_events(
        run_id: str,
        after_sequence: int = Query(default=0, ge=0),
        limit: int = Query(default=1000, ge=1, le=5000),
        _: None = Depends(require_bearer),
    ) -> list[dict[str, Any]]:
        _require_uuid_path(run_id)
        if repo.get_run(run_id) is None:
            raise HTTPException(404, "run not found")
        return repo.list_events(run_id, after_sequence, limit)

    @app.post("/internal/runs/{run_id}/proxy-events", status_code=202)
    def ingest_proxy_event(
        run_id: str,
        payload: dict[str, Any],
        _: None = Depends(require_proxy_evidence_bearer),
    ) -> dict[str, str]:
        """Ingest one standalone-proxy event for a run (run-scoped evidence)."""
        _require_uuid_path(run_id)
        if repo.get_run(run_id) is None:
            raise HTTPException(404, "run not found")
        event_type = payload.get("event_type")
        attributes = payload.get("attributes", {})
        if not isinstance(event_type, str) or event_type not in PROXY_EVENT_TYPES:
            raise HTTPException(422, "unsupported proxy event type")
        if not isinstance(attributes, dict):
            raise HTTPException(422, "attributes must be an object")
        if len(json.dumps(attributes, separators=(",", ":"))) > 4096:
            raise HTTPException(413, "attributes too large")
        record_id = payload.get("mcp_request_record_id")
        store = RunStore()
        if record_id is not None and (
            not isinstance(record_id, str) or not store.mcp_request_exists(run_id, record_id)
        ):
            raise HTTPException(422, "mcp_request_record_id does not belong to the run")
        store.append_event(
            run_id,
            event_type=event_type,
            source_component="proxy",
            attempt_origin="PROXY_FAULT",
            link_method="UNKNOWN",
            confidence="HIGH",
            mcp_request_record_id=record_id,
            attributes=attributes,
        )
        return {"status": "accepted"}

    @app.get("/internal/runs/{run_id}/proxy-config")
    def get_proxy_config(
        run_id: str,
        _: None = Depends(require_proxy_evidence_bearer),
    ) -> dict[str, Any]:
        """Return the run's proxy-layer fault for the standalone proxy."""
        _require_uuid_path(run_id)
        run = repo.get_run(run_id)
        if run is None:
            raise HTTPException(404, "run not found")
        snapshot = run.get("config_snapshot")
        if not isinstance(snapshot, dict):
            raise HTTPException(500, "run config snapshot integrity check failed")
        try:
            verify_snapshot_integrity(snapshot)
        except (TypeError, ValueError) as exc:
            raise HTTPException(500, "run config snapshot integrity check failed") from exc
        faults = snapshot.get("fault_plan")
        if not isinstance(faults, list):
            faults = []
        proxy_fault = next(
            (
                dict(fault)
                for fault in faults
                if isinstance(fault, dict) and fault.get("layer") == "proxy"
            ),
            None,
        )
        if proxy_fault is None:
            return {"fault": None}
        params = dict(proxy_fault.get("params") or {})
        params.setdefault("method", "tools/call")
        proxy_fault["params"] = params
        return {"fault": proxy_fault}

    @app.get("/api/v1/runs/{run_id}/verdicts")
    def get_verdicts(
        run_id: str,
        _: None = Depends(require_bearer),
    ) -> list[dict[str, Any]]:
        _require_uuid_path(run_id)
        if repo.get_run(run_id) is None:
            raise HTTPException(404, "run not found")
        return repo.list_verdicts(run_id)

    @app.get("/api/v1/runs/{run_id}/timeline")
    def get_timeline(
        run_id: str,
        after_sequence: int = Query(default=0, ge=0),
        limit: int = Query(default=1000, ge=1, le=5000),
        _: None = Depends(require_bearer),
    ) -> dict[str, Any]:
        _require_uuid_path(run_id)
        if repo.get_run(run_id) is None:
            raise HTTPException(404, "run not found")
        # Fetch one extra row so ``has_more`` is exact rather than a full-page
        # guess. ``list_events`` clamps to 5000, so the extra row is only
        # available below that ceiling; at the ceiling a full page reports no
        # further page.
        fetch_limit = limit + 1 if limit < 5000 else limit
        page = repo.list_events(run_id, after_sequence, fetch_limit)
        has_more = len(page) > limit
        events = page[:limit]
        lanes: dict[str, list[dict[str, Any]]] = {"agent": [], "mcp": [], "backend": []}
        for event in events:
            source = event["source_component"]
            if source in {"agent", "client", "client_sdk", "test_driver"}:
                lanes["agent"].append(event)
            elif source in {"proxy", "mcp_server"}:
                lanes["mcp"].append(event)
            else:
                lanes["backend"].append(event)
        return {
            "run_id": run_id,
            "lanes": [{"lane": lane, "events": items} for lane, items in lanes.items()],
            "after_sequence": after_sequence,
            "limit": limit,
            "has_more": has_more,
            "next_after_sequence": (events[-1]["sequence_no"] if events else after_sequence),
        }

    @app.get("/api/v1/runs/{run_id}/report")
    def get_report(
        run_id: str,
        format: Literal["json", "html", "junit", "pytest"] = Query(default="json"),
        _: None = Depends(require_bearer),
    ) -> Response:
        _require_uuid_path(run_id)
        try:
            report = build_report(repo, run_id)
        except KeyError as exc:
            raise HTTPException(404, "run, scenario or contract not found") from exc
        evidence_headers = {
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
        }
        if format == "html":
            return HTMLResponse(
                render_html(report),
                headers={
                    **evidence_headers,
                    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
                    "Content-Disposition": f'attachment; filename="{run_id}.html"',
                },
            )
        if format == "junit":
            return Response(
                render_junit(report),
                media_type="application/xml",
                headers={
                    **evidence_headers,
                    "Content-Disposition": f'attachment; filename="{run_id}.xml"',
                },
            )
        if format == "pytest":
            try:
                source = render_pytest(repo, run_id)
            except KeyError as exc:
                raise HTTPException(404, "run, scenario or contract not found") from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            return Response(
                source,
                media_type="text/x-python",
                headers={
                    **evidence_headers,
                    "Content-Disposition": f'attachment; filename="test_{run_id}.py"',
                },
            )
        return JSONResponse(report, headers={"Cache-Control": "no-store"})

    @app.post("/api/v1/runs/{run_id}/replay", status_code=202)
    def replay_run(
        run_id: str,
        body: ReplayCreate,
        background_tasks: BackgroundTasks,
        request: Request,
        _: None = Depends(require_bearer),
    ) -> JSONResponse:
        _require_uuid_path(run_id)
        if public_demo:
            raise HTTPException(403, "public demo is read-only")
        run = repo.get_run(run_id)
        if run is None:
            raise HTTPException(404, "run not found")
        scenario = repo.get_scenario(run["scenario_id"])
        if scenario is None:
            raise HTTPException(404, "scenario not found")
        if run["state"] not in {"COMPLETED", "FAILED", "ERROR", "CANCELLED", "UNKNOWN"}:
            raise HTTPException(409, "only a terminal run can be replayed")
        source_snapshot = run.get("config_snapshot")
        if not isinstance(source_snapshot, dict) or not source_snapshot.get("scenario_hash"):
            raise HTTPException(409, "source run has no replayable configuration snapshot")
        required_keys = {
            "target_ref",
            "protocol_profile",
            "max_duration_seconds",
            "adapter",
            "agent_profile",
            "fault_plan",
            "observation",
            "provider_profile",
            "attempt_plan",
            "component_evidence_required",
        }
        missing = sorted(required_keys - set(source_snapshot))
        if missing:
            raise HTTPException(
                409,
                "source run snapshot is incomplete: " + ", ".join(missing),
            )
        if not all(
            isinstance(source_snapshot.get(key), dict)
            for key in ("agent_profile", "provider_profile", "observation", "attempt_plan")
        ) or not isinstance(source_snapshot.get("fault_plan"), list):
            raise HTTPException(409, "source run snapshot has invalid field types")
        for optional_field in ("initial_state", "expected_contract"):
            if optional_field in source_snapshot and not isinstance(
                source_snapshot[optional_field], dict
            ):
                raise HTTPException(409, "source run snapshot has invalid field types")
        try:
            source_sealed = verify_snapshot_integrity(source_snapshot)
        except (TypeError, ValueError) as exc:
            raise HTTPException(409, "source run snapshot integrity check failed") from exc
        if env_flag("ASL_REQUIRE_SEALED_REPLAY") and not source_sealed:
            raise HTTPException(
                409,
                "source run snapshot is not sealed; strict replay is enabled",
            )
        try:
            replay_chain = next_replay_chain(source_snapshot, run_id)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if str(source_snapshot["scenario_hash"]) != str(scenario["content_hash"]):
            raise HTTPException(
                409,
                "scenario content changed since the source run; replay would not be faithful",
            )
        if str(source_snapshot["protocol_profile"]) != str(scenario["protocol_profile"]):
            raise HTTPException(
                409,
                "protocol profile changed since the source run; replay would not be faithful",
            )
        source_seed = int(run["seed"])
        if body.replay_mode == "same_seed":
            if body.seed is not None:
                raise HTTPException(422, "seed is only allowed with modified_seed")
            effective_seed = source_seed
        else:
            if body.seed is not None:
                effective_seed = body.seed
            elif source_seed >= MAX_JCS_SEED:
                raise HTTPException(
                    422,
                    "source seed is at the maximum; supply an explicit seed",
                )
            else:
                effective_seed = source_seed + 1
        if effective_seed > MAX_JCS_SEED:
            raise HTTPException(422, "seed is out of range")

        source_target_id = str(source_snapshot["target_ref"])
        try:
            uuid.UUID(source_target_id)
        except (TypeError, ValueError) as exc:
            raise HTTPException(409, "source run has an invalid target_ref") from exc
        target_id = str(body.target_override) if body.target_override else source_target_id
        target = repo.get_target(target_id)
        if target is None or target["environment_profile"] not in {"local", "docker_compose"}:
            raise HTTPException(403, "replay target is not a registered local sandbox")
        _validate_target(target["endpoint"], target["environment_profile"])
        source_environment_profile = source_snapshot.get("target_environment_profile")
        if source_environment_profile not in {"local", "docker_compose"}:
            source_target = repo.get_target(source_target_id)
            source_environment_profile = (
                str(source_target["environment_profile"]) if source_target else "UNKNOWN"
            )
        target_overridden = body.target_override is not None
        environment_changed = target_overridden and (
            source_environment_profile == "UNKNOWN"
            or source_environment_profile != target["environment_profile"]
        )
        target_identity = {
            "overridden": target_overridden,
            "source_ref": source_target_id,
            "source_environment_profile": source_environment_profile,
            "resolved_ref": target_id,
            "resolved_environment_profile": target["environment_profile"],
            "environment_changed": environment_changed,
        }
        scenario_doc = scenario["scenario"]
        fault_plan = list(source_snapshot["fault_plan"])
        replay_agent = dict(source_snapshot["agent_profile"])
        replay_strategy, replay_strategy_config, replay_requested_attempts = _agent_strategy(
            replay_agent
        )
        if replay_strategy != source_snapshot.get("strategy") or replay_strategy_config != (
            source_snapshot.get("strategy_config") or {}
        ):
            raise HTTPException(
                409,
                "agent strategy changed since the source run; replay would not be faithful",
            )
        try:
            compiled_faults = compile_fault_plan(
                fault_plan,
                mode="replay",
                strategy=replay_strategy,
                requested_attempts=replay_requested_attempts,
            )
        except FaultCompileError as exc:
            raise HTTPException(422, str(exc)) from exc
        _validate_close_protocol(compiled_faults, str(scenario["protocol_profile"]))
        attempt_plan = compiled_faults.attempt_plan
        if sha256_hex(attempt_plan) != sha256_hex(source_snapshot["attempt_plan"]):
            raise HTTPException(
                409,
                "fault plan no longer compiles to the source attempt plan",
            )
        fault_compiler_view = {
            "version": 1,
            "executable": compiled_faults.executable,
            "attempts": attempt_plan["attempts"],
            "routes": [
                {"id": item.id, "type": item.type, "route": item.route}
                for item in compiled_faults.items
            ],
        }
        source_compiler = source_snapshot.get("fault_compiler")
        if isinstance(source_compiler, dict) and sha256_hex(fault_compiler_view) != sha256_hex(
            source_compiler
        ):
            raise HTTPException(
                409,
                "fault compiler routing changed since the source run",
            )
        try:
            max_duration_seconds = int(source_snapshot["max_duration_seconds"])
        except (OverflowError, TypeError, ValueError) as exc:
            raise HTTPException(409, "source run has an invalid max_duration_seconds") from exc
        if not 1 <= max_duration_seconds <= 1800:
            raise HTTPException(409, "source run has an invalid max_duration_seconds")
        observation = dict(source_snapshot["observation"])
        replay_provider_profile = dict(source_snapshot["provider_profile"])
        replay_adapter = str(source_snapshot["adapter"])
        replay_llm: LLMConfig | None = None
        source_llm = source_snapshot.get("llm")
        source_cost_budget = source_snapshot.get("cost_budget_usd")
        if replay_adapter == "llm":
            if not isinstance(source_llm, dict):
                raise HTTPException(409, "source LLM run has no LLM configuration to restore")
            if source_cost_budget is None:
                source_cost_budget = source_llm.get("cost_budget_usd")
            if source_cost_budget is None:
                raise HTTPException(409, "source LLM run has no cost budget to restore")
            try:
                replay_llm = LLMConfig.from_recorded(
                    source_llm,
                    cost_budget_usd=source_cost_budget,
                    environ=os.environ,
                )
            except LLMConfigError as exc:
                if exc.code == "llm_config_missing_key":
                    raise HTTPException(422, LLM_NOT_CONFIGURED_MESSAGE) from exc
                raise HTTPException(409, str(exc)) from exc
        elif replay_adapter != "scripted":
            raise HTTPException(422, f"unsupported agent adapter: {replay_adapter}")
        if source_cost_budget is not None:
            try:
                replay_cost_budget = float(source_cost_budget)
            except (OverflowError, TypeError, ValueError) as exc:
                raise HTTPException(409, "source run has an invalid cost_budget_usd") from exc
            if replay_adapter == "llm" and (
                not math.isfinite(replay_cost_budget) or replay_cost_budget <= 0
            ):
                raise HTTPException(409, "source run has an invalid cost_budget_usd")
        else:
            replay_cost_budget = None
        replay_model_parameters: dict[str, Any] | None = None
        if replay_llm is not None and isinstance(source_llm, dict):
            replay_model_parameters = dict(source_llm.get("parameters") or {})
            replay_model_parameters["cost_budget_usd"] = str(replay_llm.cost_budget_usd)
        fallbacks: list[str] = []
        source_initial_state = source_snapshot.get("initial_state")
        if isinstance(source_initial_state, dict) and source_initial_state:
            initial_state = dict(source_initial_state)
        else:
            initial_state = dict(scenario_doc["initial_state"])
            fallbacks.append("initial_state")
        source_expected_contract = source_snapshot.get("expected_contract")
        if isinstance(source_expected_contract, dict):
            expected_contract = dict(source_expected_contract)
        else:
            expected_contract = dict(scenario_doc.get("expected_contract") or {})
            fallbacks.append("expected_contract")
        sandbox_suffix = uuid.uuid4().hex[:12]
        try:
            if profile_enabled():
                fresh_state = sandbox_identifiers(initial_state, sandbox_suffix)
            else:
                fresh_state = provision_sandbox(initial_state, sandbox_suffix)
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(409, f"sandbox provisioning unavailable: {exc}") from exc
        try:
            expected = int(expected_contract.get("expected_effect_count_for_this_arm", 1))
        except (OverflowError, TypeError, ValueError) as exc:
            raise HTTPException(
                409, "source run has an invalid expected_effect_count_for_this_arm"
            ) from exc
        source_component_required = bool(source_snapshot["component_evidence_required"])
        component_required = (
            env_flag("ASL_COMPONENT_EVIDENCE")
            or source_component_required
            or _plan_requires_component_evidence(compiled_faults)
        )
        replay_snapshot: dict[str, Any] = {
            "scenario_hash": scenario["content_hash"],
            "target_ref": target_id,
            "protocol_profile": scenario["protocol_profile"],
            "max_duration_seconds": max_duration_seconds,
            "cost_budget_usd": replay_cost_budget,
            "replay_of_run_id": run_id,
            "replay_mode": body.replay_mode,
            "replay_chain": replay_chain,
            "target_environment_profile": target["environment_profile"],
            "sandbox": fresh_state,
            "adapter": replay_adapter,
            "agent_profile": replay_agent,
            "strategy": replay_strategy,
            "strategy_config": replay_strategy_config,
            "provider_profile": replay_provider_profile,
            "attempt_plan": attempt_plan,
            "fault_plan": fault_plan,
            "component_evidence_required": component_required,
            "fault_compiler": fault_compiler_view,
            "observation": observation,
            "initial_state": initial_state,
            "expected_contract": expected_contract,
        }
        if replay_llm is not None:
            replay_snapshot["llm"] = {
                "provider": MODEL_PROVIDER,
                "model": replay_llm.model,
                "base_url": replay_llm.base_url,
                "prompt_version": PROMPT_VERSION,
                "tool_schema_sha256": TOOL_SCHEMA_SHA256,
                "cost_budget_usd": str(replay_llm.cost_budget_usd),
                "parameters": replay_model_parameters,
            }
        restored = [
            "adapter",
            "agent_profile",
            "attempt_plan",
            "cost_budget_usd",
            "fault_plan",
            "max_duration_seconds",
            "observation",
            "protocol_profile",
            "provider_profile",
            "strategy",
            "strategy_config",
        ]
        for field in ("initial_state", "expected_contract"):
            if field not in fallbacks:
                restored.append(field)
        overridden: list[str] = []
        if isinstance(source_compiler, dict):
            restored.append("fault_compiler")
        if component_required == source_component_required:
            restored.append("component_evidence_required")
        else:
            overridden.append("component_evidence_required")
        if replay_llm is not None:
            restored.append("llm")
        if body.replay_mode == "same_seed":
            restored.append("seed")
        else:
            overridden.append("seed")
        if body.target_override is not None:
            overridden.append("target_ref")
        else:
            restored.append("target_ref")
        replay_manifest = build_replay_manifest(
            source_run_id=run_id,
            source_scenario_id=str(run["scenario_id"]),
            source_seed=source_seed,
            source_snapshot=source_snapshot,
            source_sealed=source_sealed,
            replay_mode=body.replay_mode,
            seed=effective_seed,
            resolved={
                "scenario_hash": scenario["content_hash"],
                "target_ref": target_id,
                "protocol_profile": scenario["protocol_profile"],
                "max_duration_seconds": max_duration_seconds,
                "cost_budget_usd": (
                    str(replay_cost_budget) if replay_cost_budget is not None else None
                ),
                "adapter": replay_adapter,
                "agent_profile": replay_agent,
                "strategy": replay_strategy,
                "strategy_config": replay_strategy_config,
                "provider_profile": replay_provider_profile,
                "attempt_plan": attempt_plan,
                "fault_plan": fault_plan,
                "observation": observation,
                "initial_state": initial_state,
                "expected_contract": expected_contract,
                "component_evidence_required": component_required,
                "fault_compiler": fault_compiler_view,
                "llm": replay_snapshot.get("llm"),
            },
            restored=restored,
            overridden=overridden,
            fallbacks=fallbacks,
            chain=replay_chain,
            target=target_identity,
            snapshot=replay_snapshot,
        )
        replay_snapshot["replay_manifest"] = replay_manifest
        replay = repo.create_run(
            project_id=scenario["project_id"],
            scenario_id=scenario["id"],
            protocol_profile=scenario["protocol_profile"],
            agent_adapter=replay_adapter,
            seed=effective_seed,
            config_snapshot=replay_snapshot,
            model_provider=MODEL_PROVIDER if replay_llm is not None else None,
            model_name=replay_llm.model if replay_llm is not None else None,
            model_version=(
                str(replay_agent["model_version"])
                if replay_llm is not None and replay_agent.get("model_version")
                else None
            ),
            model_parameters=replay_model_parameters,
        )
        if compiled_faults.ledger_rows():
            try:
                proxy_store.schedule_fault_executions(
                    replay["run_id"],
                    compiled_faults.ledger_rows(),
                    seed=effective_seed,
                )
            except Exception:
                logger.exception(
                    "failed to schedule fault executions for replay run %s",
                    replay["run_id"],
                )
        proxy_faults = [dict(item.raw) for item in compiled_faults.proxy_items]
        mcp_url = target["endpoint"]
        if proxy_faults:
            mcp_url = _install_run_proxy(
                run_id=replay["run_id"],
                target_endpoint=target["endpoint"],
                proxy_fault=proxy_faults[0],
                protocol_profile=str(scenario["protocol_profile"]),
                request=request,
            )
        if run_database_name(replay["run_id"]) is not None:
            try:
                created_database = create_run_database(replay["run_id"])
                create_provider_run_database(replay["run_id"])
            except Exception as exc:
                logger.exception("failed to create replay run database for %s", replay["run_id"])
                run_proxies.pop(replay["run_id"], None)
                RunStore().finalize_run(
                    replay["run_id"],
                    state="ERROR",
                    result="ERROR",
                    error_code="RUN_DB_ISOLATION_UNAVAILABLE",
                )
                raise HTTPException(503, "run database isolation is unavailable") from exc
            replay_snapshot["isolation"] = {
                "profile": "database",
                "database": created_database,
                "provider_instance": bool(os.environ.get("PROVIDER_RUN_DATABASE_ADMIN_URL")),
            }
            replay_snapshot = seal_replay_snapshot(replay_snapshot)
            repo.update_run_config_snapshot(replay["run_id"], replay_snapshot)
            sandbox_url = os.environ.get("SANDBOX_DATABASE_URL")
            if sandbox_url:
                provision_sandbox(
                    initial_state,
                    sandbox_suffix,
                    url=url_for_database(sandbox_url, created_database),
                )
            provider_sandbox_url = os.environ.get("PROVIDER_SANDBOX_DATABASE_URL")
            if provider_sandbox_url and os.environ.get("PROVIDER_RUN_DATABASE_ADMIN_URL"):
                provision_sandbox(
                    initial_state,
                    sandbox_suffix,
                    url=url_for_database(provider_sandbox_url, created_database),
                )
        component_evidence: dict[str, str] | None = None
        if component_required:
            component_base = (
                os.environ.get("ASL_COMPONENT_EVIDENCE_BASE_URL") or str(request.base_url)
            ).rstrip("/")
            try:
                issued = _issue_component_capabilities(
                    RunStore(), replay["run_id"], base_url=component_base
                )
                _register_payment_evidence_channel(
                    replay["run_id"],
                    evidence_url=issued["url"],
                    token=issued["payment_token"],
                )
                try:
                    mcp_context_registered = register_mcp_component_context(
                        target["endpoint"],
                        run_id=replay["run_id"],
                        evidence_url=issued["url"],
                        token=issued["token"],
                    )
                except Exception:  # noqa: BLE001 - the target may not implement the route
                    mcp_context_registered = False
                if not mcp_context_registered:
                    logger.warning(
                        "MCP component context was not registered for %s", replay["run_id"]
                    )
            except Exception as exc:
                logger.exception("failed to establish component evidence for %s", replay["run_id"])
                run_proxies.pop(replay["run_id"], None)
                RunStore().finalize_run(
                    replay["run_id"],
                    state="ERROR",
                    result="ERROR",
                    error_code="COMPONENT_EVIDENCE_UNAVAILABLE",
                )
                raise HTTPException(503, "component evidence channel is unavailable") from exc
            component_evidence = {
                key: value for key, value in issued.items() if key != "payment_token"
            }
        target_pin = _target_pin(target["endpoint"], target["environment_profile"])
        replay_worker = runner or (
            execute_llm_refund if replay_adapter == "llm" else execute_scripted_refund
        )
        # An explicit LLM config already carries the restored cost budget; do
        # not round-trip it through a float override.
        replay_worker_cost_budget = None if replay_llm is not None else replay_cost_budget
        background_tasks.add_task(
            _run_job_in_worker_thread,
            replay_worker,
            replay["run_id"],
            mcp_url,
            fresh_state,
            expected,
            f"replay-{replay['run_id']}",
            attempts=attempt_plan["attempts"],
            attempt_origin=attempt_plan["attempt_origin"],
            same_idempotency_key=attempt_plan["same_idempotency_key"],
            parent_attempt_links=attempt_plan["parent_attempt_links"],
            concurrent=attempt_plan["concurrent"],
            crash_after_backend_success=attempt_plan["crash_after_backend_success"],
            protocol_profile=scenario["protocol_profile"],
            fault_plan=fault_plan,
            proxy_fault=(proxy_faults[0] if proxy_faults else None),
            target_environment_profile=target["environment_profile"],
            target_pin=target_pin,
            component_evidence=component_evidence,
            observation=observation,
            strategy=replay_strategy,
            strategy_config=replay_strategy_config,
            provider_profile=replay_provider_profile,
            max_duration_seconds=max_duration_seconds,
            cost_budget_usd=replay_worker_cost_budget,
            llm_config=replay_llm,
        )
        return JSONResponse(
            {**replay, "seed": effective_seed, "config_snapshot": replay_snapshot},
            status_code=202,
            headers={"Location": f"/api/v1/runs/{replay['run_id']}"},
        )

    return app


app = build_app() if os.environ.get("ASL_CONTROL_API_TOKEN") else None
