"""Offline check endpoint contract, using a fake at the service boundary."""
import logging
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from dataflow_manager.api import routes
from dataflow_manager.main import app
from dataflow_manager.services.sources import ServiceError


class Engine:
    def dispose(self): pass


@pytest.fixture
def client(monkeypatch):
    import dataflow_manager.main as main
    monkeypatch.setattr(main, "_initialize_database", lambda: (Engine(), object()))
    with TestClient(app, base_url="http://127.0.0.1") as value:
        yield value


def test_check_success_and_failed_use_closed_response(client, monkeypatch):
    result = {"status": "success"}
    calls = []
    class FakeService:
        def __init__(self, *_): pass
        async def check(self, identifier):
            calls.append(identifier)
            return dict(result)
    monkeypatch.setattr(routes, "ConnectionCheckService", FakeService)
    identifier = uuid4()
    response = client.post(f"/api/v1/sources/{identifier}/check")
    assert response.status_code == 200 and response.json() == {"status": "success"}
    result.update(status="failed", error_category="dns_error")
    response = client.post(f"/api/v1/sources/{identifier}/check")
    assert response.status_code == 200 and response.json() == {"status": "failed", "error_category": "dns_error"}
    assert calls == [identifier, identifier]


def test_invalid_envelopes_do_not_invoke_service(client, monkeypatch):
    class Forbidden:
        def __init__(self, *_): pytest.fail("service called on invalid request")
    monkeypatch.setattr(routes, "ConnectionCheckService", Forbidden)
    path = f"/api/v1/sources/{uuid4()}/check"
    assert client.post(path, json={}).status_code == 422
    assert client.post(path + "?secret=synthetic").status_code == 422
    assert client.post("/api/v1/sources/not-a-uuid/check").status_code == 422


@pytest.mark.parametrize("code,status", [("source_not_found", 404), ("operation_unavailable", 503),
                                         ("internal_error", 500)])
def test_service_errors_are_safe(client, monkeypatch, caplog, code, status):
    marker = "synthetic-private-marker"
    class FakeService:
        def __init__(self, *_): pass
        async def check(self, _):
            try: raise RuntimeError(marker)
            except RuntimeError: raise ServiceError(code)
    monkeypatch.setattr(routes, "ConnectionCheckService", FakeService)
    caplog.set_level(logging.ERROR)
    response = client.post(f"/api/v1/sources/{uuid4()}/check")
    assert response.status_code == status and response.json()["error"]["code"] == code
    assert marker not in response.text + caplog.text


def test_openapi_and_health(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert "post" in paths["/api/v1/sources/{source_id}/check"]
    assert client.get("/health").json() == {"status": "ok"}


def test_lifespan_policy_is_snapshot(monkeypatch, tmp_path):
    import dataflow_manager.main as main
    policy = tmp_path / "network.toml"
    policy.write_text('version=1\n[[targets]]\nhost="db.example"\nports=[5432]\ncidrs=["10.0.0.0/8"]\n')
    monkeypatch.setenv("DATAFLOW_NETWORK_POLICY", str(policy))
    monkeypatch.setenv("DATAFLOW_SOURCE_CA", str(tmp_path / "ca.pem"))
    monkeypatch.setattr(main, "_initialize_database", lambda: (Engine(), object()))
    with TestClient(app, base_url="http://127.0.0.1"):
        snapshot = app.state._dfm_check_policy
        assert snapshot.entries[0].host == "db.example"
        assert app.state._dfm_check_ca == str(tmp_path / "ca.pem")
        policy.write_text("invalid")
        assert app.state._dfm_check_policy is snapshot
    assert app.state._dfm_check_policy is None and app.state._dfm_check_supervisor is None
