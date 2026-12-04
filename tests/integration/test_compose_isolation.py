"""Compose topology guard: the Oracle service is not on the target network."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]


def test_oracle_network_is_separate_from_target_services() -> None:
    compose = yaml.safe_load((ROOT / "infra/compose.dev.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    oracle_networks = set(services["oracle_service"]["networks"])
    assert oracle_networks == {"asl-oracle"}
    for target in ("mcp", "payment_simulator", "proxy"):
        assert "asl-oracle" not in set(services[target]["networks"])
    assert "asl-oracle" in set(services["api"]["networks"])
    assert "asl-oracle" in set(services["postgres"]["networks"])
