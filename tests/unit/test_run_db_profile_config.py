"""Fail-closed validation of the run DB profile configuration."""

import pytest

from services.runtime.run_db import validate_profile_config

ADMIN_URL = "postgresql://asl_run_admin@127.0.0.1:55432/actionsemantics"


@pytest.fixture(autouse=True)
def _clear_profile_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ASL_RUN_DB_PROFILE", "RUN_DATABASE_ADMIN_URL"):
        monkeypatch.delenv(name, raising=False)


def test_default_profile_is_shared_and_valid() -> None:
    validate_profile_config()


def test_shared_profile_does_not_require_admin_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", "shared")
    validate_profile_config()


def test_database_profile_requires_admin_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", "database")
    with pytest.raises(RuntimeError, match="RUN_DATABASE_ADMIN_URL"):
        validate_profile_config()


def test_database_profile_with_admin_url_is_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", "database")
    monkeypatch.setenv("RUN_DATABASE_ADMIN_URL", ADMIN_URL)
    validate_profile_config()


def test_mistyped_profile_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", "databse")
    monkeypatch.setenv("RUN_DATABASE_ADMIN_URL", ADMIN_URL)
    with pytest.raises(RuntimeError, match="ASL_RUN_DB_PROFILE"):
        validate_profile_config()


def test_profile_value_is_normalized(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", " Database ")
    monkeypatch.setenv("RUN_DATABASE_ADMIN_URL", ADMIN_URL)
    validate_profile_config()
