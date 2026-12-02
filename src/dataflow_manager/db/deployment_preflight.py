"""Read-only deployment snapshot for the service PostgreSQL logging profile.

Run with a separately provisioned auditor capable of reading server settings
and catalogs.  This is not a continuous monitor and cannot inspect external
logging agents or unknown hooks.  It never changes the database or /health.
"""
from __future__ import annotations

import os
import sys
from typing import Mapping

from dataflow_manager.db.config import load_database_config
from dataflow_manager.security.secret_file import read_secret_file


# Exact values intentionally fail closed rather than infer safe alternatives.
_REQUIRED_SETTINGS = {
    "log_error_verbosity": "terse",
    "log_statement": "none",
    "log_duration": "off",
    "log_min_duration_statement": "-1",
    "log_min_duration_sample": "-1",
    "log_transaction_sample_rate": "0",
    "log_parameter_max_length": "0",
    "log_parameter_max_length_on_error": "0",
    "log_min_error_statement": "panic",
    "shared_preload_libraries": "",
    "session_preload_libraries": "",
    "local_preload_libraries": "",
}


class DeploymentPreflightError(RuntimeError):
    """Fixed diagnostic; never render a database exception or settings value."""

    def __init__(self) -> None:
        super().__init__("DEPLOYMENT_PREFLIGHT_FAILED")


def verify_snapshot(connection, *, database: str, runtime_user: str, auditor: str) -> None:
    """Check one read-only auditor session, raising a fixed error on any doubt.

    Database/role overrides are rejected for the runtime identity, because
    settings observed in the auditor session may otherwise differ from it.
    A clean snapshot is not evidence about future changes or non-PG agents.
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute("SELECT pg_catalog.current_database(), current_user")
            if cursor.fetchone() != (database, auditor):
                raise ValueError
            cursor.execute(
                "SELECT name, setting FROM pg_catalog.pg_settings WHERE name = ANY(%s)",
                (list(_REQUIRED_SETTINGS),),
            )
            rows = cursor.fetchall()
            if len(rows) != len(_REQUIRED_SETTINGS) or dict(rows) != _REQUIRED_SETTINGS:
                raise ValueError
            cursor.execute("SELECT pg_catalog.count(*) FROM pg_catalog.pg_settings WHERE name LIKE 'pgaudit.%'")
            if cursor.fetchone() != (0,):
                raise ValueError
            cursor.execute("SELECT extname FROM pg_catalog.pg_extension WHERE extname <> 'plpgsql'")
            if cursor.fetchall():
                raise ValueError
            cursor.execute(
                "SELECT pg_catalog.count(*) FROM pg_catalog.pg_db_role_setting "
                "WHERE (setdatabase = 0 OR setdatabase = (SELECT oid FROM pg_catalog.pg_database WHERE datname = %s)) "
                "AND (setrole = 0 OR setrole IN (SELECT oid FROM pg_catalog.pg_roles WHERE rolname IN (%s, %s)))",
                (database, runtime_user, auditor),
            )
            if cursor.fetchone() != (0,):
                raise ValueError
            cursor.execute("SELECT pg_catalog.count(*) FROM pg_catalog.pg_roles WHERE rolname = %s", (runtime_user,))
            if cursor.fetchone() != (1,):
                raise ValueError
    except Exception:
        raise DeploymentPreflightError() from None


def preflight(environment: Mapping[str, str], *, connect=None) -> None:
    """Run preflight using explicit service endpoint and separate auditor secret.

    Required DFM_DB_* values are the application's actual service DB config;
    DFM_AUDIT_DB_USER/PASSWORD identify a separately managed auditor. No
    secret-bearing exception, input or settings value crosses this boundary.
    """
    try:
        config = load_database_config(environment)
        auditor = environment["DFM_AUDIT_DB_USER"]
        if "DFM_AUDIT_DB_PASSWORD" in environment and "DFM_AUDIT_DB_PASSWORD_FILE" in environment:
            raise ValueError
        if "DFM_AUDIT_DB_PASSWORD_FILE" in environment:
            password = read_secret_file(environment["DFM_AUDIT_DB_PASSWORD_FILE"])
        else:
            password = environment["DFM_AUDIT_DB_PASSWORD"]
        if (not isinstance(auditor, str) or not auditor or auditor == config.user or not isinstance(password, str)
                or not password or "\x00" in auditor or "\x00" in password):
            raise ValueError
        if connect is None:
            import psycopg
            connect = psycopg.connect
        # Match the service connection policy; never accept ambient PG* options.
        with connect(host=config.host, port=config.port, dbname=config.name,
                     user=auditor, password=password, connect_timeout=config.connect_timeout,
                     sslmode="disable", gssencmode="disable", require_auth="scram-sha-256") as connection:
            verify_snapshot(connection, database=config.name, runtime_user=config.user, auditor=auditor)
    except Exception:
        raise DeploymentPreflightError() from None


def main() -> int:
    try:
        preflight(os.environ)
    except DeploymentPreflightError:
        print("DEPLOYMENT_PREFLIGHT_FAILED", file=sys.stderr)
        return 1
    print("DEPLOYMENT_PREFLIGHT_PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
