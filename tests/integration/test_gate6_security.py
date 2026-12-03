"""Gate 6 security matrix: API auth, SSRF, DB roles, Oracle isolation."""

from __future__ import annotations

import json
import os
import uuid
from typing import Any

import httpx2
import psycopg
import pytest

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
        "UPDATE control.oracle_snapshots SET outcome='UNKNOWN'",
        "DELETE FROM control.oracle_snapshots",
        "UPDATE control.effect_contracts SET version=2",
        "DELETE FROM control.effect_contracts",
        "UPDATE control.scenarios SET name='x'",
        "DELETE FROM control.artifacts",
    ]:
        _denied("control", sql)


def test_payment_login_cannot_mutate_effect_ledger() -> None:
    for sql in [
        "UPDATE provider.refund_effects SET amount_minor=1",
        "DELETE FROM provider.refund_effects",
    ]:
        _denied("payment", sql)


def test_business_login_cannot_delete_orders_or_cases() -> None:
    for sql in [
        "DELETE FROM business.orders",
        "DELETE FROM business.refund_cases",
    ]:
        _denied("business", sql)


def test_oracle_cannot_read_digests_or_whole_rows() -> None:
    for sql in [
        "SELECT payload_hash FROM provider.idempotency_records LIMIT 1",
        "SELECT * FROM provider.idempotency_records LIMIT 1",
        "SELECT provider_payload_hash FROM provider.refund_effects LIMIT 1",
        "SELECT * FROM provider.refund_effects LIMIT 1",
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
            "SELECT refund_case_id, visible_effect_count FROM business.refund_read_model LIMIT 1"
        )
        cur.fetchall()


def test_login_roles_have_no_escalation_attributes() -> None:
    with psycopg.connect(ROLE_URLS["control"], autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
            "FROM pg_roles WHERE rolname IN "
            "('asl_control_login','asl_business_login','asl_payment_login','asl_oracle_login')"
        )
        rows = cur.fetchall()
    assert len(rows) == 4
    for row in rows:
        assert not any(row[1:]), row


async def test_every_non_health_api_endpoint_requires_401(api_factory: Any) -> None:
    api_url = api_factory()
    endpoints = [
        ("GET", "/api/v1/projects"),
        ("POST", "/api/v1/projects"),
        ("GET", "/api/v1/targets"),
        ("POST", "/api/v1/targets"),
        ("POST", f"/api/v1/targets/{DUMMY_ID}/probe"),
        ("POST", "/api/v1/contracts"),
        ("GET", f"/api/v1/contracts/{DUMMY_ID}"),
        ("POST", "/api/v1/scenarios"),
        ("GET", f"/api/v1/scenarios/{DUMMY_ID}"),
        ("POST", "/api/v1/fault-plans/dry-run"),
        ("GET", "/api/v1/runs"),
        ("GET", "/api/v1/matrix"),
        ("POST", "/api/v1/runs"),
        ("GET", f"/api/v1/runs/{DUMMY_ID}"),
        ("POST", f"/api/v1/runs/{DUMMY_ID}/cancel"),
        ("GET", f"/api/v1/runs/{DUMMY_ID}/events"),
        ("GET", f"/api/v1/runs/{DUMMY_ID}/timeline"),
        ("GET", f"/api/v1/runs/{DUMMY_ID}/report"),
        ("POST", f"/api/v1/runs/{DUMMY_ID}/replay"),
    ]
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        for method, path in endpoints:
            without = await client.request(method, path, json={})
            assert without.status_code == 401, (method, path, without.status_code)
            wrong = await client.request(
                method,
                path,
                headers={"Authorization": "Bearer wrong"},
                json={},
            )
            assert wrong.status_code == 401, (method, path, wrong.status_code)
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


async def test_public_demo_is_read_only(api_factory: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_PUBLIC_DEMO", "true")
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        run = await client.post(
            "/api/v1/runs",
            headers=_headers(),
            json={"scenario_id": DUMMY_ID},
        )
        assert run.status_code == 403
        replay = await client.post(
            f"/api/v1/runs/{DUMMY_ID}/replay",
            headers=_headers(),
            json={},
        )
        assert replay.status_code == 403
