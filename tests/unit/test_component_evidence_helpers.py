"""Unit tests for producer-evidence helpers (no database)."""

from __future__ import annotations

import pytest

from services.runtime.component_evidence import (
    DEFAULT_CAPABILITY_TTL_SECONDS,
    DEFAULT_EVIDENCE_ALLOWED_HOSTS,
    EvidenceDeliveryError,
    _is_loopback,
    capability_ttl_seconds,
    env_flag,
    evidence_allowed_hosts,
    hash_component_token,
    mint_component_token,
    validate_evidence_url,
    verify_component_token,
)


def test_env_flag_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ASL_TEST_FLAG", raising=False)
    assert env_flag("ASL_TEST_FLAG") is False
    assert env_flag("ASL_TEST_FLAG", default=True) is True
    for raw in ("1", "true", " TRUE ", "yes", "on"):
        monkeypatch.setenv("ASL_TEST_FLAG", raw)
        assert env_flag("ASL_TEST_FLAG") is True
    for raw in ("0", "false", "no", "off", "maybe", ""):
        monkeypatch.setenv("ASL_TEST_FLAG", raw)
        assert env_flag("ASL_TEST_FLAG") is False


def test_minted_tokens_are_urlsafe_and_unique() -> None:
    first = mint_component_token()
    second = mint_component_token()
    assert first != second
    assert len(first) >= 32
    assert all(char.isalnum() or char in "-_" for char in first)


def test_hash_and_verify_component_token() -> None:
    token = mint_component_token()
    digest = hash_component_token(token)
    assert len(digest) == 64
    assert digest == hash_component_token(token)
    assert verify_component_token(token, digest) is True
    assert verify_component_token(token + "x", digest) is False
    assert verify_component_token(token, hash_component_token("other")) is False


def test_capability_ttl_seconds_parsing_and_clamping(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ASL_COMPONENT_CAPABILITY_TTL_SECONDS", raising=False)
    assert capability_ttl_seconds() == DEFAULT_CAPABILITY_TTL_SECONDS
    monkeypatch.setenv("ASL_COMPONENT_CAPABILITY_TTL_SECONDS", "not-a-number")
    assert capability_ttl_seconds() == DEFAULT_CAPABILITY_TTL_SECONDS
    monkeypatch.setenv("ASL_COMPONENT_CAPABILITY_TTL_SECONDS", "1")
    assert capability_ttl_seconds() == 60
    monkeypatch.setenv("ASL_COMPONENT_CAPABILITY_TTL_SECONDS", str(10**9))
    assert capability_ttl_seconds() == 7 * 24 * 60 * 60
    monkeypatch.setenv("ASL_COMPONENT_CAPABILITY_TTL_SECONDS", "3600")
    assert capability_ttl_seconds() == 3600


def test_evidence_allowed_hosts_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ASL_EVIDENCE_ALLOWED_HOSTS", raising=False)
    assert evidence_allowed_hosts() == DEFAULT_EVIDENCE_ALLOWED_HOSTS
    monkeypatch.setenv("ASL_EVIDENCE_ALLOWED_HOSTS", " , ")
    assert evidence_allowed_hosts() == DEFAULT_EVIDENCE_ALLOWED_HOSTS
    monkeypatch.setenv("ASL_EVIDENCE_ALLOWED_HOSTS", " API.Example.COM. , api,127.0.0.1 ")
    assert evidence_allowed_hosts() == frozenset({"api.example.com", "api", "127.0.0.1"})


def test_loopback_detection() -> None:
    assert _is_loopback("127.0.0.1") is True
    assert _is_loopback("::1") is True
    assert _is_loopback("10.1.2.3") is False
    assert _is_loopback("localhost") is False


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("http://127.0.0.1:8000/internal", frozenset()),
        ("https://api:8443/internal", frozenset({"api"})),
        (" http://localhost/internal ", DEFAULT_EVIDENCE_ALLOWED_HOSTS),
    ],
)
def test_valid_evidence_urls_are_accepted(url: str, allowed: frozenset[str]) -> None:
    assert validate_evidence_url(url, allowed_hosts=allowed) == url.strip()


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("", "evidence URL is required"),
        ("ftp://api/internal", "http or https"),
        ("http://user:pass@api/internal", "must not contain credentials"),
        ("http://api/internal#fragment", "must not contain a fragment"),
        ("http://evil.example/internal", "not allowlisted"),
    ],
)
def test_invalid_evidence_urls_are_rejected(url: str, message: str) -> None:
    with pytest.raises(EvidenceDeliveryError, match=message):
        validate_evidence_url(url, allowed_hosts=frozenset({"api"}))


def test_evidence_url_requires_a_host() -> None:
    with pytest.raises(EvidenceDeliveryError, match="include a host"):
        validate_evidence_url("http:///internal", allowed_hosts=frozenset())


def test_loopback_is_allowed_without_allowlist_entry() -> None:
    assert (
        validate_evidence_url("http://127.0.0.1/internal", allowed_hosts=frozenset())
        == "http://127.0.0.1/internal"
    )
