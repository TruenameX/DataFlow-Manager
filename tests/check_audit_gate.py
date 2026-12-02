"""Partial read-only preflight for the authorised TASK-014/020 run.

This is a deliberately narrow snapshot for the checked local server, not a
general assertion that extensions, OS agents, or future sessions cannot audit.
The harness invokes it but it does not authorise DDL: checks of the new
database and safe password handling are still required.
"""

import re
import time


class AuditRejected(RuntimeError):
    def __init__(self):
        super().__init__("AUDIT_EVIDENCE_REQUIRED")


def _require(condition):
    # Do not use assert: the safety check must also run under python -O.
    if not condition:
        raise AuditRejected()


def _row(cursor, query, params=None):
    cursor.execute(query, params)
    result = cursor.fetchone()
    _require(result is not None)
    return result


def audit_snapshot_only(admin, executor, database, prep, test, *, clock=time.monotonic):
    """Check two *live* connections; do not accept saved evidence or flags.

    ``admin`` must be the postgres read-only audit session in postgres;
    ``executor`` is the authenticated Test_User session. This does not close
    either connection or run any DDL. A monotonic time limit bounds
    staleness, not a concurrent-server-state or hostile-superuser race.
    """
    start = clock()
    match = re.fullmatch(r"task005_([0-9a-f]{32})", database, re.ASCII)
    _require(match is not None)
    suffix = match.group(1)
    _require(prep == "task005_prep_" + suffix and test == "task005_test_" + suffix)
    with admin.cursor() as a, executor.cursor() as e:
        _require(_row(a, "SELECT current_setting('transaction_read_only')") == ("on",))
        identity_query = ("SELECT current_setting('server_version_num'),current_database(),"
                          "session_user,current_user,host(inet_server_addr()),inet_server_port(),"
                          "pg_postmaster_start_time()")
        ai = _row(a, identity_query)
        ei = _row(e, identity_query)
        _require(ai[:6] == ("180006", "postgres", "postgres", "postgres", "172.17.0.2", 5432))
        _require(ei[:6] == ("180006", "postgres", "Test_User", "Test_User", "172.17.0.2", 5432))
        _require(ai[6] == ei[6] and ai[6] is not None)
        _require(_row(a, "SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user") == (True, True, True))
        _require(_row(e, "SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user") == (False, True, True))

        # Applicable to nested ALTER ROLE in the existing synthetic password
        # helper: settings are checked in both actual sessions, while the
        # absence of role/database overrides and loaded audit libraries is
        # established from the privileged current snapshot.
        settings = ("SELECT current_setting('shared_preload_libraries'),"
                    "current_setting('session_preload_libraries'),"
                    "current_setting('local_preload_libraries'),"
                    "current_setting('log_statement'),current_setting('log_duration'),"
                    "current_setting('log_min_duration_statement'),"
                    "current_setting('log_parameter_max_length_on_error')")
        _require(_row(a, settings) == ("", "", "", "none", "off", "-1", "0"))
        # The executing role cannot read superuser-only preload values.
        _require(_row(e, "SELECT current_setting('log_statement'),current_setting('log_duration'),"
                         "current_setting('log_min_duration_statement'),"
                         "current_setting('log_parameter_max_length_on_error')") == ("none", "off", "-1", "0"))
        for query in (
            "SELECT count(*) FROM pg_settings WHERE name LIKE 'pgaudit.%'",
            "SELECT count(*) FROM pg_file_settings WHERE error IS NOT NULL",
            "SELECT count(*) FROM pg_db_role_setting",
            "SELECT count(*) FROM pg_event_trigger WHERE evtenabled <> 'D'",
            "SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL OR auth_method <> 'scram-sha-256'",
        ):
            _require(_row(a, query) == (0,))
        _require(_row(a, "SELECT count(*) FROM pg_hba_file_rules")[0] > 0)
        _require(_row(a, "SELECT coalesce(array_agg(extname ORDER BY extname),ARRAY[]::name[]) FROM pg_extension") == (["plpgsql"],))
        _require(_row(a, "SELECT count(*) FROM pg_database d CROSS JOIN LATERAL "
                         "aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) x "
                         "WHERE x.grantee=0 AND x.privilege_type='CONNECT' AND d.datallowconn") == (0,))
        _require(_row(a, "SELECT pg_get_userbyid(datdba),datallowconn,"
                         "has_database_privilege('Test_User',oid,'CONNECT'),"
                         "has_database_privilege('dataflow_app',oid,'CONNECT'),"
                         "has_database_privilege('dataflow_test',oid,'CONNECT'),"
                         "has_database_privilege('postgres',oid,'CONNECT') "
                         "FROM pg_database WHERE datname='task004_4ad4a493c281'") ==
                 ("postgres", True, False, True, True, True))
        _require(_row(a, "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid "
                         "JOIN pg_roles b ON b.oid=m.member WHERE r.rolname IN "
                         "('postgres','Test_User','dataflow_app','dataflow_test') OR b.rolname IN "
                         "('postgres','Test_User','dataflow_app','dataflow_test')") == (0,))
        _require(_row(a, "SELECT count(*) FROM pg_database WHERE datname=%s", (database,)) == (0,))
        _require(_row(a, "SELECT count(*) FROM pg_roles WHERE rolname=ANY(%s)", ([prep, test],)) == (0,))
        # Other client sessions could change ACL, logging or schema between
        # audit and test; exclude our own two known connections only.
        _require(_row(a, "SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend' "
                         "AND pid NOT IN (pg_backend_pid(),%s)",
                         (_row(e, "SELECT pg_backend_pid()")[0],)) == (0,))
    _require(0 <= clock() - start <= 10.0)


