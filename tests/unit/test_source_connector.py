from types import SimpleNamespace

import psycopg
import pytest

from dataflow_manager.security import source_connector as subject
from dataflow_manager.security.check_errors import CheckCategory, TargetFailure
from dataflow_manager.security.network_policy import PinnedDestination


@pytest.fixture
def setup(monkeypatch, tmp_path):
    for key in tuple(subject.os.environ):
        if key.startswith("PG"):
            monkeypatch.delenv(key)
    monkeypatch.setattr(subject, "check_libpq_capability", lambda: SimpleNamespace(version=180006))
    ca = tmp_path / "ca.pem"
    ca.write_text("synthetic ca")
    return PinnedDestination("db.example", "127.0.0.1", 5432), str(ca)


def test_fixed_parameters_and_exactly_one_close(setup, monkeypatch):
    destination, ca = setup
    calls = []

    class Connection:
        def close(self):
            calls.append("close")

    def connect(**kwargs):
        calls.append(kwargs)
        return Connection()

    monkeypatch.setattr(subject.psycopg, "connect", connect)
    subject.connect_checked(destination, database="db", username="user", password="secret", ca_file=ca)
    assert len(calls) == 2 and calls[1] == "close"
    assert calls[0] == {"host": "db.example", "hostaddr": "127.0.0.1", "port": 5432,
                        "dbname": "db", "user": "user", "password": "secret",
                        "sslmode": "verify-full", "sslrootcert": ca,
                        "sslcertmode": "disable", "gssencmode": "disable",
                        "require_auth": "scram-sha-256", "passfile": subject.os.devnull,
                        "autocommit": True}


@pytest.mark.parametrize("field,value", [("host", "db.example,other"), ("hostaddr", "example.com"),
                                          ("port", 0), ("port", True)])
def test_bad_pinned_destination_rejected_before_connect(setup, monkeypatch, field, value):
    destination, ca = setup
    fields = {"host": destination.host, "hostaddr": destination.hostaddr, "port": destination.port}
    fields[field] = value
    monkeypatch.setattr(subject.psycopg, "connect", lambda **_: pytest.fail("unexpected connect"))
    with pytest.raises(subject.ConnectorUnavailable):
        subject.connect_checked(PinnedDestination(**fields), database="db", username="user", password="secret", ca_file=ca)


def test_environment_and_uri_rejected_before_connect(setup, monkeypatch):
    destination, ca = setup
    monkeypatch.setattr(subject.psycopg, "connect", lambda **_: pytest.fail("unexpected connect"))
    monkeypatch.setenv("PGHOST", "synthetic-secret")
    with pytest.raises(subject.ConnectorUnavailable) as caught:
        subject.connect_checked(destination, database="db", username="user", password="secret", ca_file=ca)
    assert "synthetic-secret" not in str(caught.value)
    monkeypatch.delenv("PGHOST")
    with pytest.raises(subject.ConnectorUnavailable):
        subject.connect_checked(destination, database="postgresql://attacker/db", username="user", password="secret", ca_file=ca)


def test_driver_error_and_cleanup_are_safe(setup, monkeypatch):
    destination, ca = setup
    def bad_connect(**kwargs):
        raise psycopg.OperationalError("secret DSN SQL")
    monkeypatch.setattr(subject.psycopg, "connect", bad_connect)
    with pytest.raises(TargetFailure) as caught:
        subject.connect_checked(destination, database="db", username="user", password="secret", ca_file=ca)
    assert caught.value.category is CheckCategory.UNKNOWN_ERROR
    assert "secret" not in str(caught.value)

    class BadClose:
        def close(self):
            raise RuntimeError("secret SQL")
    monkeypatch.setattr(subject.psycopg, "connect", lambda **kwargs: BadClose())
    with pytest.raises(subject.ConnectorCleanupError) as caught:
        subject.connect_checked(destination, database="db", username="user", password="secret", ca_file=ca)
    assert "secret" not in str(caught.value)


def test_unsupported_client_and_missing_ca_prevent_connect(setup, monkeypatch):
    destination, ca = setup
    monkeypatch.setattr(subject.psycopg, "connect", lambda **_: pytest.fail("unexpected connect"))
    monkeypatch.setattr(subject, "check_libpq_capability", lambda: SimpleNamespace(version=170000))
    with pytest.raises(subject.ConnectorUnavailable):
        subject.connect_checked(destination, database="db", username="user", password="secret", ca_file=ca)
    with pytest.raises(subject.ConnectorUnavailable):
        subject.connect_checked(destination, database="db", username="user", password="secret", ca_file=ca + ".missing")
