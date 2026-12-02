"""Fresh live-fixture certificates work without rewriting retained PG14 files."""
from datetime import datetime, timezone
import importlib
import ipaddress
from pathlib import Path
import sys

from cryptography import x509


def test_fresh_tls_fixture_and_harness_imports(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1]))
    # Both direct harnesses reuse the concurrent TLS helper. Importing either
    # first must leave the other fully initialized, without provisioning I/O.
    base = importlib.import_module('e2e_pg18_pg14')
    backup = importlib.import_module('backup_restore_live')
    fixture = importlib.import_module('e2e_concurrent_snapshot')
    assert callable(base.run) and callable(backup.main)
    directory = tmp_path / 'fresh_tls'
    ca_path, cert_path, key_path = fixture.write_ephemeral_tls(directory)
    ca = x509.load_pem_x509_certificate(ca_path.read_bytes())
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    cert.verify_directly_issued_by(ca)
    now = datetime.now(timezone.utc)
    assert cert.not_valid_before_utc <= now < cert.not_valid_after_utc
    assert cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress) == [ipaddress.ip_address('127.0.0.1')]
    assert directory.stat().st_mode & 0o077 == 0
    assert all(path.stat().st_mode & 0o077 == 0 for path in (ca_path, cert_path, key_path))


def _readiness_fixture(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1]))
    base = importlib.import_module('e2e_pg18_pg14')
    target = tmp_path / 'owned'
    (target / 'data').mkdir(parents=True)
    (target / 'data/postmaster.pid').write_text('12345\n')
    monkeypatch.setattr(base, 'TARGET', target)
    from types import SimpleNamespace
    process = SimpleNamespace(pid=12345, poll=lambda: None)
    return base, process


def test_readiness_waits_past_tcp_listen_until_postgres_accepts(tmp_path, monkeypatch):
    from types import SimpleNamespace
    base, process = _readiness_fixture(tmp_path, monkeypatch)
    states = iter([1, 2, 0])  # Starting up, no response, then accepting startup.
    observations = []
    def probe(args, **kwargs):
        observations.append(args)
        return SimpleNamespace(returncode=next(states))
    monkeypatch.setattr(base.subprocess, 'run', probe)
    monkeypatch.setattr(base.time, 'sleep', lambda _: None)
    base.wait_target_ready(process, '127.0.0.1', 12346)
    assert len(observations) == 3
    assert all('/usr/local/bin/pg_isready' == args[0] and '12346' in args for args in observations)


def test_readiness_fails_closed_for_dead_process_and_invalid_probe(tmp_path, monkeypatch):
    import pytest
    from types import SimpleNamespace
    base, process = _readiness_fixture(tmp_path, monkeypatch)
    process.poll = lambda: 1
    with pytest.raises(RuntimeError, match='TARGET_EXIT'):
        base.wait_target_ready(process, '127.0.0.1', 12346)
    process.poll = lambda: None
    monkeypatch.setattr(base.subprocess, 'run', lambda *a, **k: SimpleNamespace(returncode=3))
    with pytest.raises(RuntimeError, match='TARGET_READINESS_PROBE'):
        base.wait_target_ready(process, '127.0.0.1', 12346)


def test_readiness_times_out_without_acceptance(tmp_path, monkeypatch):
    import pytest
    from types import SimpleNamespace
    base, process = _readiness_fixture(tmp_path, monkeypatch)
    times = iter([0, 0, 11])
    monkeypatch.setattr(base.time, 'monotonic', lambda: next(times))
    monkeypatch.setattr(base.time, 'sleep', lambda _: None)
    monkeypatch.setattr(base.subprocess, 'run', lambda *a, **k: SimpleNamespace(returncode=1))
    with pytest.raises(RuntimeError, match='TARGET_START_TIMEOUT'):
        base.wait_target_ready(process, '127.0.0.1', 12346)
