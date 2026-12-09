"""Optional per-run PostgreSQL database profile.

The default MVP shares one database. When ``ASL_RUN_DB_PROFILE=database`` is
enabled, each control-plane run gets a database cloned from
``asl_run_template``. The template is created after migrations and seed by
``scripts/bootstrap_db.py``; target services derive the database name from the
run id and keep using the same local roles.

This is physical database isolation on one local PostgreSQL instance: data is
not shared between runs, but the instance remains a single failure domain.
"""

from __future__ import annotations

import os
import re
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg import sql

RUN_DB_PROFILE = "database"
VALID_PROFILES = frozenset({"shared", RUN_DB_PROFILE})
RUN_DB_PREFIX = "asl_run_"
RUN_TEMPLATE = "asl_run_template"
RUN_ID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


def profile_enabled() -> bool:
    return os.environ.get("ASL_RUN_DB_PROFILE", "shared").strip().lower() == RUN_DB_PROFILE


def validate_profile_config() -> None:
    """Fail closed on a mistyped profile or a missing admin URL.

    Without this, ``ASL_RUN_DB_PROFILE=databse`` silently behaved as the shared
    profile, and ``database`` without an admin URL failed only when the first
    run was created. Call at service startup.
    """
    raw = os.environ.get("ASL_RUN_DB_PROFILE", "shared").strip().lower()
    if raw not in VALID_PROFILES:
        raise RuntimeError(
            f"ASL_RUN_DB_PROFILE must be one of {sorted(VALID_PROFILES)}, got {raw!r}"
        )
    if raw == RUN_DB_PROFILE and not os.environ.get("RUN_DATABASE_ADMIN_URL", "").strip():
        raise RuntimeError("RUN_DATABASE_ADMIN_URL is required when ASL_RUN_DB_PROFILE=database")


def database_name_for_run(run_id: str | None) -> str | None:
    """Return the deterministic database name for a UUID run id."""
    if not run_id or not RUN_ID_RE.match(run_id):
        return None
    return RUN_DB_PREFIX + run_id.replace("-", "").lower()


def run_database_name(run_id: str | None) -> str | None:
    """Return the isolated database name only when the profile is enabled."""
    if not profile_enabled():
        return None
    return database_name_for_run(run_id)


def url_for_database(base_url: str, database: str | None) -> str:
    """Replace the database path in a PostgreSQL URL without changing auth."""
    if database is None:
        return base_url.replace("postgresql+psycopg://", "postgresql://")
    parsed = urlsplit(base_url.replace("postgresql+psycopg://", "postgresql://"))
    return urlunsplit(parsed._replace(path="/" + database))


def database_url_for_run(base_url: str, run_id: str | None) -> str:
    return url_for_database(base_url, run_database_name(run_id))


def _admin_url() -> str:
    value = os.environ.get("RUN_DATABASE_ADMIN_URL")
    if not value:
        raise RuntimeError("RUN_DATABASE_ADMIN_URL is required for run database isolation")
    return value.replace("postgresql+psycopg://", "postgresql://")


def _postgres_admin_url() -> str:
    return url_for_database(_admin_url(), "postgres")


def provider_instance_enabled() -> bool:
    """A provider instance is configured when its admin URL is present."""
    return bool(os.environ.get("PROVIDER_RUN_DATABASE_ADMIN_URL", "").strip())


def _provider_postgres_admin_url() -> str:
    value = os.environ.get("PROVIDER_RUN_DATABASE_ADMIN_URL")
    if not value:
        raise RuntimeError(
            "PROVIDER_RUN_DATABASE_ADMIN_URL is required for a separate provider instance"
        )
    return url_for_database(value, "postgres")


def _create_database_at(run_id: str, admin_url: str) -> str:
    database = database_name_for_run(run_id)
    if database is None:
        raise ValueError("run database isolation is disabled or run id is invalid")
    with psycopg.connect(admin_url, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
        if cur.fetchone() is not None:
            raise RuntimeError(f"run database already exists: {database}")
        cur.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(
                sql.Identifier(database), sql.Identifier(RUN_TEMPLATE)
            )
        )
    return database


def create_run_database(run_id: str) -> str:
    """Clone the template on the primary instance."""
    return _create_database_at(run_id, _postgres_admin_url())


def create_provider_run_database(run_id: str) -> str | None:
    """Clone the provider instance template when a separate instance is configured."""
    if not provider_instance_enabled():
        return None
    return _create_database_at(run_id, _provider_postgres_admin_url())


def run_template_url(admin_url: str) -> str:
    return url_for_database(admin_url, RUN_TEMPLATE)


def create_empty_run_template(
    admin_url: str,
    owner_role: str = "asl_run_admin_login",
) -> bool:
    """Create an empty template from template0, avoiding a clone of the live DB.

    Returns True when the template was created, False when it already existed.
    Schema and seed are loaded by bootstrap into the new template.
    """
    with (
        psycopg.connect(_admin_postgres_url(admin_url), autocommit=True) as conn,
        conn.cursor() as cur,
    ):
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (RUN_TEMPLATE,))
        if cur.fetchone() is not None:
            return False
        cur.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE template0 OWNER {}").format(
                sql.Identifier(RUN_TEMPLATE), sql.Identifier(owner_role)
            )
        )
    return True


def _admin_postgres_url(admin_url: str) -> str:
    return url_for_database(admin_url.replace("postgresql+psycopg://", "postgresql://"), "postgres")


def drop_run_template(admin_url: str) -> None:
    """Explicit operator-only refresh step; requires a quiesced stack."""
    with (
        psycopg.connect(_admin_postgres_url(admin_url), autocommit=True) as conn,
        conn.cursor() as cur,
    ):
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (RUN_TEMPLATE,))
        if cur.fetchone() is not None:
            cur.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(RUN_TEMPLATE))
            )


def ensure_run_template(
    source_database: str = "actionsemantics",
    owner_role: str = "asl_run_admin_login",
    admin_url: str | None = None,
    refresh: bool = False,
) -> None:
    """Create the template after migrations/seed (local development helper).

    ``refresh`` recreates an existing template so a migration does not leave new
    runs cloning an old schema. The caller must own the template or be a
    bootstrap/superuser (the Compose migrate service satisfies this).
    """
    postgres_url = admin_url or _postgres_admin_url()
    with psycopg.connect(postgres_url, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (RUN_TEMPLATE,))
        if cur.fetchone() is not None:
            if not refresh:
                return
            cur.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(RUN_TEMPLATE))
            )
        cur.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(
                sql.Identifier(RUN_TEMPLATE), sql.Identifier(source_database)
            )
        )
        cur.execute(
            sql.SQL("ALTER DATABASE {} OWNER TO {}").format(
                sql.Identifier(RUN_TEMPLATE), sql.Identifier(owner_role)
            )
        )
