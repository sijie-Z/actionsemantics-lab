"""Compose topology guard: the Oracle service is not on the target network."""

from __future__ import annotations

import json
import shutil
import subprocess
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


def _environment_keys(service: dict[str, object]) -> set[str]:
    environment = service.get("environment") or {}
    if isinstance(environment, dict):
        return set(environment)
    if isinstance(environment, list):
        return {str(item).split("=", 1)[0] for item in environment}
    return set()


def test_compose_only_gives_oracle_credentials_to_the_oracle_service() -> None:
    compose = yaml.safe_load((ROOT / "infra/compose.dev.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    holders = sorted(
        name
        for name, service in services.items()
        if "ORACLE_DATABASE_URL" in _environment_keys(service)
    )
    assert holders == ["oracle_service"]
    for target in ("api", "mcp", "payment_simulator", "proxy", "web"):
        if target in services:
            assert "ORACLE_PROVIDER_DATABASE_URL" not in _environment_keys(services[target])


def test_compose_api_uses_the_http_oracle_adapter() -> None:
    compose = yaml.safe_load((ROOT / "infra/compose.dev.yml").read_text(encoding="utf-8"))
    api = compose["services"]["api"]
    environment = api["environment"]
    assert environment["ASL_ORACLE_ADAPTER"] == "http"
    assert environment["ASL_ORACLE_HTTP_URL"].startswith("http://oracle_service:58004")
    assert "ORACLE_DATABASE_URL" not in _environment_keys(api)


def test_compose_has_no_docker_socket_escalation_or_public_ports() -> None:
    compose = yaml.safe_load((ROOT / "infra/compose.dev.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    app_services = ["api", "web", "mcp", "payment_simulator", "proxy", "oracle_service"]
    for name in app_services:
        service = services[name]
        joined = "\n".join(str(volume) for volume in service.get("volumes") or [])
        assert "docker.sock" not in joined, name
        assert not service.get("privileged"), name
        security_opt = " ".join(service.get("security_opt") or [])
        assert "no-new-privileges:true" in security_opt, name
        assert "ALL" in (service.get("cap_drop") or []), name
        for port in service.get("ports") or []:
            if isinstance(port, dict):
                assert port.get("host_ip") in {"127.0.0.1", "::1"}, (name, port)
            else:
                assert str(port).startswith(("127.0.0.1:", "::1:")), (name, port)
    for dockerfile in ("infra/Dockerfile.python", "infra/Dockerfile.web"):
        text = (ROOT / dockerfile).read_text(encoding="utf-8")
        assert "\nUSER " in f"\n{text}", dockerfile


def _merged_compose() -> dict:
    if shutil.which("docker") is None:
        pytest.skip("docker compose CLI is not available")
    command = [
        "docker",
        "compose",
        "--env-file",
        ".env.example",
        "-f",
        "infra/compose.dev.yml",
        "-f",
        "infra/compose.provider-isolated.yml",
        "config",
        "--format",
        "json",
    ]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        pytest.skip(f"docker compose config failed: {result.stderr.strip()[:200]}")
    return json.loads(result.stdout)


def test_merged_compose_wires_per_service_tokens_and_proxy_evidence() -> None:
    merged = _merged_compose()
    services = merged["services"]
    api = services["api"]["environment"]
    mcp = services["mcp"]["environment"]
    payment = services["payment_simulator"]["environment"]
    proxy = services["proxy"]["environment"]

    assert api["ASL_RUN_DB_PROFILE"] == "database"
    assert api["RUN_DATABASE_ADMIN_URL"]
    assert payment["ASL_PAYMENT_API_TOKEN"] == api["ASL_PAYMENT_API_TOKEN"]
    assert payment["ASL_PAYMENT_MCP_TOKEN"] == mcp["ASL_PAYMENT_MCP_TOKEN"]
    assert "ASL_PAYMENT_INTERNAL_TOKEN" not in payment
    assert "ASL_ALLOW_LEGACY_PAYMENT_BEARER" not in payment
    assert "ASL_PAYMENT_API_TOKEN" not in mcp
    assert "ASL_PAYMENT_MCP_TOKEN" not in api
    assert proxy["ASL_PROXY_EVIDENCE_URL"] == "http://api:8080"
    assert proxy["ASL_PROXY_EVIDENCE_TOKEN"] == api["ASL_PROXY_EVIDENCE_TOKEN"]


def test_merged_provider_isolation_routes_consumers_to_the_provider_db() -> None:
    merged = _merged_compose()
    services = merged["services"]
    payment = services["payment_simulator"]["environment"]
    mcp = services["mcp"]["environment"]
    api = services["api"]["environment"]
    assert "postgres_provider" in payment["PAYMENT_DATABASE_URL"]
    assert "postgres_provider" in mcp["BUSINESS_READ_MODEL_DATABASE_URL"]
    assert "postgres_provider" in api["PROVIDER_RUN_DATABASE_ADMIN_URL"]
    assert "asl-payment" in services["postgres_provider"]["networks"]
