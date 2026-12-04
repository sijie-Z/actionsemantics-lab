"""Connection-time DNS pinning for worker target connections.

The allowlist validator resolves a target hostname once; this context manager
keeps ``socket.getaddrinfo`` returning those validated addresses for the
duration of a worker call, so a second DNS answer cannot redirect the
connection. The pin is process-local and only applies to the exact hostname.
"""

from __future__ import annotations

import ipaddress
import socket
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

_lock = threading.RLock()
_pins: dict[str, set[str]] = {}
_original_getaddrinfo: Any | None = None


def _pinned_records(host: str, port: int) -> list[tuple[Any, ...]]:
    with _lock:
        addresses = set(_pins.get(host, set()))
    records: list[tuple[Any, ...]] = []
    for raw in sorted(addresses):
        address = ipaddress.ip_address(raw)
        if isinstance(address, ipaddress.IPv6Address):
            sockaddr: tuple[Any, ...] = (str(address), port, 0, 0)
            family = socket.AF_INET6
        else:
            sockaddr = (str(address), port)
            family = socket.AF_INET
        records.append((family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr))
    return records


def _patched_getaddrinfo(
    hostname: str | bytes | None,
    port: int | str | None,
    *args: Any,
    **kwargs: Any,
) -> list[tuple[Any, ...]]:
    normalized = (
        hostname.decode("ascii", errors="ignore") if isinstance(hostname, bytes) else hostname
    )
    key = str(normalized).lower().rstrip(".") if normalized else ""
    with _lock:
        pinned = key in _pins
    if pinned:
        if port is None:
            return []
        return _pinned_records(key, int(port))
    assert _original_getaddrinfo is not None
    return _original_getaddrinfo(hostname, port, *args, **kwargs)


@contextmanager
def pin_dns(host: str, addresses: list[str]) -> Iterator[None]:
    """Pin ``host`` to validated addresses while the context is active."""
    global _original_getaddrinfo
    key = host.lower().rstrip(".")
    if not key or not addresses:
        raise ValueError("DNS pin requires a host and at least one address")
    with _lock:
        if _original_getaddrinfo is None:
            _original_getaddrinfo = socket.getaddrinfo
            socket.getaddrinfo = _patched_getaddrinfo  # type: ignore[assignment]
        _pins.setdefault(key, set()).update(addresses)
    try:
        yield
    finally:
        with _lock:
            current = _pins.get(key)
            if current is not None:
                current.difference_update(addresses)
                if not current:
                    _pins.pop(key, None)
            if not _pins and _original_getaddrinfo is not None:
                socket.getaddrinfo = _original_getaddrinfo  # type: ignore[assignment]
                _original_getaddrinfo = None
