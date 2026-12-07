"""Gate 6 target allowlist / SSRF unit tests."""

from __future__ import annotations

import socket

import pytest

from services.security.target_policy import validate_target_endpoint

pytestmark = [pytest.mark.unit, pytest.mark.security]

HOSTS = "localhost,127.0.0.1,::1,mcp,private.test,metadata.test,public.test,mixed.test"


@pytest.fixture(autouse=True)
def _hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_ALLOWED_TARGET_HOSTS", HOSTS)
    monkeypatch.delenv("PAYMENT_SIM_BASE_URL", raising=False)


def resolver_for(*addresses: str):
    def resolve(host: str, port: int, **_: object):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr, port)) for addr in addresses]

    return resolve


def test_local_loopback_allowed() -> None:
    addresses = validate_target_endpoint(
        "http://localhost:8090/mcp", "local", resolver=resolver_for("127.0.0.1")
    )
    assert addresses == ["127.0.0.1"]
    assert validate_target_endpoint(
        "http://127.0.0.1:8090/mcp", "local", resolver=resolver_for("127.0.0.1")
    ) == ["127.0.0.1"]


def test_local_rejects_private_public_link_local_and_metadata() -> None:
    for address in [
        "10.0.0.5",
        "172.18.0.5",
        "192.168.1.5",
        "8.8.8.8",
        "169.254.169.254",
        "fe80::1",
        "fd00:ec2::254",
    ]:
        with pytest.raises(ValueError):
            validate_target_endpoint(
                "http://localhost:8090/mcp", "local", resolver=resolver_for(address)
            )


def test_docker_compose_allows_private_but_not_public_metadata_or_loopback() -> None:
    assert validate_target_endpoint(
        "http://mcp:58001/mcp", "docker_compose", resolver=resolver_for("172.18.0.5")
    ) == ["172.18.0.5"]
    for address in ["8.8.8.8", "169.254.169.254", "127.0.0.1", "::1"]:
        with pytest.raises(ValueError):
            validate_target_endpoint(
                "http://mcp:58001/mcp", "docker_compose", resolver=resolver_for(address)
            )


def test_scheme_and_special_addresses_are_rejected() -> None:
    with pytest.raises(ValueError, match="http"):
        validate_target_endpoint("ftp://localhost/mcp", "local", resolver=resolver_for("127.0.0.1"))
    for address in [
        "0.0.0.0",
        "::",
        "224.0.0.1",
        "240.0.0.1",
        "::ffff:169.254.169.254",
        "::ffff:8.8.8.8",
    ]:
        with pytest.raises(ValueError, match="address"):
            validate_target_endpoint(
                "http://localhost/mcp", "local", resolver=resolver_for(address)
            )


def test_payment_simulator_is_never_a_target(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAYMENT_SIM_BASE_URL", "http://127.0.0.1:58002")
    monkeypatch.setenv("ASL_ALLOWED_TARGET_HOSTS", "127.0.0.1,payment_simulator")
    for endpoint in [
        "http://127.0.0.1:58002/mcp",
        "http://payment_simulator:58002/mcp",
        "http://payment_simulator:1234/mcp",
    ]:
        with pytest.raises(ValueError, match="payment simulator"):
            validate_target_endpoint(endpoint, "local", resolver=resolver_for("127.0.0.1"))
    # The reference MCP server on another port remains a valid fixture target.
    assert validate_target_endpoint(
        "http://127.0.0.1:58001/mcp", "local", resolver=resolver_for("127.0.0.1")
    ) == ["127.0.0.1"]


def test_host_allowlist_credentials_and_mixed_dns() -> None:
    with pytest.raises(ValueError, match="allowlist"):
        validate_target_endpoint(
            "http://evil.test/mcp", "local", resolver=resolver_for("127.0.0.1")
        )
    with pytest.raises(ValueError, match="credentials"):
        validate_target_endpoint(
            "http://user:pass@localhost/mcp", "local", resolver=resolver_for("127.0.0.1")
        )
    with pytest.raises(ValueError, match="address"):
        validate_target_endpoint(
            "http://mixed.test/mcp",
            "local",
            resolver=resolver_for("127.0.0.1", "8.8.8.8"),
        )


def test_approved_staging_is_denied_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ASL_ALLOW_APPROVED_STAGING", raising=False)
    monkeypatch.delenv("ASL_APPROVED_STAGING_CIDRS", raising=False)
    with pytest.raises(ValueError, match="disabled"):
        validate_target_endpoint(
            "http://private.test/mcp",
            "approved_staging",
            resolver=resolver_for("10.20.0.5"),
        )
