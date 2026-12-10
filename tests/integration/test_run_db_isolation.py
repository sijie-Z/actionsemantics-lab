"""Physical per-run database profile (cloned template, isolated data)."""

from __future__ import annotations

import asyncio
import os
import uuid
from typing import Any, cast

import psycopg
import pytest
from mcp.client import Client
from mcp_types import RequestParamsMeta

from services.oracle.reader import OracleReader
from services.runtime.mcp_identity import identity_meta
from services.runtime.run_db import (
    create_run_database,
    database_url_for_run,
    ensure_run_template,
    run_database_name,
)
from services.sandbox.reset import provision_sandbox

pytestmark = pytest.mark.integration

BOOTSTRAP_URL = os.environ.get(
    "MIGRATION_DATABASE_URL",
    "postgresql+psycopg://asl_bootstrap:local-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:"
    f"{os.environ.get('ASL_PG_PORT', '55432')}/actionsemantics",
)
RUN_ADMIN_URL = (
    "postgresql+psycopg://asl_run_admin_login:local-run-admin-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:"
    f"{os.environ.get('ASL_PG_PORT', '55432')}/actionsemantics"
)
PAYMENT_URL = os.environ.get(
    "PAYMENT_DATABASE_URL",
    "postgresql+psycopg://asl_payment_login:local-payment-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:"
    f"{os.environ.get('ASL_PG_PORT', '55432')}/actionsemantics",
)


def test_per_run_database_clone_is_isolated(
    gate1_services: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", "database")
    with (
        psycopg.connect(
            BOOTSTRAP_URL.replace("postgresql+psycopg://", "postgresql://").replace(
                "/actionsemantics", "/postgres"
            ),
            autocommit=True,
        ) as conn,
        conn.cursor() as cur,
    ):
        cur.execute("DROP DATABASE IF EXISTS asl_run_template WITH (FORCE)")
    monkeypatch.setenv("RUN_DATABASE_ADMIN_URL", BOOTSTRAP_URL)
    ensure_run_template("actionsemantics")
    monkeypatch.setenv("RUN_DATABASE_ADMIN_URL", RUN_ADMIN_URL)
    run_id = str(uuid.uuid4())
    database = run_database_name(run_id)
    assert database is not None
    create_run_database(run_id)
    business_base = os.environ["BUSINESS_DATABASE_URL"]
    run_business_url = database_url_for_run(business_base, run_id)
    run_payment_url = database_url_for_run(PAYMENT_URL, run_id)
    with psycopg.connect(run_business_url) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM business.refund_cases WHERE refund_case_id = 'CASE-G1-001'"
        )
        assert cur.fetchone() == (1,)
    with psycopg.connect(run_payment_url) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM provider.refund_effects WHERE refund_case_id = 'CASE-G1-001'"
        )
        assert cur.fetchone() == (0,)

    sandbox_base = os.environ["SANDBOX_DATABASE_URL"]
    run_sandbox_url = database_url_for_run(sandbox_base, run_id)
    fresh = provision_sandbox(
        {
            "currency": "USD",
            "amount_minor": 5000,
            "order_total_minor": 10000,
            "captured_amount_minor": 10000,
        },
        uuid.uuid4().hex[:12],
        url=run_sandbox_url,
    )
    with psycopg.connect(run_business_url) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM business.refund_cases WHERE refund_case_id = %s",
            (fresh["refund_case_id"],),
        )
        assert cur.fetchone() == (1,)
    # The primary database must not see the isolated run's fresh case.
    with (
        psycopg.connect(business_base.replace("postgresql+psycopg://", "postgresql://")) as conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            "SELECT count(*) FROM business.refund_cases WHERE refund_case_id = %s",
            (fresh["refund_case_id"],),
        )
        assert cur.fetchone() == (0,)

    async def call_isolated_refund() -> None:
        async with Client(gate1_services["mcp_url"], mode="auto") as client:
            await client.call_tool(
                "issue_refund",
                {
                    "refund_case_id": "CASE-G1-001",
                    "order_id": "ORDER-G1-001",
                    "provider_payment_id": "PAY-G1-001",
                    "amount_minor": 5000,
                    "currency": "USD",
                    "idempotency_key": "run-db-isolation",
                },
                meta=cast(RequestParamsMeta, identity_meta(run_id=run_id)),
            )

    asyncio.run(call_isolated_refund())
    isolated = OracleReader().snapshot("CASE-G1-001", run_id=run_id, order_id="ORDER-G1-001")
    assert isolated["effect_count"] == 1
    with (
        psycopg.connect(business_base.replace("postgresql+psycopg://", "postgresql://")) as conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            "SELECT count(*) FROM business.refund_cases WHERE refund_case_id = 'CASE-G1-001'"
        )
        assert cur.fetchone() == (1,)
    primary_oracle = OracleReader().snapshot("CASE-G1-001", order_id="ORDER-G1-001")
    assert primary_oracle["effect_count"] == 0

    # Regression: the payment sweeper must find isolated run databases even
    # though the query is parameterized. psycopg treats a bare "%" as a
    # placeholder marker, so the LIKE pattern must escape it as "%%".
    from services.payment_simulator.app import _candidate_database_urls

    assert run_payment_url in _candidate_database_urls()
