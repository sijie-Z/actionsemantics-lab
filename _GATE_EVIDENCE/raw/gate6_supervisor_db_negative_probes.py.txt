"""Gate 6 independent DB negative-probe matrix (supervisor run 2).

Runs as each LOGIN role against the host PostgreSQL used by the integration
fixture, after the fixture has recreated the schemas.

Exit code 0 only when every expected outcome matches.
"""

from __future__ import annotations

import json
import sys
from typing import Any

import psycopg

HOST = "127.0.0.1"
PORT = "55432"
DB = "actionsemantics"

ROLE_URLS = {
    "control": f"postgresql://asl_control_login:local-control-only-change-me@{HOST}:{PORT}/{DB}",
    "business": f"postgresql://asl_business_login:local-business-only-change-me@{HOST}:{PORT}/{DB}",
    "payment": f"postgresql://asl_payment_login:local-payment-only-change-me@{HOST}:{PORT}/{DB}",
    "oracle": f"postgresql://asl_oracle_login:local-oracle-only-change-me@{HOST}:{PORT}/{DB}",
    "bootstrap": f"postgresql://asl_bootstrap:local-only-change-me@{HOST}:{PORT}/{DB}",
}

DENIED: list[tuple[str, str, str]] = [
    # (role, label, sql)
    ("control", "control.run_events UPDATE", "UPDATE control.run_events SET event_type='x'"),
    ("control", "control.run_events DELETE", "DELETE FROM control.run_events"),
    (
        "control",
        "control.oracle_snapshots UPDATE",
        "UPDATE control.oracle_snapshots SET outcome='UNKNOWN'",
    ),
    ("control", "control.oracle_snapshots DELETE", "DELETE FROM control.oracle_snapshots"),
    (
        "control",
        "control.effect_contracts UPDATE",
        "UPDATE control.effect_contracts SET version=2",
    ),
    ("control", "control.effect_contracts DELETE", "DELETE FROM control.effect_contracts"),
    ("control", "control.scenarios UPDATE", "UPDATE control.scenarios SET name='x'"),
    ("control", "control.scenarios DELETE", "DELETE FROM control.scenarios"),
    ("control", "control.artifacts UPDATE", "UPDATE control.artifacts SET storage_key='x'"),
    ("control", "control.artifacts DELETE", "DELETE FROM control.artifacts"),
    (
        "payment",
        "provider.refund_effects UPDATE",
        "UPDATE provider.refund_effects SET amount_minor=1",
    ),
    ("payment", "provider.refund_effects DELETE", "DELETE FROM provider.refund_effects"),
    ("payment", "provider.refund_jobs DELETE", "DELETE FROM provider.refund_jobs"),
    (
        "payment",
        "provider.idempotency_records DELETE",
        "DELETE FROM provider.idempotency_records",
    ),
    ("business", "business.orders DELETE", "DELETE FROM business.orders"),
    ("business", "business.refund_cases DELETE", "DELETE FROM business.refund_cases"),
    (
        "business",
        "business.refund_read_model UPDATE",
        "UPDATE business.refund_read_model SET visible_effect_count=99",
    ),
    # Oracle reads that must be denied.
    ("oracle", "oracle SELECT * provider.refund_effects", "SELECT * FROM provider.refund_effects LIMIT 1"),
    (
        "oracle",
        "oracle SELECT provider_payload_hash",
        "SELECT provider_payload_hash FROM provider.refund_effects LIMIT 1",
    ),
    ("oracle", "oracle SELECT * provider.refund_jobs", "SELECT * FROM provider.refund_jobs LIMIT 1"),
    (
        "oracle",
        "oracle SELECT payload_hash refund_jobs",
        "SELECT payload_hash FROM provider.refund_jobs LIMIT 1",
    ),
    (
        "oracle",
        "oracle SELECT * provider.idempotency_records",
        "SELECT * FROM provider.idempotency_records LIMIT 1",
    ),
    ("oracle", "oracle SELECT * business.orders", "SELECT * FROM business.orders LIMIT 1"),
    (
        "oracle",
        "oracle SELECT provider_payment_id payment_authorizations",
        "SELECT provider_payment_id FROM provider.payment_authorizations LIMIT 1",
    ),
    ("oracle", "oracle SELECT COUNT(*) control.run_events", "SELECT COUNT(*) FROM control.run_events"),
    # Oracle writes that must be denied.
    (
        "oracle",
        "oracle UPDATE business.orders",
        "UPDATE business.orders SET total_minor=total_minor",
    ),
    ("oracle", "oracle DELETE business.refund_cases", "DELETE FROM business.refund_cases"),
    (
        "oracle",
        "oracle UPDATE provider.refund_effects",
        "UPDATE provider.refund_effects SET amount_minor=amount_minor",
    ),
    (
        "oracle",
        "oracle DELETE provider.idempotency_records",
        "DELETE FROM provider.idempotency_records",
    ),
]

