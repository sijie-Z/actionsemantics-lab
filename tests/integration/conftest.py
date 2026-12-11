"""Gate 1 integration fixtures: real PostgreSQL, Alembic, roles, seed, services."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from alembic import command
from alembic.config import Config

from services.api.app import build_app
from services.mcp_refund_server.app import app as mcp_app
from services.payment_simulator.app import app as payment_app
from services.proxy.app import build_proxy_app
from services.runtime.run_db import ensure_run_template, profile_enabled
from tests.protocol.uvicorn_runner import RunningAsgiApp, start_asgi_app, stop_asgi_app

ROOT = Path(__file__).resolve().parents[2]

PG_HOST = os.environ.get("ASL_PG_HOST", "127.0.0.1")
PG_PORT = os.environ.get("ASL_PG_PORT", "55432")
PG_DB = os.environ.get("ASL_PG_DB", "actionsemantics")
PG_BOOTSTRAP_PASSWORD = os.environ.get("POSTGRES_PASSWORD", "local-only-change-me")

MIGRATION_URL = os.environ.get(
    "MIGRATION_DATABASE_URL",
    f"postgresql+psycopg://asl_bootstrap:{PG_BOOTSTRAP_PASSWORD}@{PG_HOST}:{PG_PORT}/{PG_DB}",
)
BOOTSTRAP_URL = MIGRATION_URL.replace("postgresql+psycopg://", "postgresql://")
BUSINESS_URL = os.environ.get(
    "BUSINESS_DATABASE_URL",
    f"postgresql+psycopg://asl_business_login:local-business-only-change-me@{PG_HOST}:{PG_PORT}/{PG_DB}",
)
CONTROL_URL = os.environ.get(
    "DATABASE_URL",
    f"postgresql+psycopg://asl_control_login:local-control-only-change-me@{PG_HOST}:{PG_PORT}/{PG_DB}",
)
PAYMENT_URL = os.environ.get(
    "PAYMENT_DATABASE_URL",
    f"postgresql+psycopg://asl_payment_login:local-payment-only-change-me@{PG_HOST}:{PG_PORT}/{PG_DB}",
)
ORACLE_URL = os.environ.get(
    "ORACLE_DATABASE_URL",
    f"postgresql+psycopg://asl_oracle_login:local-oracle-only-change-me@{PG_HOST}:{PG_PORT}/{PG_DB}",
)
SANDBOX_URL = os.environ.get(
    "SANDBOX_DATABASE_URL",
    f"postgresql+psycopg://asl_sandbox_login:local-sandbox-only-change-me@{PG_HOST}:{PG_PORT}/{PG_DB}",
)

PAYMENT_INTERNAL_TOKEN = "test-payment-internal-token"
PAYMENT_API_TOKEN = "test-payment-api-token"
PAYMENT_MCP_TOKEN = "test-payment-mcp-token"
PAYMENT_EVIDENCE_TOKEN = "test-payment-evidence-token"


def _run_sql(sql: str) -> None:
    with psycopg.connect(BOOTSTRAP_URL, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(sql)


def _reset_database() -> None:
    _run_sql(
        "DROP SCHEMA IF EXISTS control CASCADE; "
        "DROP SCHEMA IF EXISTS business CASCADE; "
        "DROP SCHEMA IF EXISTS provider CASCADE; "
        "DROP TABLE IF EXISTS alembic_version;"
    )
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "database/migrations"))
    config.set_main_option("sqlalchemy.url", MIGRATION_URL)
    os.environ["MIGRATION_DATABASE_URL"] = MIGRATION_URL
    command.upgrade(config, "head")
    _run_sql((ROOT / "database/roles.sql").read_text(encoding="utf-8"))
    _run_sql((ROOT / "database/seed/seed_gate1.sql").read_text(encoding="utf-8"))
    if profile_enabled():
        with (
            psycopg.connect(
                BOOTSTRAP_URL.replace("/actionsemantics", "/postgres"), autocommit=True
            ) as conn,
            conn.cursor() as cur,
        ):
            cur.execute("DROP DATABASE IF EXISTS asl_run_template WITH (FORCE)")
        os.environ["RUN_DATABASE_ADMIN_URL"] = BOOTSTRAP_URL
        ensure_run_template(PG_DB)


def _truncate_and_seed() -> None:
    truncate = (
        "TRUNCATE business.refund_read_model, business.refund_cases, business.orders, "
        "provider.evidence_outbox, provider.evidence_channels, "
        "provider.refund_effects, provider.refund_jobs, provider.idempotency_records, "
        "provider.payment_authorizations RESTART IDENTITY CASCADE;"
    )
    # A background timer thread from a previous test can still hold a lock on a
    # related table; retry the truncate a bounded number of times instead of
    # failing the next test's setup with a deadlock.
    for attempt in range(3):
        try:
            _run_sql(truncate)
            break
        except psycopg.errors.DeadlockDetected:
            if attempt == 2:
                raise
            time.sleep(0.5)
    _run_sql((ROOT / "database/seed/seed_gate1.sql").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def gate1_database() -> Iterator[None]:
    _reset_database()
    yield


@pytest.fixture(autouse=True)
def reset_gate1_data(gate1_database: None) -> Iterator[None]:
    _truncate_and_seed()
    yield


@pytest.fixture(scope="session")
def gate1_services(gate1_database: None) -> Iterator[dict[str, Any]]:
    os.environ["BUSINESS_DATABASE_URL"] = BUSINESS_URL
    os.environ["DATABASE_URL"] = CONTROL_URL
    os.environ["PAYMENT_DATABASE_URL"] = PAYMENT_URL
    os.environ["ORACLE_DATABASE_URL"] = ORACLE_URL
    os.environ["SANDBOX_DATABASE_URL"] = SANDBOX_URL
    os.environ.setdefault(
        "PAYMENT_IDEMPOTENCY_HMAC_SECRET",
        "local-only-replace-with-32-random-bytes",
    )
    os.environ["ASL_PAYMENT_EVIDENCE_TOKEN"] = PAYMENT_EVIDENCE_TOKEN
    os.environ["ASL_PAYMENT_INTERNAL_TOKEN"] = PAYMENT_INTERNAL_TOKEN
    os.environ["ASL_PAYMENT_API_TOKEN"] = PAYMENT_API_TOKEN
    os.environ["ASL_PAYMENT_MCP_TOKEN"] = PAYMENT_MCP_TOKEN
    os.environ.pop("ASL_ALLOW_LEGACY_PAYMENT_BEARER", None)
    os.environ["ASL_MCP_CONTROL_TOKEN"] = "test-mcp-control-token"

    payment: RunningAsgiApp = start_asgi_app(payment_app)
    os.environ["PAYMENT_SIM_BASE_URL"] = payment.base_url
    mcp: RunningAsgiApp = start_asgi_app(mcp_app)
    try:
        yield {
            "payment_url": payment.base_url,
            "mcp_url": f"{mcp.base_url}/mcp",
            "oracle_url": ORACLE_URL,
        }
    finally:
        stop_asgi_app(mcp)
        stop_asgi_app(payment)


@pytest.fixture
def proxy_factory(gate1_services: dict[str, Any]):
    started: list[RunningAsgiApp] = []

    def start(
        fault: dict[str, Any] | None = None,
        mode: str = "strict",
        protocol_profile: str | None = None,
    ) -> str:
        proxy = start_asgi_app(
            build_proxy_app(
                gate1_services["mcp_url"],
                fault=fault,
                mode=mode,
                protocol_profile=protocol_profile,
            )
        )
        started.append(proxy)
        return f"{proxy.base_url}/mcp"

    yield start
    for proxy in started:
        stop_asgi_app(proxy)


@pytest.fixture
def api_factory(gate1_services: dict[str, Any]):
    started: list[RunningAsgiApp] = []

    def start(
        token: str = "test-control-token",
        runner: Callable[..., Any] | None = None,
    ) -> str:
        api = start_asgi_app(build_app(token=token, runner=runner))
        started.append(api)
        return api.base_url

    yield start
    for api in started:
        stop_asgi_app(api)
