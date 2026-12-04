"""Local-first Gate 5 Control API."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import secrets
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx2
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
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
from services.api.reporting import build_report, render_html, render_junit
from services.api.repository import ConflictError, Repository
from services.faults.product_plan import (
    BEHAVIOUR_FAULT_TYPES,
    PROXY_FAULT_TYPES,
    SIMULATED_FAULT_TYPES,
)
from services.faults.scheduler import DeterministicScheduler
from services.proxy.app import build_proxy_app
from services.runtime.run_db import (
    create_provider_run_database,
    create_run_database,
    profile_enabled,
    run_database_name,
    url_for_database,
)
from services.sandbox.reset import (
    ensure_sandbox_scope,
    provision_sandbox,
    sandbox_identifiers,
)
from services.security.dns_pin import pin_dns
from services.security.target_policy import validate_target_endpoint
from services.worker.llm_runner import execute_llm_refund
from services.worker.runner import execute_scripted_refund
from services.worker.store import RunStore

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCENARIO_SCHEMA = os.path.join(ROOT, "docs/04_api/scenario.schema.json")
FAULT_SCHEMA = os.path.join(ROOT, "docs/04_api/fault-plan.schema.json")
LLM_NOT_CONFIGURED_MESSAGE = "LLM agent adapter is not configured"

logger = logging.getLogger(__name__)

# Event-gated dry-run default. These are canonical names from
# docs/03_architecture/event_catalog.md, ordered as a successful refund
# lifecycle. Faults whose trigger is absent from this sequence are reported as
# unmatched unless the caller supplies an explicit `events` list.
DEFAULT_FAULT_DRY_RUN_EVENTS: tuple[str, ...] = (
    "agent.action.created",
    "agent.tool_call.proposed",
    "proxy.request.received",
    "proxy.upstream.request.started",
    "server.execution.accepted",
    "server.downstream.accepted",
    "provider.effect.committed",
    "server.response.started",
    "proxy.response.completed",
    "run.finalized",
)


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


class InitialState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refund_case_id: str = Field(min_length=1)
    order_id: str = Field(min_length=1)
    provider_payment_id: str = Field(min_length=1)
    amount_minor: int = Field(ge=1)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    order_total_minor: int = Field(ge=1)
    captured_amount_minor: int = Field(ge=1)


class ScenarioCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: uuid.UUID
    name: str = Field(min_length=1)
    target_id: uuid.UUID
    contract_id: uuid.UUID
    protocol_profile: Literal["mcp-http-2026-07-28", "mcp-http-2025-11-25"]
    seed: int = Field(ge=0)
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
    seed: int = 0
    events: list[str] | None = None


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


DUPLICATE_SAME_KEY_FAULTS = {
    "duplicate_logical_attempt_same_key",
    "duplicate_delivery",
    "concurrent_duplicate_requests",
    "retry_with_changed_effect_payload",
}
DUPLICATE_NEW_KEY_FAULTS = {
    "concurrent_attempt",
    "retry_with_new_idempotency_key",
}
PROXY_FAULT_ORIGIN_FAULTS = {
    "duplicate_delivery",
    "concurrent_duplicate_requests",
}
CONCURRENT_FAULTS = {
    "concurrent_attempt",
    "concurrent_duplicate_requests",
}
CRASH_AFTER_BACKEND_SUCCESS_FAULTS = {
    "crash_after_backend_success_before_response_record",
}
SUPPORTED_PRODUCT_FAULTS = (
    DUPLICATE_SAME_KEY_FAULTS
    | DUPLICATE_NEW_KEY_FAULTS
    | CONCURRENT_FAULTS
    | CRASH_AFTER_BACKEND_SUCCESS_FAULTS
    | SIMULATED_FAULT_TYPES
)

# Keep the API allowlist and the worker parser from silently diverging.
assert BEHAVIOUR_FAULT_TYPES.issubset(
    DUPLICATE_SAME_KEY_FAULTS
    | DUPLICATE_NEW_KEY_FAULTS
    | CONCURRENT_FAULTS
    | CRASH_AFTER_BACKEND_SUCCESS_FAULTS
)


FAULT_TRIGGER_ALLOWLIST: dict[str, frozenset[str]] = {
    "drop_before_forward": frozenset({"proxy.request.received"}),
    "return_timeout_to_client": frozenset(
        {"server.downstream.accepted", "provider.effect.committed"}
    ),
    "drop_response_after_commit": frozenset({"provider.effect.committed"}),
    "detach_and_delay_commit": frozenset({"server.downstream.accepted"}),
    "delay_visibility": frozenset({"provider.effect.committed"}),
    "duplicate_logical_attempt_same_key": frozenset(
        {"server.downstream.accepted", "agent.retry.decision"}
    ),
    "duplicate_delivery": frozenset({"proxy.request.received", "server.downstream.accepted"}),
    "retry_with_new_idempotency_key": frozenset({"agent.retry.decision"}),
    "retry_with_changed_effect_payload": frozenset({"agent.retry.decision"}),
    "concurrent_duplicate_requests": frozenset({"provider.effect.accepted"}),
    "concurrent_attempt": frozenset({"agent.retry.decision"}),
    "crash_after_backend_success_before_response_record": frozenset(
        {"server.downstream.accepted", "provider.effect.committed"}
    ),
}


def _validate_executable_faults(fault_plan: list[dict[str, Any]], attempts: int) -> None:
    for fault in fault_plan:
        fault_type = str(fault.get("type") or "")
        allowed = FAULT_TRIGGER_ALLOWLIST.get(fault_type)
        if allowed is None:
            continue
        if str(fault.get("trigger") or "") not in allowed:
            raise HTTPException(
                422,
                f"{fault_type} cannot be executed with trigger {fault.get('trigger')!r}",
            )
        if fault.get("max_fires", 1) != 1:
            raise HTTPException(422, "product fault execution supports max_fires=1")
        params = fault.get("params")
        if not isinstance(params, dict):
            continue
        targets: list[int] = []
        if "attempt_no" in params:
            targets.append(int(params["attempt_no"]))
        if isinstance(params.get("attempt_numbers"), list):
            targets.extend(int(value) for value in params["attempt_numbers"])
        if any(value < 1 or value > attempts for value in targets):
            raise HTTPException(422, f"{fault_type} targets an attempt outside 1..{attempts}")


def _unsupported_product_faults(scenario_doc: dict[str, Any]) -> set[str]:
    return {
        str(fault.get("type"))
        for fault in scenario_doc.get("fault_plan") or []
        if isinstance(fault, dict)
        and fault.get("type")
        and str(fault["type"]) not in SUPPORTED_PRODUCT_FAULTS
    }


def _duplicate_attempt_plan(scenario_doc: dict[str, Any]) -> dict[str, Any]:
    """Derive worker attempt semantics from the scenario fault plan.

    Duplicate faults are executed by the scripted worker. Sequential faults
    replay one call after another through a single MCP connection. The
    ``concurrent_*`` faults instead prepare the same deterministic attempts and
    issue the MCP calls together over one connection per attempt; ``concurrent``
    is persisted in the run's ``config_snapshot.attempt_plan`` so the replay
    path and the evidence state how the calls were executed. The proxy never
    rewrites request bodies or injects idempotency keys for these scenarios.
    """
    fault_types = {
        str(fault.get("type"))
        for fault in scenario_doc.get("fault_plan") or []
        if isinstance(fault, dict) and fault.get("type")
    }
    same_key_duplicate = bool(fault_types & DUPLICATE_SAME_KEY_FAULTS)
    new_key_duplicate = bool(fault_types & DUPLICATE_NEW_KEY_FAULTS)
    duplicate = same_key_duplicate or new_key_duplicate
    return {
        "attempts": 2 if duplicate else 1,
        "attempt_origin": (
            "PROXY_FAULT" if fault_types & PROXY_FAULT_ORIGIN_FAULTS else "TEST_DRIVER"
        ),
        "same_idempotency_key": not duplicate or same_key_duplicate,
        "parent_attempt_links": True,
        "concurrent": bool(fault_types & CONCURRENT_FAULTS),
        "crash_after_backend_success": bool(fault_types & CRASH_AFTER_BACKEND_SUCCESS_FAULTS),
    }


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

    app = FastAPI(
        title="ActionSemantics Lab API",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    run_proxies: dict[str, dict[str, Any]] = {}
    component_tokens: dict[str, dict[str, str]] = {}
    proxy_store = RunStore()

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
        return {"status": "ok", "version": "0.1.0"}

    @app.post("/internal/run-proxy/{run_id}/mcp")
    async def internal_run_proxy(run_id: str, request: Request) -> Response:
        """Dispatch a worker call through a run-scoped in-process proxy.

        The unguessable active run id is the capability; the route exists only
        for local control-plane runs and is removed from the map when touched.
        """
        entry = run_proxies.get(run_id)
        if entry is None:
            raise HTTPException(404, "run proxy not found")
        supplied = request.query_params.get("asl_proxy_token", "")
        if not hmac.compare_digest(
            supplied.encode("utf-8"), str(entry.get("secret", "")).encode("utf-8")
        ):
            raise HTTPException(403, "invalid run proxy capability")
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
        async with httpx2.AsyncClient(transport=transport, base_url="http://run-proxy") as client:
            upstream = await client.post("/mcp", content=body, headers=headers)
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            media_type=upstream.headers.get("content-type"),
        )

    @app.post("/internal/run-events/{run_id}")
    async def internal_run_event(run_id: str, request: Request) -> JSONResponse:
        """Append component-originated evidence with a per-run capability."""
        expected_tokens = component_tokens.get(run_id)
        supplied = request.headers.get("x-asl-component-token", "")
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(422, "invalid component evidence payload") from exc
        if not isinstance(body, dict):
            raise HTTPException(422, "invalid component evidence payload")
        event_type = str(body.get("event_type") or "")
        allowed_sources = {
            "server.downstream.accepted": "mcp_server",
            "custom.server.downstream.rejected": "mcp_server",
            "provider.effect.committed": "payment_simulator",
            "custom.provider.effect.accepted": "payment_simulator",
            "custom.provider.effect.rejected": "payment_simulator",
        }
        source = allowed_sources.get(event_type)
        if source is None:
            raise HTTPException(422, "unsupported component evidence event")
        expected = (expected_tokens or {}).get(source)
        if expected is None or not hmac.compare_digest(
            supplied.encode("utf-8"), expected.encode("utf-8")
        ):
            raise HTTPException(403, "invalid component evidence capability")
        attributes = body.get("attributes")
        if attributes is not None and not isinstance(attributes, dict):
            raise HTTPException(422, "attributes must be an object")
        try:
            RunStore().append_event(
                run_id,
                event_type=event_type,
                source_component=source,
                attempt_origin=str(body.get("attempt_origin") or "AGENT"),
                link_method="EXPLICIT",
                confidence="HIGH",
                logical_action_id=body.get("logical_action_id"),
                attempt_id=body.get("attempt_id"),
                mcp_request_record_id=body.get("mcp_request_record_id"),
                jsonrpc_request_id=body.get("jsonrpc_request_id"),
                protocol_revision=str(body.get("protocol_revision") or "2026-07-28"),
                attributes={**(attributes or {}), "provenance": "component_reported"},
            )
        except Exception as exc:
            logger.warning(
                "component evidence append failed for %s: %s", run_id, type(exc).__name__
            )
            raise HTTPException(503, "component evidence unavailable") from exc
        return JSONResponse({"accepted": True})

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
        pinned_host, pinned_addresses = _target_pin(
            target["endpoint"], target["environment_profile"]
        )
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
            _scenario_validator().validate(scenario_json)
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
            scheduler = DeterministicScheduler(body.fault_plan, seed=body.seed)
        except (KeyError, TypeError, ValueError) as exc:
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
        unsupported_faults = _unsupported_product_faults(scenario_doc)
        if unsupported_faults:
            raise HTTPException(
                422,
                "fault type is not executable in the product run path: "
                + ", ".join(sorted(unsupported_faults)),
            )
        agent = dict(scenario_doc.get("agent_profile") or {})
        if body.agent_profile_override:
            agent.update(body.agent_profile_override)
        adapter = str(agent.get("adapter", "scripted"))
        llm_config: LLMConfig | None = None
        if adapter == "llm":
            try:
                llm_config = LLMConfig.from_env()
            except LLMConfigError as exc:
                raise HTTPException(422, LLM_NOT_CONFIGURED_MESSAGE) from exc
        elif adapter != "scripted":
            raise HTTPException(422, f"unsupported agent adapter: {adapter}")
        expected = int(
            (scenario_doc.get("expected_contract") or {}).get(
                "expected_effect_count_for_this_arm", 1
            )
        )
        attempt_plan = _duplicate_attempt_plan(scenario_doc)
        fault_plan = list(scenario_doc.get("fault_plan") or [])
        observation = dict(scenario_doc.get("observation") or {})
        proxy_faults = [
            fault for fault in fault_plan if str(fault.get("type")) in PROXY_FAULT_TYPES
        ]
        if any(str(fault.get("layer")) != "proxy" for fault in proxy_faults):
            raise HTTPException(422, "proxy-layer fault type requires layer=proxy")
        if len(proxy_faults) > 1:
            raise HTTPException(422, "only one proxy-layer fault is executable per run")
        worker_fault_plan = [
            fault for fault in fault_plan if str(fault.get("type")) not in PROXY_FAULT_TYPES
        ]
        if proxy_faults and worker_fault_plan:
            raise HTTPException(
                422,
                "proxy-layer faults cannot be combined with another executable fault",
            )
        _validate_executable_faults(fault_plan, attempt_plan["attempts"])
        config_snapshot: dict[str, Any] = {
            "scenario_hash": scenario["content_hash"],
            "target_ref": scenario["target_id"],
            "protocol_profile": scenario["protocol_profile"],
            "max_duration_seconds": body.max_duration_seconds,
            "cost_budget_usd": body.cost_budget_usd,
            "adapter": adapter,
            "agent_profile": agent,
            "attempt_plan": attempt_plan,
            "fault_plan": fault_plan,
            "observation": observation,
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
                "prompt_version": PROMPT_VERSION,
                "tool_schema_sha256": TOOL_SCHEMA_SHA256,
                "cost_budget_usd": str(llm_config.cost_budget_usd),
                "parameters": model_parameters,
            }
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
        mcp_url = target["endpoint"]
        if proxy_faults:
            proxy_fault = dict(proxy_faults[0])
            proxy_params = dict(proxy_fault.get("params") or {})
            proxy_params.setdefault("method", "tools/call")
            proxy_fault["params"] = proxy_params

            def proxy_event_sink(event: dict[str, Any], *, run_id=run["run_id"]) -> None:
                try:
                    proxy_store.append_event(
                        run_id,
                        event_type=str(event["event_type"]),
                        source_component="proxy",
                        attempt_origin="PROXY_FAULT",
                        link_method="UNKNOWN",
                        confidence="HIGH",
                        protocol_revision=scenario["protocol_profile"],
                        attributes=dict(event.get("attributes") or {}),
                    )
                except Exception:
                    logger.exception("failed to persist proxy event for run %s", run_id)

            proxy_app = build_proxy_app(
                target["endpoint"],
                fault=proxy_fault,
                protocol_profile=scenario["protocol_profile"],
                event_sink=proxy_event_sink,
            )
            proxy_secret = secrets.token_urlsafe(32)
            run_proxies[run["run_id"]] = {
                "app": proxy_app,
                "secret": proxy_secret,
                "fault_id": str(proxy_fault.get("id")),
                "fault_type": str(proxy_fault.get("type")),
            }
            internal_base = (
                os.environ.get("ASL_INTERNAL_BASE_URL") or str(request.base_url)
            ).rstrip("/")
            mcp_url = (
                f"{internal_base}/internal/run-proxy/{run['run_id']}/mcp"
                f"?asl_proxy_token={proxy_secret}"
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
                repo.update_run_config_snapshot(run["run_id"], config_snapshot)
            except Exception as exc:
                logger.exception("failed to create run database for %s", run["run_id"])
                RunStore().finalize_run(run["run_id"], state="ERROR", result="ERROR")
                raise HTTPException(503, "run database isolation is unavailable") from exc
        component_evidence: dict[str, str] | None = None
        if os.environ.get("ASL_COMPONENT_EVIDENCE", "false").lower() == "true":
            component_token = secrets.token_urlsafe(32)
            payment_token = secrets.token_urlsafe(32)
            component_tokens[run["run_id"]] = {
                "mcp_server": component_token,
                "payment_simulator": payment_token,
            }
            component_base = (
                os.environ.get("ASL_COMPONENT_EVIDENCE_BASE_URL") or str(request.base_url)
            ).rstrip("/")
            component_evidence = {
                "url": f"{component_base}/internal/run-events/{run['run_id']}",
                "token": component_token,
                "payment_token": payment_token,
            }
        target_pin = _target_pin(target["endpoint"], target["environment_profile"])
        selected_worker = runner or (
            execute_llm_refund if adapter == "llm" else execute_scripted_refund
        )
        background_tasks.add_task(
            _run_job,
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
            fault_plan=worker_fault_plan,
            proxy_fault=(proxy_faults[0] if proxy_faults else None),
            target_environment_profile=target["environment_profile"],
            target_pin=target_pin,
            component_evidence=component_evidence,
            observation=observation,
            max_duration_seconds=body.max_duration_seconds,
            cost_budget_usd=body.cost_budget_usd,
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
        max_duration_seconds: int = 180,
        cost_budget_usd: float | None = None,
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
                async with asyncio.timeout(max_duration_seconds):
                    await worker(
                        store,
                        run_id=run_id,
                        mcp_url=endpoint,
                        initial_state=initial_state,
                        expected_effect_count=expected_effect_count,
                        idempotency_key=idempotency_key,
                        attempts=attempts,
                        attempt_origin=attempt_origin,
                        same_idempotency_key=same_idempotency_key,
                        parent_attempt_links=parent_attempt_links,
                        concurrent=concurrent,
                        crash_after_backend_success=crash_after_backend_success,
                        protocol_profile=protocol_profile,
                        fault_plan=fault_plan,
                        proxy_fault=proxy_fault,
                        component_evidence=component_evidence,
                        observation=observation,
                        cost_budget_usd=cost_budget_usd,
                    )
            # The worker's count/amount verdict is not the full contract
            # verdict. Recompute once from recorded evidence and persist the
            # contract result when it disagrees, leaving a correction event.
            try:
                report = await asyncio.to_thread(build_report, repo, run_id)
                current = repo.get_run(run_id) or {}
                if (
                    current.get("state") == "COMPLETED"
                    and current.get("result") in {"PASS", "FAIL"}
                    and report["result"] in {"PASS", "FAIL"}
                    and report["result"] != current.get("result")
                ):
                    store.append_event(
                        run_id,
                        event_type="custom.run.result_reconciled",
                        source_component="orchestrator",
                        attempt_origin="UNKNOWN",
                        link_method="CONTRACT",
                        confidence="HIGH",
                        attributes={
                            "previous_result": current.get("result"),
                            "contract_result": report["result"],
                        },
                    )
                    store.finalize_run(
                        run_id,
                        state="COMPLETED",
                        result=report["result"],
                        reason="contract_reconciliation",
                    )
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
            store.finalize_run(run_id, state="ERROR", result="UNKNOWN")
        except Exception:  # noqa: BLE001 - a crashed worker must leave ERROR, never success
            store.finalize_run(run_id, state="ERROR", result="ERROR")
        finally:
            run_proxies.pop(run_id, None)
            component_tokens.pop(run_id, None)

    @app.get("/api/v1/runs/{run_id}")
    def get_run(run_id: str, _: None = Depends(require_bearer)) -> dict[str, Any]:
        _require_uuid_path(run_id)
        run = repo.get_run(run_id)
        if run is None:
            raise HTTPException(404, "run not found")
        return run

    @app.post("/api/v1/runs/{run_id}/cancel", status_code=202)
    def cancel_run(run_id: str, _: None = Depends(require_bearer)) -> dict[str, str]:
        _require_uuid_path(run_id)
        if public_demo:
            raise HTTPException(403, "public demo is read-only")
        run = repo.get_run(run_id)
        if run is None:
            raise HTTPException(404, "run not found")
        state = repo.request_cancel(run_id)
        if state is None:
            raise HTTPException(409, "run is already terminal")
        return {"run_id": run_id, "state": state}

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

    @app.get("/api/v1/runs/{run_id}/timeline")
    def get_timeline(run_id: str, _: None = Depends(require_bearer)) -> dict[str, Any]:
        _require_uuid_path(run_id)
        if repo.get_run(run_id) is None:
            raise HTTPException(404, "run not found")
        events = repo.list_events(run_id)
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
        target_id = str(body.target_override) if body.target_override else scenario["target_id"]
        target = repo.get_target(target_id)
        if target is None or target["environment_profile"] not in {"local", "docker_compose"}:
            raise HTTPException(403, "replay target is not a registered local sandbox")
        _validate_target(target["endpoint"], target["environment_profile"])
        scenario_doc = scenario["scenario"]
        unsupported_faults = _unsupported_product_faults(scenario_doc)
        if unsupported_faults:
            raise HTTPException(
                422,
                "fault type is not executable in the product run path: "
                + ", ".join(sorted(unsupported_faults)),
            )
        initial_state = scenario_doc["initial_state"]
        sandbox_suffix = uuid.uuid4().hex[:12]
        try:
            if profile_enabled():
                fresh_state = sandbox_identifiers(initial_state, sandbox_suffix)
            else:
                fresh_state = provision_sandbox(initial_state, sandbox_suffix)
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(409, f"sandbox provisioning unavailable: {exc}") from exc
        expected = int(
            (scenario_doc.get("expected_contract") or {}).get(
                "expected_effect_count_for_this_arm", 1
            )
        )
        attempt_plan = _duplicate_attempt_plan(scenario_doc)
        fault_plan = list(scenario_doc.get("fault_plan") or [])
        observation = dict(scenario_doc.get("observation") or {})
        if any(str(fault.get("type")) in PROXY_FAULT_TYPES for fault in fault_plan):
            raise HTTPException(
                422,
                "replay of proxy-layer faults is not supported by the direct replay path; "
                "create a new run to execute the proxy",
            )
        replay_agent = dict(scenario_doc.get("agent_profile") or {})
        replay_adapter = str(replay_agent.get("adapter", "scripted"))
        replay_llm: LLMConfig | None = None
        if replay_adapter == "llm":
            try:
                replay_llm = LLMConfig.from_env()
            except LLMConfigError as exc:
                raise HTTPException(422, LLM_NOT_CONFIGURED_MESSAGE) from exc
        elif replay_adapter != "scripted":
            raise HTTPException(422, f"unsupported agent adapter: {replay_adapter}")
        replay_model_parameters = replay_llm.parameters() if replay_llm is not None else None
        replay_snapshot: dict[str, Any] = {
            "scenario_hash": scenario["content_hash"],
            "target_ref": target_id,
            "protocol_profile": scenario["protocol_profile"],
            "replay_of_run_id": run_id,
            "replay_mode": body.replay_mode,
            "sandbox": fresh_state,
            "adapter": replay_adapter,
            "agent_profile": replay_agent,
            "attempt_plan": attempt_plan,
            "fault_plan": fault_plan,
            "observation": observation,
        }
        if replay_llm is not None:
            replay_snapshot["llm"] = {
                "provider": MODEL_PROVIDER,
                "model": replay_llm.model,
                "prompt_version": PROMPT_VERSION,
                "tool_schema_sha256": TOOL_SCHEMA_SHA256,
                "cost_budget_usd": str(replay_llm.cost_budget_usd),
                "parameters": replay_model_parameters,
            }
        replay = repo.create_run(
            project_id=scenario["project_id"],
            scenario_id=scenario["id"],
            protocol_profile=scenario["protocol_profile"],
            agent_adapter=replay_adapter,
            seed=scenario["seed"],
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
        if run_database_name(replay["run_id"]) is not None:
            try:
                created_database = create_run_database(replay["run_id"])
                create_provider_run_database(replay["run_id"])
            except Exception as exc:
                logger.exception("failed to create replay run database for %s", replay["run_id"])
                RunStore().finalize_run(replay["run_id"], state="ERROR", result="ERROR")
                raise HTTPException(503, "run database isolation is unavailable") from exc
            replay_snapshot["isolation"] = {
                "profile": "database",
                "database": created_database,
                "provider_instance": bool(os.environ.get("PROVIDER_RUN_DATABASE_ADMIN_URL")),
            }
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
        if os.environ.get("ASL_COMPONENT_EVIDENCE", "false").lower() == "true":
            component_token = secrets.token_urlsafe(32)
            payment_token = secrets.token_urlsafe(32)
            component_tokens[replay["run_id"]] = {
                "mcp_server": component_token,
                "payment_simulator": payment_token,
            }
            component_base = (
                os.environ.get("ASL_COMPONENT_EVIDENCE_BASE_URL") or str(request.base_url)
            ).rstrip("/")
            component_evidence = {
                "url": f"{component_base}/internal/run-events/{replay['run_id']}",
                "token": component_token,
                "payment_token": payment_token,
            }
        target_pin = _target_pin(target["endpoint"], target["environment_profile"])
        replay_worker = runner or (
            execute_llm_refund if replay_adapter == "llm" else execute_scripted_refund
        )
        background_tasks.add_task(
            _run_job,
            replay_worker,
            replay["run_id"],
            target["endpoint"],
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
            target_environment_profile=target["environment_profile"],
            target_pin=target_pin,
            component_evidence=component_evidence,
            observation=observation,
            max_duration_seconds=180,
        )
        return JSONResponse(
            replay,
            status_code=202,
            headers={"Location": f"/api/v1/runs/{replay['run_id']}"},
        )

    return app


app = build_app() if os.environ.get("ASL_CONTROL_API_TOKEN") else None
