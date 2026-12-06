"""Compose topology guard: the Oracle service is not on the target network."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]


def test_provider_instance_overlay_points_provider_consumers_to_separate_db() -> None:
    overlay = yaml.safe_load(
        (ROOT / "infra/compose.provider-isolated.yml").read_text(encoding="utf-8")
    )
    services = overlay["services"]
    assert set(services["postgres_provider"]["networks"]) == {
        "asl-local",
        "asl-oracle",
        "asl-payment",
    }
    payment_db = services["payment_simulator"]["environment"]["PAYMENT_DATABASE_URL"]
    assert "postgres_provider" in payment_db
    assert (
        "postgres_provider"
        in services["oracle_service"]["environment"]["ORACLE_PROVIDER_DATABASE_URL"]
    )
    assert "postgres_provider" in services["api"]["environment"]["PROVIDER_RUN_DATABASE_ADMIN_URL"]
    assert "postgres_provider" in services["mcp"]["environment"]["BUSINESS_READ_MODEL_DATABASE_URL"]


def test_oracle_network_is_separate_from_target_services() -> None:
    compose = yaml.safe_load((ROOT / "infra/compose.dev.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    oracle_networks = set(services["oracle_service"]["networks"])
    assert oracle_networks == {"asl-oracle"}
    for target in ("mcp", "payment_simulator", "proxy"):
        assert "asl-oracle" not in set(services[target]["networks"])
    assert "asl-oracle" in set(services["api"]["networks"])
    assert "asl-oracle" in set(services["postgres"]["networks"])
