import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet

from dataflow_manager.security import check_worker
from dataflow_manager.security.crypto import CryptoError, CryptoErrorCode
from dataflow_manager.security.network_policy import DnsResolutionError, NetworkPolicyDenied, PinnedDestination
from dataflow_manager.security.check_supervisor import SupervisorDeadline, SupervisorUnavailable
from dataflow_manager.services import connection_check as module
from dataflow_manager.services.sources import ServiceError

TEST_KEY = Fernet.generate_key().decode("ascii")

class Session:
    def __init__(self, events): self.events = events
    def begin(self): self.events.append("begin")
    def rollback(self): self.events.append("rollback")
    def close(self): self.events.append("close")


class Admission:
    def __init__(self, events, result):
        self.events, self.result = events, result
        self.deadline = asyncio.get_running_loop().time() + 5
    async def __aenter__(self): return self
    async def __aexit__(self, *_): self.events.append("admission-close")
    async def run(self, value):
        self.events.append("worker")
        payload = json.loads(value)
        assert payload["token"] == "synthetic-token"
        assert payload["fernet_key"] == TEST_KEY
        assert payload["host"] == "db.example"
        return self.result


class Supervisor:
    def __init__(self, events, result=b'{"status":"success"}'):
        self.events, self.result = events, result
    def admit(self):
        assert self.events[-1] == "close"
        self.events.append("admit")
        return Admission(self.events, self.result)


def source():
    return SimpleNamespace(host="db.example", port=5432, database_name="db", username="user",
                           password_encrypted="synthetic-token")


def install_repo(monkeypatch, result):
    class Repo:
        def __init__(self, _): pass
        def get(self, _): return result
    import dataflow_manager.services.sources as sources
    monkeypatch.setattr(sources, "SourceRepository", Repo)


def policy():
    from ipaddress import ip_network
    from dataflow_manager.security.network_policy import NetworkPolicy, NetworkTarget
    return NetworkPolicy((NetworkTarget("db.example", frozenset({5432}), (ip_network("10.0.0.0/8"),)),))


def test_check_closes_uow_before_admission_and_worker(monkeypatch):
    events = []
    install_repo(monkeypatch, source())
    service = module.ConnectionCheckService(lambda: Session(events), TEST_KEY, policy(), "/ca", Supervisor(events))
    assert asyncio.run(service.check(uuid4())) == {"status": "success"}
    assert events == ["begin", "rollback", "close", "admit", "worker", "admission-close"]


def test_missing_source_precedes_crypto_or_unavailable_policy(monkeypatch):
    events = []
    install_repo(monkeypatch, None)
    service = module.ConnectionCheckService(lambda: Session(events), None, None, None, None)
    with pytest.raises(ServiceError) as error:
        asyncio.run(service.check(uuid4()))
    assert error.value.code == "source_not_found"
    assert events == ["begin", "rollback", "close"]


def test_worker_crypto_error_is_safe_operation_error(monkeypatch):
    events = []
    install_repo(monkeypatch, source())
    service = module.ConnectionCheckService(lambda: Session(events), TEST_KEY, policy(), "/ca",
                                            Supervisor(events, b'{"operation_error":"internal_error"}'))
    with pytest.raises(ServiceError) as error:
        asyncio.run(service.check(uuid4()))
    assert error.value.code == "internal_error"
    assert "worker" in events and events[-1] == "admission-close"


def test_missing_policy_is_unavailable_before_decrypt(monkeypatch):
    events = []
    install_repo(monkeypatch, source())
    service = module.ConnectionCheckService(lambda: Session(events), TEST_KEY, None, "/ca", Supervisor(events))
    with pytest.raises(ServiceError) as error:
        asyncio.run(service.check(uuid4()))
    assert error.value.code == "operation_unavailable" and events == ["begin", "rollback", "close"]


def test_corrupt_oversized_token_fails_before_child(monkeypatch):
    events = []
    saved = source()
    saved.password_encrypted = "x" * 30_000_000
    install_repo(monkeypatch, saved)
    service = module.ConnectionCheckService(lambda: Session(events), TEST_KEY, policy(), "/ca", Supervisor(events))
    with pytest.raises(ServiceError) as error:
        asyncio.run(service.check(uuid4()))
    assert error.value.code == "internal_error"
    assert events == ["begin", "rollback", "close"]


@pytest.mark.parametrize("mode", ["admission", "deadline"])
def test_supervisor_outcomes_are_projected_safely(monkeypatch, mode):
    events = []
    install_repo(monkeypatch, source())
    class TimeoutAdmission(Admission):
        async def run(self, _): raise SupervisorDeadline()
    class LimitedSupervisor(Supervisor):
        def admit(self):
            self.events.append("admit")
            if mode == "admission": raise SupervisorUnavailable()
            return TimeoutAdmission(events, b"")
    service = module.ConnectionCheckService(lambda: Session(events), TEST_KEY, policy(), "/ca", LimitedSupervisor(events))
    if mode == "admission":
        with pytest.raises(ServiceError) as error:
            asyncio.run(service.check(uuid4()))
        assert error.value.code == "operation_unavailable" and "worker" not in events
    else:
        assert asyncio.run(service.check(uuid4())) == {"status": "failed", "error_category": "timeout"}
        assert events[-1] == "admission-close"