ORACLE_APPROVED_READS: list[tuple[str, str]] = [
    (
        "provider.refund_effects approved column list",
        "SELECT effect_id, refund_case_id, order_id, provider_payment_id, amount_minor, "
        "currency, provider_scope, provider_operation_id, run_id, committed_at "
        "FROM provider.refund_effects LIMIT 1",
    ),
    (
        "provider.refund_jobs approved column list",
        "SELECT provider_operation_id, refund_case_id, order_id, provider_payment_id, "
        "amount_minor, currency, run_id, state, accepted_at, scheduled_commit_at, "
        "completed_at, completed_effect_id FROM provider.refund_jobs LIMIT 1",
    ),
    (
        "business.refund_cases approved columns",
        "SELECT refund_case_id, order_id FROM business.refund_cases LIMIT 1",
    ),
    (
        "business.refund_read_model approved columns",
        "SELECT refund_case_id, visible_effect_count FROM business.refund_read_model LIMIT 1",
    ),
]

DEFAULT_ACL = {
    "control": {"main": "asl_control_login", "other": ["asl_business_login"]},
    "business": {"main": "asl_business_login", "other": ["asl_payment_login"]},
    "provider": {"main": "asl_payment_login", "other": ["asl_oracle_login"]},
}


def main() -> int:
    failures: list[str] = []
    report: dict[str, Any] = {"denied": [], "approved_reads": [], "roles": [], "default_acl": []}

    # DB version probe.
    try:
        with psycopg.connect(ROLE_URLS["bootstrap"], autocommit=True) as conn, conn.cursor() as cur:
            cur.execute("SELECT version(), current_database(), current_user")
            row = cur.fetchone()
            report["database"] = {"version": row[0], "database": row[1], "user": row[2]}
    except Exception as exc:  # noqa: BLE001
        failures.append(f"database version probe failed: {exc!r}")
        report["database"] = {"error": repr(exc)}

    # Denial matrix.
    for role, label, sql in DENIED:
        entry = {"role": role, "label": label, "sql": sql}
        try:
            with psycopg.connect(ROLE_URLS[role], autocommit=True) as conn, conn.cursor() as cur:
                cur.execute(sql)
            entry["result"] = "FAIL: statement succeeded, permission not denied"
            failures.append(f"{role} / {label}: statement succeeded")
        except psycopg.errors.InsufficientPrivilege as exc:
            entry["result"] = "PASS: InsufficientPrivilege (42501)"
            entry["error"] = str(exc).strip()
        except Exception as exc:  # noqa: BLE001
            entry["result"] = f"FAIL: unexpected {type(exc).__name__}: {exc}"
            failures.append(f"{role} / {label}: unexpected {type(exc).__name__}: {exc}")
        report["denied"].append(entry)

    # Oracle approved reads must succeed.
    for label, sql in ORACLE_APPROVED_READS:
        entry = {"label": label, "sql": sql}
        try:
            with (
                psycopg.connect(ROLE_URLS["oracle"], autocommit=True) as conn,
                conn.cursor() as cur,
            ):
                cur.execute(sql)
                rows = cur.fetchall()
            entry["result"] = f"PASS: {len(rows)} row(s)"
        except Exception as exc:  # noqa: BLE001
            entry["result"] = f"FAIL: {type(exc).__name__}: {exc}"
            failures.append(f"oracle approved read {label}: {type(exc).__name__}: {exc}")
        report["approved_reads"].append(entry)

    # Role attributes.
    try:
        with psycopg.connect(ROLE_URLS["bootstrap"], autocommit=True) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
                "FROM pg_roles WHERE rolname LIKE 'asl_%' ORDER BY rolname"
            )
            rows = cur.fetchall()
        for row in rows:
            name, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls = row
            entry = {
                "rolname": name,
                "rolsuper": rolsuper,
                "rolcreatedb": rolcreatedb,
                "rolcreaterole": rolcreaterole,
                "rolbypassrls": rolbypassrls,
            }
            if name == "asl_run_admin_login":
                ok = (rolsuper, rolcreatedb, rolcreaterole, rolbypassrls) == (
                    False,
                    True,
                    False,
                    False,
                )
            else:
                ok = not any((rolsuper, rolcreatedb, rolcreaterole, rolbypassrls))
            entry["result"] = "PASS" if ok else "FAIL"
            if not ok:
                failures.append(f"role attribute violation: {entry}")
            report["roles"].append(entry)
    except Exception as exc:  # noqa: BLE001
        failures.append(f"role attribute query failed: {exc!r}")

    # Default ACL probe (transaction rolled back).
    try:
        with psycopg.connect(ROLE_URLS["bootstrap"]) as conn, conn.cursor() as cur:
            try:
                for schema, spec in DEFAULT_ACL.items():
                    cur.execute(f"CREATE TABLE {schema}.acl_probe (id INT)")
                    main = spec["main"]
                    checks: dict[str, Any] = {}
                    for privilege, expected in [
                        ("SELECT", True),
                        ("INSERT", False),
                        ("UPDATE", False),
                        ("DELETE", False),
                        ("TRUNCATE", False),
                    ]:
                        cur.execute(
                            "SELECT has_table_privilege(%s, %s, %s)",
                            (main, f"{schema}.acl_probe", privilege),
                        )
                        actual = cur.fetchone()[0]
                        checks[f"{main}:{privilege}"] = {"expected": expected, "actual": actual}
                        if actual != expected:
                            failures.append(
                                f"default ACL {schema} {main} {privilege}: expected {expected}, got {actual}"
                            )
                    for other in spec["other"]:
                        cur.execute(
                            "SELECT has_table_privilege(%s, %s, 'SELECT')",
                            (other, f"{schema}.acl_probe"),
                        )
                        actual = cur.fetchone()[0]
                        checks[f"{other}:SELECT"] = {"expected": False, "actual": actual}
                        if actual is not False:
                            failures.append(
                                f"default ACL {schema} {other} SELECT: expected False, got {actual}"
                            )
                    report["default_acl"].append({"schema": schema, "checks": checks})
            finally:
                conn.rollback()
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "WHERE n.nspname IN ('control','business','provider') AND c.relname='acl_probe'"
                )
                leftover = cur.fetchone()[0]
            report["default_acl_leftover_tables"] = leftover
            if leftover != 0:
                failures.append(f"default ACL probe left {leftover} table(s) behind")
    except Exception as exc:  # noqa: BLE001
        failures.append(f"default ACL probe failed: {type(exc).__name__}: {exc}")

    report["failures"] = failures
    report["verdict"] = "PASS" if not failures else "FAIL"
    print(json.dumps(report, indent=2, default=str))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