def audit_for_credential_provisioning(admin, executor, database, prep, test):
    """Verify live facts but refuse DDL until credential delivery is proven safe.

    The existing PL/pgSQL helper creates a nested ALTER ROLE containing the
    plaintext credential. Server-side error/audit paths may observe that SQL;
    the snapshot alone does not prove otherwise. This is an unconditional
    safety rejection, not an operator-controlled approval flag.
    """
    audit_snapshot_only(admin, executor, database, prep, test)
    raise AuditRejected()


def verify_audit_backend_closed(executor, audit_pid):
    """Confirm that the known audit session ended, without reading query text."""
    _require(type(audit_pid) is int and audit_pid > 0)
    with executor.cursor() as cursor:
        _require(_row(cursor, "SELECT count(*) FROM pg_stat_activity WHERE pid=%s",
                      (audit_pid,)) == (0,))


def inspect_preprovisioned_stand(admin, prep_conn, test_conn, database, prep, test):
    """Inspect a pre-existing stand; never provision it or authorise an E2E run.

    Connections are authenticated, live sessions. The privileged session must
    remain read-only in postgres; the other two must already be in the distinct
    synthetic database. This is only part of a future audit gate: callers must
    separately verify the secret source, audit backend closure, isolation and
    freshness, and obtain an independent review before running any E2E.
    """
    match = re.fullmatch(r"task005_([0-9a-f]{32})", database, re.ASCII)
    _require(match is not None)
    suffix = match.group(1)
    _require(prep == "task005_prep_" + suffix and test == "task005_test_" + suffix)
    identity_sql = ("SELECT current_setting('server_version_num'),current_database(),"
                    "session_user,current_user,host(inet_server_addr()),inet_server_port(),"
                    "pg_postmaster_start_time()")
    with admin.cursor() as a, prep_conn.cursor() as p, test_conn.cursor() as t:
        _require(_row(a, "SELECT current_setting('transaction_read_only')") == ("on",))
        ai, pi, ti = (_row(cursor, identity_sql) for cursor in (a, p, t))
        _require(ai[:6] == ("180006", "postgres", "postgres", "postgres", "172.17.0.2", 5432))
        _require(pi[:6] == ("180006", database, prep, prep, "172.17.0.2", 5432))
        _require(ti[:6] == ("180006", database, test, test, "172.17.0.2", 5432))
        _require(ai[6] is not None and ai[6] == pi[6] == ti[6])
        _require(_row(a, "SELECT pg_get_userbyid(datdba),datallowconn FROM pg_database WHERE datname=%s",
                      (database,)) == ("Test_User", True))
        for role in (prep, test):
            _require(_row(a, "SELECT rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls "
                             "FROM pg_roles WHERE rolname=%s", (role,)) ==
                     (True, False, False, False, False, False))
            _require(_row(a, "SELECT count(*) FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles "
                             "WHERE rolname=%s)", (role,)) == (0,))
            _require(_row(a, "SELECT count(*) FROM pg_database WHERE datallowconn AND datname<>%s "
                             "AND has_database_privilege(%s,oid,'CONNECT')", (database, role)) == (0,))
            _require(_row(a, "SELECT has_database_privilege(%s,oid,'CONNECT') FROM pg_database "
                             "WHERE datname=%s", (role, database)) == (True,))
        _require(_row(a, "SELECT count(*) FROM pg_database d CROSS JOIN LATERAL "
                         "aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) x "
                         "WHERE d.datname=%s AND x.grantee=0 AND x.privilege_type='CONNECT'", (database,)) == (0,))
        _require(_row(p, "SELECT coalesce(array_agg(c.relname ORDER BY c.relname),ARRAY[]::name[]) "
                         "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                         "WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')") ==
                 (["alembic_version", "data_sources"],))
        _require(_row(p, "SELECT version_num FROM public.alembic_version") == ("0002_host_policy",))
        _require(_row(p, "SELECT coalesce(array_agg(extname ORDER BY extname),ARRAY[]::name[]) "
                         "FROM pg_extension") == (["plpgsql"],))
        _require(_row(p, "SELECT count(*) FROM pg_event_trigger WHERE evtenabled <> 'D'") == (0,))