def test_large_policy_sends_only_selected_entry(monkeypatch):
    from ipaddress import ip_network
    from dataflow_manager.security.network_policy import NetworkPolicy, NetworkTarget
    entries = [NetworkTarget(f"host{i}.test", frozenset({5432}), (ip_network("10.0.0.0/8"),)) for i in range(255)]
    entries.append(NetworkTarget("db.example", frozenset({5432}),
                                 tuple(ip_network(f"10.{i}.0.0/16") for i in range(256))))
    events = []
    install_repo(monkeypatch, source())
    class LargeAdmission(Admission):
        async def run(self, value):
            assert len(value) < 65536
            payload = json.loads(value)
            assert len(payload["policy"]) == 1 and payload["policy"][0]["host"] == "db.example"
            return b'{"status":"success"}'
    class LargeSupervisor(Supervisor):
        def admit(self):
            events.append("admit")
            return LargeAdmission(events, b"")
    service = module.ConnectionCheckService(lambda: Session(events), TEST_KEY, NetworkPolicy(tuple(entries)),
                                            "/ca", LargeSupervisor(events))
    assert asyncio.run(service.check(uuid4())) == {"status": "success"}


def test_hung_crypto_is_killed_in_real_child(monkeypatch):
    from dataflow_manager.security.check_supervisor import CheckSupervisor
    events = []
    install_repo(monkeypatch, source())
    original_spawn = asyncio.create_subprocess_exec
    children = []
    program = (
        "import time; import dataflow_manager.security.check_worker as w; "
        "w.CryptoService=type('SlowCrypto',(),{'__init__':lambda self,key:None,"
        "'decrypt':lambda self,token:time.sleep(30)}); w.main()"
    )
    async def spawn(*_args, **kwargs):
        child = await original_spawn(__import__("sys").executable, "-B", "-c", program, **kwargs)
        children.append(child)
        return child
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    async def exercise():
        supervisor = CheckSupervisor(budget=1.2, cleanup_reserve=0.4)
        service = module.ConnectionCheckService(lambda: Session(events), TEST_KEY, policy(), "/ca", supervisor)
        started = asyncio.get_running_loop().time()
        result = await service.check(uuid4())
        elapsed = asyncio.get_running_loop().time() - started
        assert result == {"status": "failed", "error_category": "timeout"}
        assert elapsed < 1.2 and len(children) == 1 and children[0].returncode is not None
        await supervisor.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize("result", [b'{"status":"success","secret":"synthetic"}', b"broken",
                                    b'{"status":"failed","error_category":"invented"}'])
def test_worker_result_not_on_closed_catalog_is_internal_error(monkeypatch, result):
    events = []
    install_repo(monkeypatch, source())
    service = module.ConnectionCheckService(lambda: Session(events), TEST_KEY, policy(), "/ca", Supervisor(events, result))
    with pytest.raises(ServiceError) as error:
        asyncio.run(service.check(uuid4()))
    assert error.value.code == "internal_error"
    assert "synthetic" not in str(error.value)


def worker_payload():
    from cryptography.fernet import Fernet
    key = Fernet.generate_key()
    return {"host": "db.example", "port": 5432, "database": "db", "username": "user",
            "token": Fernet(key).encrypt(b"synthetic-password").decode("ascii"),
            "fernet_key": key.decode("ascii"), "ca_file": "/ca", "policy": [
                {"host": "db.example", "ports": [5432], "cidrs": ["10.0.0.0/8"]}]}


def test_worker_connects_only_policy_result_and_returns_no_secret(monkeypatch):
    destination = PinnedDestination("db.example", "10.1.2.3", 5432)
    monkeypatch.setattr(check_worker, "resolve_destination", lambda *_args: destination)
    calls = []
    monkeypatch.setattr(check_worker, "connect_checked", lambda item, **kwargs: calls.append((item, kwargs)))
    result = check_worker._execute(worker_payload())
    assert calls[0][0] is destination and calls[0][1]["password"] == "synthetic-password"
    assert result == {"status": "success"}
    assert "synthetic" not in repr(result)


def test_worker_crypto_error_has_no_network_or_secret(monkeypatch):
    payload = worker_payload()
    payload["token"] = "synthetic-corrupt-token"
    monkeypatch.setattr(check_worker, "resolve_destination", lambda *_a: pytest.fail("unexpected DNS"))
    monkeypatch.setattr(check_worker, "connect_checked", lambda *_a, **_kw: pytest.fail("unexpected connection"))
    result = check_worker._execute(payload)
    assert result == {"operation_error": "internal_error"}
    assert "synthetic" not in repr(result)


def test_worker_unlisted_host_is_rejected_before_dns(monkeypatch):
    payload = worker_payload()
    payload["policy"] = []
    monkeypatch.setattr(check_worker, "connect_checked", lambda *_a, **_kw: pytest.fail("unexpected connection"))
    assert check_worker._execute(payload) == {"status": "failed", "error_category": "network_policy_denied"}


@pytest.mark.parametrize("exception,category", [(NetworkPolicyDenied, "network_policy_denied"),
                                               (DnsResolutionError, "dns_error")])
def test_worker_rejection_never_invokes_connector(monkeypatch, exception, category):
    def reject(*_args): raise exception()
    monkeypatch.setattr(check_worker, "resolve_destination", reject)
    monkeypatch.setattr(check_worker, "connect_checked", lambda *_a, **_kw: pytest.fail("unexpected connection"))
    assert check_worker._execute(worker_payload()) == {"status": "failed", "error_category": category}
