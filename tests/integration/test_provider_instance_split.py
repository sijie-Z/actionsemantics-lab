"""Oracle reads business identity from main DB and provider data from a split DB."""

from __future__ import annotations

import os
import uuid
from typing import Any

import psycopg
import pytest

from services.oracle.reader import OracleReader
from services.runtime.run_db import create_run_database, database_url_for_run

pytestmark = pytest.mark.integration

BOOTSTRAP_URL = os.environ.get(
    "MIGRATION_DATABASE_URL",
    "postgresql+psycopg://asl_bootstrap:local-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:"
    f"{os.environ.get('ASL_PG_PORT', '55432')}/actionsemantics",
)
PAYMENT_URL = os.environ.get(
    "PAYMENT_DATABASE_URL",
    "postgresql+psycopg://asl_payment_login:local-payment-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:"
    f"{os.environ.get('ASL_PG_PORT', '55432')}/actionsemantics",
)


def test_oracle_splits_business_and_provider_connections(
    gate1_services: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = str(uuid.uuid4())
    monkeypatch.setenv("RUN_DATABASE_ADMIN_URL", BOOTSTRAP_URL)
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
    from services.runtime.run_db import ensure_run_template

    ensure_run_template("actionsemantics")
    create_run_database(run_id)
    provider_url = database_url_for_run(PAYMENT_URL, run_id)
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", "shared")
    monkeypatch.setenv("ORACLE_DATABASE_URL", os.environ["ORACLE_DATABASE_URL"])
    monkeypatch.setenv("ORACLE_PROVIDER_DATABASE_URL", provider_url)

    bootstrap_provider = (
        BOOTSTRAP_URL.replace("postgresql+psycopg://", "postgresql://")
        .replace("/actionsemantics", "/postgres")
        .replace("/postgres", "/asl_run_" + run_id.replace("-", "").lower())
    )
    # The clone has the seed business/provider rows; insert one committed job/effect.
    with psycopg.connect(bootstrap_provider) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO provider.refund_jobs "
            "(provider_operation_id, refund_case_id, order_id, provider_payment_id, "
            " amount_minor, currency, payload_hash, state, run_id) "
            "VALUES ('op-split-1', 'CASE-G1-001', 'ORDER-G1-001', 'PAY-G1-001', "
            " 5000, 'USD', 'hash', 'COMMITTED', %s)",
            (run_id,),
        )
        cur.execute(
            "INSERT INTO provider.refund_effects "
            "(refund_case_id, order_id, provider_payment_id, amount_minor, currency, "
            " provider_scope, provider_payload_hash, provider_operation_id, run_id) "
            "VALUES ('CASE-G1-001', 'ORDER-G1-001', 'PAY-G1-001', 5000, 'USD', "
            " 'refund', 'hash', 'op-split-1', %s)",
            (run_id,),
        )

    split = OracleReader().snapshot("CASE-G1-001", run_id=run_id, order_id="ORDER-G1-001")
    assert split["effect_count"] == 1
    assert split["outcome"] == "COMMITTED"
    monkeypatch.delenv("ORACLE_PROVIDER_DATABASE_URL")
    unsplit = OracleReader().snapshot("CASE-G1-001", run_id=run_id, order_id="ORDER-G1-001")
    assert unsplit["effect_count"] == 0
