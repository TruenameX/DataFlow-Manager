from contextlib import contextmanager

import pytest

from dataflow_manager.db.deployment_preflight import (
    DeploymentPreflightError, _REQUIRED_SETTINGS, preflight, verify_snapshot,
)


def environment():
    values = {"HOST": "127.0.0.1", "PORT": "62564", "NAME": "service_db", "USER": "runtime",
              "PASSWORD": "runtime-synthetic-secret", "POOL_SIZE": "2", "MAX_OVERFLOW": "1",
              "POOL_TIMEOUT": "5", "CONNECT_TIMEOUT": "3", "POOL_PRE_PING": "true",
              "POOL_RECYCLE": "1800", "ISOLATION_LEVEL": "READ COMMITTED"}
    return {**{"DFM_DB_" + key: value for key, value in values.items()},
            "DFM_AUDIT_DB_USER": "auditor", "DFM_AUDIT_DB_PASSWORD": "auditor-synthetic-secret"}


class Cursor:
    def __init__(self, changes=None):
        self.changes = changes or {}
        self.index = 0
        self.executed = []
        self.results = [None, ("service_db", "auditor"), list(_REQUIRED_SETTINGS.items()),
                        (0,), [], (0,), (1,)]
        for index, value in self.changes.items():
            self.results[index] = value

    def __enter__(self): return self
    def __exit__(self, *_): pass
    def execute(self, query, args=None):
        self.query = query
        self.args = args
        self.executed.append((query, args))
        self.index += 1
    def fetchone(self): return self.results[self.index - 1]
    def fetchall(self): return self.results[self.index - 1]


class Connection:
    def __init__(self, changes=None): self.value = Cursor(changes)
    def cursor(self): return self.value


def test_good_snapshot():
    connection = Connection()
    verify_snapshot(connection, database="service_db", runtime_user="runtime", auditor="auditor")
    queries = connection.value.executed
    assert queries[5][1] == ("service_db", "runtime", "auditor")
    assert "pg_catalog.pg_db_role_setting" in queries[5][0]
    for query, _ in queries[1:]:
        assert "pg_catalog." in query


@pytest.mark.parametrize("index,value", [
    (1, ("wrong", "auditor")),
    (2, [(name, "default" if name == "log_error_verbosity" else value)
         for name, value in _REQUIRED_SETTINGS.items()]),
    (2, list(_REQUIRED_SETTINGS.items())[:-1]),
    (3, (1,)), (4, [("pgaudit",)]), (5, (1,)), (6, (0,)),
])
def test_unsafe_or_incomplete_snapshot_rejected(index, value):
    with pytest.raises(DeploymentPreflightError, match="^DEPLOYMENT_PREFLIGHT_FAILED$"):
        verify_snapshot(Connection({index: value}), database="service_db", runtime_user="runtime", auditor="auditor")


def test_preflight_uses_explicit_auditor_and_does_not_expose_error():
    calls = []
    @contextmanager
    def connect(**kwargs):
        calls.append(kwargs)
        yield Connection()
    preflight(environment(), connect=connect)
    assert calls[0]["user"] == "auditor" and calls[0]["require_auth"] == "scram-sha-256"
    assert calls[0]["host"] == "127.0.0.1" and calls[0]["port"] == 62564

    def failed(**_kwargs):
        raise RuntimeError("auditor-synthetic-secret")
    with pytest.raises(DeploymentPreflightError) as error:
        preflight(environment(), connect=failed)
    assert str(error.value) == "DEPLOYMENT_PREFLIGHT_FAILED"
    assert error.value.__suppress_context__


def test_runtime_identity_and_ambient_pg_are_rejected_before_connect():
    for values in ({"DFM_AUDIT_DB_USER": "runtime"}, {"PGOPTIONS": "synthetic"}):
        env = environment() | values
        with pytest.raises(DeploymentPreflightError):
            preflight(env, connect=lambda **_: pytest.fail("unexpected connection"))


def test_auditor_secret_file_and_conflict(tmp_path):
    path = tmp_path / "audit"
    path.write_text("synthetic-audit-secret")
    path.chmod(0o600)
    env = environment()
    env.pop("DFM_AUDIT_DB_PASSWORD")
    env["DFM_AUDIT_DB_PASSWORD_FILE"] = str(path)
    seen = []
    @contextmanager
    def connect(**kwargs):
        seen.append(kwargs["password"])
        yield Connection()
    preflight(env, connect=connect)
    assert seen == ["synthetic-audit-secret"]
    env["DFM_AUDIT_DB_PASSWORD"] = "conflict"
    with pytest.raises(DeploymentPreflightError):
        preflight(env, connect=lambda **_: pytest.fail("unexpected connection"))
