"""Unit tests for run-database naming and URL helpers (no database)."""

from __future__ import annotations

import pytest

from services.runtime.run_db import (
    _admin_url,
    database_name_for_run,
    database_url_for_run,
    profile_enabled,
    provider_instance_enabled,
    run_database_name,
    run_template_url,
    url_for_database,
)

RUN_ID = "11111111-1111-4111-8111-111111111111"
RUN_DB_NAME = "asl_run_" + RUN_ID.replace("-", "")


@pytest.fixture(autouse=True)
def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ASL_RUN_DB_PROFILE", "RUN_DATABASE_ADMIN_URL", "PROVIDER_RUN_DATABASE_ADMIN_URL"):
        monkeypatch.delenv(name, raising=False)


def test_database_name_for_run() -> None:
    assert database_name_for_run(RUN_ID) == RUN_DB_NAME
    assert database_name_for_run(RUN_ID.upper()) == RUN_DB_NAME
    assert database_name_for_run(None) is None
    assert database_name_for_run("") is None
    assert database_name_for_run("not-a-uuid") is None


def test_profile_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    assert profile_enabled() is False
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", " DATABASE ")
    assert profile_enabled() is True
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", "shared")
    assert profile_enabled() is False


def test_run_database_name_respects_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    assert run_database_name(RUN_ID) is None
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", "database")
    assert run_database_name(RUN_ID) == RUN_DB_NAME


def test_url_for_database_replaces_path_and_normalises_driver() -> None:
    base = "postgresql+psycopg://asl_control@127.0.0.1:55432/actionsemantics"
    assert url_for_database(base, None) == (
        "postgresql://asl_control@127.0.0.1:55432/actionsemantics"
    )
    assert url_for_database(base, RUN_DB_NAME) == (
        f"postgresql://asl_control@127.0.0.1:55432/{RUN_DB_NAME}"
    )
    with_query = "postgresql://asl_control@host/db?sslmode=disable"
    assert url_for_database(with_query, "other") == (
        "postgresql://asl_control@host/other?sslmode=disable"
    )


def test_database_url_for_run(monkeypatch: pytest.MonkeyPatch) -> None:
    base = "postgresql+psycopg://asl_control@host/mydb"
    assert database_url_for_run(base, RUN_ID) == "postgresql://asl_control@host/mydb"
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", "database")
    assert database_url_for_run(base, RUN_ID) == f"postgresql://asl_control@host/{RUN_DB_NAME}"


def test_run_template_url() -> None:
    assert run_template_url("postgresql+psycopg://asl_control@host/db") == (
        "postgresql://asl_control@host/asl_run_template"
    )


def test_provider_instance_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    assert provider_instance_enabled() is False
    monkeypatch.setenv("PROVIDER_RUN_DATABASE_ADMIN_URL", " ")
    assert provider_instance_enabled() is False
    monkeypatch.setenv("PROVIDER_RUN_DATABASE_ADMIN_URL", "postgresql://x/y")
    assert provider_instance_enabled() is True


def test_admin_url_requires_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="RUN_DATABASE_ADMIN_URL"):
        _admin_url()
    monkeypatch.setenv(
        "RUN_DATABASE_ADMIN_URL",
        "postgresql+psycopg://asl_control@127.0.0.1:55432/actionsemantics",
    )
    assert _admin_url() == "postgresql://asl_control@127.0.0.1:55432/actionsemantics"
