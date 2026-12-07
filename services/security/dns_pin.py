"""Connection-time DNS pinning for worker target connections.

The allowlist validator resolves a target hostname once; this context manager
keeps ``socket.getaddrinfo`` returning those validated addresses for the
duration of a worker call, so a second DNS answer cannot redirect the
connection.

The pin is stored in a :mod:`contextvars` variable, not a process-global map:
concurrent runs for the same hostname cannot union their addresses, so a run
validated under one environment profile cannot inherit an address validated
under another. asyncio tasks, anyio worker threads and ``asyncio.to_thread``
all propagate the caller's context, so the pin applies to the connection work
spawned by the run while remaining invisible to other runs.
"""

from __future__ import annotations

import contextvars
import ipaddress
import socket
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

Pin = tuple[str, frozenset[str]]
_active_pin: contextvars.ContextVar[Pin | None] = contextvars.ContextVar(
    "asl_dns_pin", default=None
)

_install_lock = threading.RLock()
# Captured once at import so a call already inside the patched function cannot
# observe a concurrent uninstall as a missing original resolver.
_original_getaddrinfo: Any = socket.getaddrinfo
_installed = False
_active_pins = 0


def _pinned_records(addresses: frozenset[str], port: int) -> list[tuple[Any, ...]]:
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
    pin = _active_pin.get()
    if pin is not None and key == pin[0]:
        if port is None:
            return []
        return _pinned_records(pin[1], int(port))
    return _original_getaddrinfo(hostname, port, *args, **kwargs)


def _install_locked() -> None:
    global _installed
    if not _installed:
        socket.getaddrinfo = _patched_getaddrinfo  # type: ignore[assignment]
        _installed = True


@contextmanager
def pin_dns(host: str, addresses: list[str]) -> Iterator[None]:
    """Pin ``host`` to validated addresses for the current task/thread context."""
    global _active_pins, _installed
    key = host.lower().rstrip(".")
    if not key or not addresses:
        raise ValueError("DNS pin requires a host and at least one address")
    active = set(addresses)
    current = _active_pin.get()
    if current is not None and current[0] == key:
        # Nested pins for the same run union, mirroring the earlier behavior,
        # while pins in other contexts stay isolated.
        active |= current[1]
    with _install_lock:
        _install_locked()
        _active_pins += 1
    token = _active_pin.set((key, frozenset(active)))
    try:
        yield
    finally:
        _active_pin.reset(token)
        with _install_lock:
            _active_pins -= 1
            if _active_pins == 0 and _installed:
                socket.getaddrinfo = _original_getaddrinfo  # type: ignore[assignment]
                _installed = False
