"""Gate 6 security matrix: API auth, SSRF, DB roles, Oracle isolation."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import uuid
from typing import Any

import httpx2
import psycopg
import pytest

from services.api.app import build_app
from tests.protocol.uvicorn_runner import start_asgi_app, stop_asgi_app

pytestmark = [pytest.mark.integration, pytest.mark.security]

PG_HOST = os.environ.get("ASL_PG_HOST", "127.0.0.1")
PG_PORT = os.environ.get("ASL_PG_PORT", "55432")
ROLE_URLS = {
    "control": f"postgresql://asl_control_login:local-control-only-change-me@{PG_HOST}:{PG_PORT}/actionsemantics",
    "business": f"postgresql://asl_business_login:local-business-only-change-me@{PG_HOST}:{PG_PORT}/actionsemantics",
    "payment": f"postgresql://asl_payment_login:local-payment-only-change-me@{PG_HOST}:{PG_PORT}/actionsemantics",
    "oracle": f"postgresql://asl_oracle_login:local-oracle-only-change-me@{PG_HOST}:{PG_PORT}/actionsemantics",
}
TOKEN = "test-control-token"
DUMMY_ID = str(uuid.uuid4())


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def _denied(role: str, sql: str) -> None:
    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        psycopg.connect(ROLE_URLS[role], autocommit=True) as conn,
        conn.cursor() as cur,
    ):
        cur.execute(sql)


def test_control_login_cannot_mutate_evidence_or_contracts() -> None:
    for sql in [
        "UPDATE control.run_events SET event_type='x'",
        "DELETE FROM control.run_events",
        "TRUNCATE control.run_events",
        "UPDATE control.oracle_snapshots SET outcome='UNKNOWN'",
        "DELETE FROM control.oracle_snapshots",
        "UPDATE control.effect_contracts SET version=2",
        "DELETE FROM control.effect_contracts",
        "UPDATE control.scenarios SET name='x'",
        "DELETE FROM control.scenarios",
        "UPDATE control.artifacts SET storage_key='x'",
        "DELETE FROM control.artifacts",
        "UPDATE control.run_verdicts SET status='PASS'",
        "DELETE FROM control.run_verdicts",
    ]:
        _denied("control", sql)


def test_payment_login_cannot_mutate_effect_ledger_or_key_records() -> None:
    for sql in [
        "UPDATE provider.refund_effects SET amount_minor=1",
        "DELETE FROM provider.refund_effects",
        "DELETE FROM provider.refund_jobs",
        "DELETE FROM provider.idempotency_records",
        "DELETE FROM provider.evidence_channels",
        "DELETE FROM business.refund_read_model",
        "TRUNCATE provider.refund_jobs",
    ]:
        _denied("payment", sql)


def test_business_login_cannot_delete_orders_or_write_the_projection() -> None:
    for sql in [
        "DELETE FROM business.orders",
        "DELETE FROM business.refund_cases",
        "UPDATE business.refund_read_model SET visible_effect_count=99",
        (
            "INSERT INTO business.refund_read_model (refund_case_id, visible_effect_count) "
            "VALUES ('CASE-X', 1)"
        ),
        "TRUNCATE business.orders",
    ]:
        _denied("business", sql)


def test_oracle_cannot_read_digests_whole_rows_or_mcp_tables() -> None:
    for sql in [
        "SELECT payload_hash FROM provider.idempotency_records LIMIT 1",
        "SELECT * FROM provider.idempotency_records LIMIT 1",
        "SELECT provider_payload_hash FROM provider.refund_effects LIMIT 1",
        "SELECT * FROM provider.refund_effects LIMIT 1",
        "SELECT payload_hash FROM provider.refund_jobs LIMIT 1",
        "SELECT idempotency_key_digest FROM provider.refund_jobs LIMIT 1",
        "SELECT * FROM provider.refund_jobs LIMIT 1",
        "SELECT * FROM business.orders LIMIT 1",
        "SELECT provider_payment_id FROM provider.payment_authorizations LIMIT 1",
        "SELECT COUNT(*) FROM control.run_events",
    ]:
        _denied("oracle", sql)


def test_oracle_cannot_write_any_business_or_provider_table() -> None:
    for sql in [
        "UPDATE business.orders SET total_minor=total_minor",
        "DELETE FROM business.refund_cases",
        (
            "INSERT INTO provider.payment_authorizations "
            "(provider_payment_id, order_id, currency, captured_amount_minor) "
            "VALUES ('PAY-X', 'ORDER-X', 'USD', 1)"
        ),
        "DELETE FROM provider.payment_authorizations",
        "UPDATE provider.refund_effects SET amount_minor=amount_minor",
        (
            "INSERT INTO provider.idempotency_records "
            "(provider_scope, idempotency_key_digest, payload_hash, state) "
            "VALUES ('scope', 'digest', 'hash', 'IN_PROGRESS')"
        ),
        "DELETE FROM provider.idempotency_records",
    ]:
        _denied("oracle", sql)


def test_oracle_authorized_columns_and_read_projection() -> None:
    with psycopg.connect(ROLE_URLS["oracle"], autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT effect_id, refund_case_id, order_id, provider_payment_id, amount_minor, "
            "currency, provider_scope, provider_operation_id, committed_at "
            "FROM provider.refund_effects LIMIT 1"
        )
        cur.fetchall()
        cur.execute(
            "SELECT provider_operation_id, refund_case_id, order_id, provider_payment_id, "
            "amount_minor, currency, state, accepted_at, scheduled_commit_at, "
            "completed_at, completed_effect_id FROM provider.refund_jobs LIMIT 1"
        )
        cur.fetchall()
        cur.execute("SELECT refund_case_id, order_id FROM business.refund_cases LIMIT 1")
        cur.fetchall()
        cur.execute(
            "SELECT refund_case_id, visible_effect_count FROM business.refund_read_model LIMIT 1"
        )
        cur.fetchall()


def test_login_and_group_roles_have_no_escalation_attributes() -> None:
    with psycopg.connect(ROLE_URLS["control"], autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
            "FROM pg_roles WHERE rolname = ANY(%s) ORDER BY rolname",
            (
                [
                    "asl_control_login",
                    "asl_business_login",
                    "asl_payment_login",
                    "asl_oracle_login",
                    "asl_sandbox_login",
                    "asl_control_rw",
                    "asl_business_writer",
                    "asl_payment_writer",
                    "asl_oracle_ro",
                    "asl_sandbox_writer",
                ],
            ),
        )
        rows = cur.fetchall()
        assert len(rows) == 10
        for row in rows:
            name, can_login, *attributes = row
            assert not any(attributes), row
            assert can_login is (name.endswith("_login")), row
        # The run admin is intentionally CREATEDB-only: it clones empty
        # per-run databases and is never a data role.
        cur.execute(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
            "FROM pg_roles WHERE rolname = 'asl_run_admin_login'"
        )
        run_admin = cur.fetchone()
        assert run_admin == (False, True, False, False)


def test_default_privileges_are_fail_closed_for_future_tables() -> None:
    """Tables created by the migration owner get SELECT only, never writes."""
    checks = {
        "control": {"asl_control_login": (True, False)},
        "business": {"asl_business_login": (True, False)},
        "provider": {"asl_payment_login": (True, False)},
    }
    no_default_access = {
        "control": [
            "asl_business_login",
            "asl_payment_login",
            "asl_oracle_login",
            "asl_sandbox_login",
            "asl_run_admin_login",
        ],
        "business": [
            "asl_control_login",
            "asl_payment_login",
            "asl_oracle_login",
            "asl_sandbox_login",
            "asl_run_admin_login",
        ],
        "provider": [
            "asl_control_login",
            "asl_business_login",
            "asl_oracle_login",
            "asl_sandbox_login",
            "asl_run_admin_login",
        ],
    }
    bootstrap_url = os.environ.get("MIGRATION_DATABASE_URL", "").replace(
        "postgresql+psycopg://", "postgresql://"
    )
    if not bootstrap_url:
        pytest.skip("MIGRATION_DATABASE_URL is not configured")
    with psycopg.connect(bootstrap_url) as conn, conn.cursor() as cur:
        try:
            for schema in ("control", "business", "provider"):
                cur.execute(f"CREATE TABLE {schema}.acl_probe_gate6 (id INT)")
                for role, (can_select, can_write) in checks[schema].items():
                    assert cur.execute(
                        "SELECT has_table_privilege(%s, %s, 'SELECT')",
                        (role, f"{schema}.acl_probe_gate6"),
                    ).fetchone() == (can_select,), (schema, role)
                    for privilege in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                        assert cur.execute(
                            "SELECT has_table_privilege(%s, %s, %s)",
                            (role, f"{schema}.acl_probe_gate6", privilege),
                        ).fetchone() == (can_write,), (schema, role, privilege)
                for role in no_default_access[schema]:
                    assert cur.execute(
                        "SELECT has_table_privilege(%s, %s, 'SELECT')",
                        (role, f"{schema}.acl_probe_gate6"),
                    ).fetchone() == (False,), (schema, role)
        finally:
            conn.rollback()


def _concrete_path(path: str) -> str:
    """Replace every ``{param}`` segment with a syntactically valid id."""
    return re.sub(r"\{[^}]+\}", DUMMY_ID, path)


def _api_route_matrix() -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """Introspect the built app so a new route cannot escape the auth test."""
    app = build_app(token=TOKEN)
    bearer: set[tuple[str, str]] = set()
    internal: set[tuple[str, str]] = set()
    registered = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", None)
        if not path or not methods:
            continue
        registered.add(path)
        for method in methods:
            if method in {"HEAD", "OPTIONS"} or path == "/health":
                continue
            if path.startswith("/internal/"):
                internal.add((method, path))
            else:
                bearer.add((method, path))
    assert "/docs" not in registered
    assert "/redoc" not in registered
    assert "/openapi.json" not in registered
    assert ("GET", "/api/v1/fault-plans/support") in bearer
    assert internal == {
        ("POST", "/internal/run-events/{run_id}"),
        ("POST", "/internal/run-proxy/{run_id}/mcp"),
        ("GET", "/internal/runs/{run_id}/proxy-config"),
        ("POST", "/internal/runs/{run_id}/proxy-events"),
    }
    return bearer, internal


async def test_every_non_health_api_endpoint_requires_401(
    api_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The proxy evidence endpoint returns 503 until its separate token is
    # configured; configure it so the uniform 401 invariant is exercised.
    monkeypatch.setenv("ASL_PROXY_EVIDENCE_TOKEN", "test-proxy-evidence-token")
    api_url = api_factory()
    bearer_routes, internal_routes = _api_route_matrix()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        for method, path in sorted(bearer_routes):
            concrete = _concrete_path(path)
            without = await client.request(method, concrete, json={})
            assert without.status_code == 401, (method, path, without.status_code)
            wrong = await client.request(
                method,
                concrete,
                headers={"Authorization": "Bearer wrong"},
                json={},
            )
            assert wrong.status_code == 401, (method, path, wrong.status_code)
        for method, path in sorted(internal_routes):
            concrete = _concrete_path(path)
            if "run-proxy" in path:
                missing = await client.request(method, concrete, json={})
                invalid = await client.request(
                    method, concrete, params={"asl_proxy_token": "wrong"}, json={}
                )
            else:
                payload = {"event_type": "server.downstream.accepted", "attributes": {}}
                missing = await client.request(method, concrete, json=payload)
                invalid = await client.request(
                    method,
                    concrete,
                    headers={"x-asl-component-token": "wrong"},
                    json=payload,
                )
            assert missing.status_code == 401, (method, path, missing.status_code)
            assert invalid.status_code == 401, (method, path, invalid.status_code)
        health = await client.get("/health")
        assert health.status_code == 200
        text = health.text.lower()
        assert "token" not in text and "password" not in text and "secret" not in text
        assert (await client.get("/docs")).status_code == 404
        assert (await client.get("/redoc")).status_code == 404
        assert (await client.get("/openapi.json")).status_code == 404


async def test_api_rejects_metadata_and_public_targets(
    api_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    api_url = api_factory()
    monkeypatch.setenv("ASL_ALLOWED_TARGET_HOSTS", "127.0.0.1,localhost,169.254.169.254,8.8.8.8")
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        project = await client.post("/api/v1/projects", headers=_headers(), json={"name": "gate6"})
        project_id = project.json()["id"]
        for endpoint in ["http://169.254.169.254/mcp", "http://8.8.8.8/mcp"]:
            response = await client.post(
                "/api/v1/targets",
                headers=_headers(),
                json={
                    "project_id": project_id,
                    "name": "blocked",
                    "endpoint": endpoint,
                    "protocol_profile": "mcp-http-2026-07-28",
                },
            )
            assert response.status_code == 400, response.text
            assert "token" not in json.dumps(response.json()).lower()


async def test_api_rejects_the_payment_simulator_as_a_target(
    api_factory: Any,
    gate1_services: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PAYMENT_SIM_BASE_URL", gate1_services["payment_url"])
    monkeypatch.setenv("ASL_ALLOWED_TARGET_HOSTS", "127.0.0.1,localhost")
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        project_id = (
            await client.post("/api/v1/projects", headers=_headers(), json={"name": "gate6-sim"})
        ).json()["id"]
        rejected = await client.post(
            "/api/v1/targets",
            headers=_headers(),
            json={
                "project_id": project_id,
                "name": "payment-simulator",
                "endpoint": f"{gate1_services['payment_url']}/mcp",
                "protocol_profile": "mcp-http-2026-07-28",
            },
        )
        assert rejected.status_code == 400, rejected.text
        assert "payment simulator" in rejected.json()["message"]
        accepted = await client.post(
            "/api/v1/targets",
            headers=_headers(),
            json={
                "project_id": project_id,
                "name": "reference-mcp",
                "endpoint": gate1_services["mcp_url"],
                "protocol_profile": "mcp-http-2026-07-28",
            },
        )
        assert accepted.status_code == 201, accepted.text


async def test_public_demo_is_read_only(api_factory: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_PUBLIC_DEMO", "true")
    api_url = api_factory()
    scenario_body = {
        "project_id": DUMMY_ID,
        "name": "demo-blocked",
        "target_id": DUMMY_ID,
        "contract_id": DUMMY_ID,
        "protocol_profile": "mcp-http-2026-07-28",
        "seed": 0,
        "initial_state": {
            "refund_case_id": "CASE-1",
            "order_id": "ORDER-1",
            "provider_payment_id": "PAY-1",
            "amount_minor": 100,
            "currency": "USD",
            "order_total_minor": 100,
            "captured_amount_minor": 100,
        },
        "fault_plan": [],
        "observation": {},
        "agent_profile": {"adapter": "scripted"},
    }
    mutations = [
        ("POST", "/api/v1/projects", {"name": "demo-blocked"}),
        (
            "POST",
            "/api/v1/targets",
            {
                "project_id": DUMMY_ID,
                "name": "demo-blocked",
                "endpoint": "http://127.0.0.1:1/mcp",
                "protocol_profile": "mcp-http-2026-07-28",
            },
        ),
        ("POST", "/api/v1/contracts", {"project_id": DUMMY_ID, "contract": {}}),
        ("POST", "/api/v1/scenarios", scenario_body),
        ("POST", "/api/v1/runs", {"scenario_id": DUMMY_ID}),
        ("POST", f"/api/v1/runs/{DUMMY_ID}/cancel", {}),
        ("POST", f"/api/v1/runs/{DUMMY_ID}/replay", {}),
    ]
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        for method, path, payload in mutations:
            response = await client.request(method, path, headers=_headers(), json=payload)
            assert response.status_code == 403, (path, response.status_code, response.text)


async def test_run_proxy_capability_is_redacted_from_access_logs(
    gate1_services: dict[str, Any],
) -> None:
    """The run proxy capability travels in a URL; uvicorn's access log must redact it."""
    records: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record.getMessage())

    api = start_asgi_app(build_app(token=TOKEN), access_log=True)
    access_logger = logging.getLogger("uvicorn.access")
    handler = _Capture()
    access_logger.addHandler(handler)
    secret = "gate6-capability-secret-value-0123456789"
    try:
        async with httpx2.AsyncClient(base_url=api.base_url, timeout=10.0) as client:
            response = await client.post(
                f"/internal/run-proxy/{DUMMY_ID}/mcp",
                params={"asl_proxy_token": secret},
                json={},
            )
            assert response.status_code == 401
        deadline = asyncio.get_running_loop().time() + 2.0
        while not records and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.02)
    finally:
        access_logger.removeHandler(handler)
        stop_asgi_app(api)
    text = "\n".join(records)
    assert text, "uvicorn access log produced no record"
    assert secret not in text
    assert "asl_proxy_token=[redacted]" in text
