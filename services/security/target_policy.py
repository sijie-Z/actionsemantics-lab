"""Target endpoint allowlist and SSRF policy (Gate 6)."""

from __future__ import annotations

import ipaddress
import os
import socket
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

Resolver = Callable[..., list[tuple[Any, ...]]]

METADATA_IPS = {
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("fd00:ec2::254"),
}


def _allowed_hosts() -> set[str]:
    raw = os.environ.get("ASL_ALLOWED_TARGET_HOSTS", "127.0.0.1,localhost,::1")
    return {item.strip().lower().rstrip(".") for item in raw.split(",") if item.strip()}


def _staging_networks() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    raw = os.environ.get("ASL_APPROVED_STAGING_CIDRS", "")
    networks = []
    for item in raw.split(","):
        item = item.strip()
        if item:
            networks.append(ipaddress.ip_network(item, strict=False))
    return networks


def _address_allowed(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address, environment_profile: str
) -> bool:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    if address in METADATA_IPS:
        return False
    if address.is_unspecified or address.is_multicast or address.is_reserved:
        return False
    if address.is_link_local:
        return False
    if environment_profile == "local":
        return address.is_loopback
    if environment_profile == "docker_compose":
        return address.is_loopback or address.is_private
    if environment_profile == "approved_staging":
        return any(address in network for network in _staging_networks())
    return False


def validate_target_endpoint(
    endpoint: str,
    environment_profile: str,
    *,
    resolver: Resolver = socket.getaddrinfo,
) -> list[str]:
    """Validate scheme, host allowlist and every DNS-resolved address."""
    parsed = urlsplit(endpoint)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("target endpoint must be http(s)")
    if parsed.username or parsed.password:
        raise ValueError("target endpoint must not contain credentials")
    if parsed.hostname is None:
        raise ValueError("target endpoint must include a host")
    if environment_profile not in {"local", "docker_compose", "approved_staging"}:
        raise ValueError("unsupported environment profile")
    if environment_profile == "approved_staging" and (
        os.environ.get("ASL_ALLOW_APPROVED_STAGING") != "1" or not _staging_networks()
    ):
        raise ValueError("approved_staging targets are disabled by default")
    hostname = parsed.hostname.lower().rstrip(".")
    if hostname not in _allowed_hosts():
        raise ValueError("target host is not in the local allowlist")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        records = resolver(hostname, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError("target hostname could not be resolved") from exc
    addresses: list[str] = []
    for record in records:
        sockaddr = record[4]
        if not sockaddr:
            continue
        address = ipaddress.ip_address(str(sockaddr[0]))
        if not _address_allowed(address, environment_profile):
            raise ValueError("resolved target address is not allowed")
        addresses.append(str(address))
    if not addresses:
        raise ValueError("target hostname resolved to no addresses")
    return sorted(set(addresses))
