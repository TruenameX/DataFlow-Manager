"""Fail-closed checks for the read-only audit evidence."""
import importlib.util
from pathlib import Path
import subprocess
import sys

import pytest

spec = importlib.util.spec_from_file_location("check_audit_gate", Path(__file__).parents[1] / "check_audit_gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class Cursor:
    def __init__(self, rows):
        self.rows = iter(rows)
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def execute(self, query, params=None):
        self.executed.append((query, params))

    def fetchone(self):
        return next(self.rows)


class Connection:
    def __init__(self, rows):
        self.cur = Cursor(rows)

    def cursor(self):
        return self.cur


START = object()
SUFFIX = "a" * 32
NAMES = ("task005_" + SUFFIX, "task005_prep_" + SUFFIX, "task005_test_" + SUFFIX)
ADMIN_ROWS = [
    ("on",),
    ("180006", "postgres", "postgres", "postgres", "172.17.0.2", 5432, START),
    (True, True, True),
    ("", "", "", "none", "off", "-1", "0"),
    *([(0,)] * 5), (7,),
    (["plpgsql"],), (0,), ("postgres", True, False, True, True, True),
    (0,), (0,), (0,), (0,),
]
EXECUTOR_ROWS = [
    ("180006", "postgres", "Test_User", "Test_User", "172.17.0.2", 5432, START),
    (False, True, True), ("none", "off", "-1", "0"), (42,),
]


def test_live_snapshot_accepts_verified_evidence_and_executes_no_ddl():
    admin, executor = Connection(ADMIN_ROWS), Connection(EXECUTOR_ROWS)
    gate.audit_snapshot_only(admin, executor, *NAMES, clock=lambda: 1)
    queries = [item[0] for item in admin.cur.executed + executor.cur.executed]
    assert queries and all(query.startswith("SELECT ") for query in queries)


def test_live_evidence_cannot_bypass_unverified_credential_delivery():
    admin, executor = Connection(ADMIN_ROWS), Connection(EXECUTOR_ROWS)
    with pytest.raises(gate.AuditRejected, match="AUDIT_EVIDENCE_REQUIRED"):
        gate.audit_for_credential_provisioning(admin, executor, *NAMES)
    queries = [item[0] for item in admin.cur.executed + executor.cur.executed]
    assert queries and all(query.startswith("SELECT ") for query in queries)


def test_known_audit_backend_must_disappear():
    executor = Connection([(0,)])
    gate.verify_audit_backend_closed(executor, 12345)
    assert executor.cur.executed == [
        ("SELECT count(*) FROM pg_stat_activity WHERE pid=%s", (12345,))
    ]


@pytest.mark.parametrize("pid,rows", [(12345, [(1,)]), (12345, [None]),
                                       (0, []), (True, []), (None, [])])
def test_live_or_unknown_audit_backend_is_rejected(pid, rows):
    with pytest.raises(gate.AuditRejected):
        gate.verify_audit_backend_closed(Connection(rows), pid)


@pytest.mark.parametrize("index", range(len(ADMIN_ROWS)))
def test_missing_admin_fact_is_rejected(index):
    rows = ADMIN_ROWS.copy()
    rows[index] = None
    with pytest.raises(gate.AuditRejected, match="AUDIT_EVIDENCE_REQUIRED"):
        gate.audit_snapshot_only(Connection(rows), Connection(EXECUTOR_ROWS), *NAMES, clock=lambda: 1)


@pytest.mark.parametrize("index", range(len(EXECUTOR_ROWS)))
def test_missing_executor_fact_is_rejected(index):
    rows = EXECUTOR_ROWS.copy()
    rows[index] = None
    with pytest.raises(gate.AuditRejected, match="AUDIT_EVIDENCE_REQUIRED"):
        gate.audit_snapshot_only(Connection(ADMIN_ROWS), Connection(rows), *NAMES, clock=lambda: 1)


def test_changed_server_and_stale_snapshot_are_rejected():
    rows = EXECUTOR_ROWS.copy()
    rows[0] = (*rows[0][:6], object())
    with pytest.raises(gate.AuditRejected):
        gate.audit_snapshot_only(Connection(ADMIN_ROWS), Connection(rows), *NAMES, clock=lambda: 1)
    times = iter((1, 11.1))
    with pytest.raises(gate.AuditRejected):
        gate.audit_snapshot_only(Connection(ADMIN_ROWS), Connection(EXECUTOR_ROWS), *NAMES, clock=lambda: next(times))


def test_wrong_names_cannot_authorize_ddl():
    with pytest.raises(gate.AuditRejected):
        gate.audit_snapshot_only(Connection([]), Connection([]), NAMES[0], NAMES[1], "postgres")


@pytest.mark.parametrize("index,wrong", [
    (0, ("off",)), (1, ("170000", "postgres", "postgres", "postgres", "172.17.0.2", 5432, START)),
    (3, ("pgaudit", "", "", "none", "off", "-1", "0")), (4, (1,)),
    (9, (0,)), (10, (["plpgsql", "pgaudit"],)), (11, (1,)),
    (12, ("postgres", True, True, True, True, True)), (13, (1,)),
    (14, (1,)), (15, (1,)), (16, (1,)),
])
def test_unsafe_concrete_admin_evidence_is_rejected(index, wrong):
    rows = ADMIN_ROWS.copy()
    rows[index] = wrong
    with pytest.raises(gate.AuditRejected):
        gate.audit_snapshot_only(Connection(rows), Connection(EXECUTOR_ROWS), *NAMES, clock=lambda: 1)


def test_failure_remains_under_optimized_python():
    script = """import sys; sys.path.insert(0, 'tests'); import check_audit_gate as g
try: g.audit_snapshot_only(None,None,'bad','bad','bad')
except g.AuditRejected: sys.exit(0)
sys.exit(1)
"""
    result = subprocess.run([sys.executable, "-O", "-c", script], capture_output=True, timeout=10)
    assert result.returncode == 0


def stand_rows():
    database, prep, test = NAMES
    admin = [("on",),
             ("180006", "postgres", "postgres", "postgres", "172.17.0.2", 5432, START),
             ("Test_User", True),
             *([(True, False, False, False, False, False), (0,), (0,), (True,)] * 2),
             (0,)]
    preparation = [("180006", database, prep, prep, "172.17.0.2", 5432, START),
                   (["alembic_version", "data_sources"],), ("0002_host_policy",),
                   (["plpgsql"],), (0,)]
    checking = [("180006", database, test, test, "172.17.0.2", 5432, START)]
    return admin, preparation, checking


def test_preprovisioned_inspection_uses_live_identities_and_read_only_queries():
    connections = [Connection(rows) for rows in stand_rows()]
    assert gate.inspect_preprovisioned_stand(*connections, *NAMES) is None
    assert all(query.startswith("SELECT ") for connection in connections
               for query, _ in connection.cur.executed)


@pytest.mark.parametrize("session,index,unsafe", [
    (0, 0, ("off",)), (0, 2, ("postgres", True)),
    (0, 3, (True, True, False, False, False, False)),
    (0, 4, (1,)), (0, 5, (1,)), (0, 6, (False,)),
    (0, 11, (1,)), (1, 1, (["alembic_version", "data_sources", "extra"],)),
    (1, 2, ("0001_data_sources",)), (1, 3, (["plpgsql", "other"],)),
    (1, 4, (1,)),
])
def test_preprovisioned_inspection_rejects_unsafe_stand(session, index, unsafe):
    rows = stand_rows()
    rows[session][index] = unsafe
    with pytest.raises(gate.AuditRejected):
        gate.inspect_preprovisioned_stand(*(Connection(values) for values in rows), *NAMES)


def test_preprovisioned_inspection_rejects_mismatched_server():
    rows = stand_rows()
    rows[2][0] = (*rows[2][0][:6], object())
    with pytest.raises(gate.AuditRejected):
        gate.inspect_preprovisioned_stand(*(Connection(values) for values in rows), *NAMES)
