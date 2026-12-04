"""Connection-time DNS pin behavior."""

from __future__ import annotations

import socket

import pytest

from services.security.dns_pin import pin_dns

pytestmark = pytest.mark.unit


def test_pin_returns_only_validated_addresses() -> None:
    original = socket.getaddrinfo
    with pin_dns("target.example", ["127.0.0.1", "127.0.0.2"]):
        records = socket.getaddrinfo("target.example", 8080, type=socket.SOCK_STREAM)
        addresses = {record[4][0] for record in records}
        assert addresses == {"127.0.0.1", "127.0.0.2"}
        assert all(record[4][1] == 8080 for record in records)
    assert socket.getaddrinfo is original


def test_nested_pins_restore_only_after_last_release() -> None:
    original = socket.getaddrinfo
    with pin_dns("nested.example", ["127.0.0.1"]):
        with pin_dns("nested.example", ["127.0.0.2"]):
            addresses = {
                record[4][0]
                for record in socket.getaddrinfo("nested.example", 80, type=socket.SOCK_STREAM)
            }
            assert addresses == {"127.0.0.1", "127.0.0.2"}
        addresses = {
            record[4][0]
            for record in socket.getaddrinfo("nested.example", 80, type=socket.SOCK_STREAM)
        }
        assert addresses == {"127.0.0.1"}
    assert socket.getaddrinfo is original
