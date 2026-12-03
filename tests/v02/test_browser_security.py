import pytest
from fastapi.testclient import TestClient
from dataflow_manager.main import app
from dataflow_manager.api import frontend as serving


@pytest.fixture
def client():
    # No lifespan or real database is needed for the browser boundary.
    return TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.mark.parametrize("host", ["attacker.example", "127.0.0.1.attacker.example", "localhost.attacker", "127.1", "0.0.0.0", "127.0.0.1@attacker.example", "localhost:", "LOCALHOST", "localhost/path"])
def test_rebinding_host_rejected(client, host):
    assert client.get('/health', headers={'Host':host}).status_code == 403


@pytest.mark.parametrize('origin', ['https://evil.example', 'null', 'http://localhost:8000', 'http://127.0.0.1:5173', 'http://127.0.0.1:8000/path', 'https://127.0.0.1:8000'])
def test_cross_origin_writes_rejected_before_service(client, origin):
    response = client.post('/api/v1/sources', headers={'Origin': origin}, json={})
    assert response.status_code == 403
    assert 'access-control-allow-origin' not in response.headers


def test_cross_site_even_without_origin_rejected(client):
    assert client.post('/api/v1/sources/x/check', headers={'Sec-Fetch-Site':'cross-site'}).status_code == 403


def test_native_and_same_origin_keep_contract(client):
    assert client.get('/health').json() == {'status':'ok'}
    assert client.get('/health', headers={'Origin':'http://127.0.0.1:8000','Sec-Fetch-Site':'same-origin'}).status_code == 200
    assert client.post('/api/v1/sources', content='name=x', headers={'Content-Type':'text/plain'}).status_code == 415
    assert client.post('/api/v1/sources/x/check').status_code == 422


def test_headers(client):
    response = client.get('/health')
    assert "script-src 'self'" in response.headers['content-security-policy']
    assert "frame-ancestors 'none'" in response.headers['content-security-policy']
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert response.headers['referrer-policy'] == 'no-referrer'


def test_spa_fallback_keeps_api_and_assets(client, tmp_path, monkeypatch):
    (tmp_path/'index.html').write_text('<html>console</html>')
    monkeypatch.setattr(serving, 'frontend_root', lambda:tmp_path)
    for path in ('/', '/sources', '/sources/new', '/settings'):
        assert client.get(path).text == '<html>console</html>'
    for path in ('/api/unknown', '/health/no', '/assets/missing.js', '/unknown', '/openapi.json/missing'):
        response = client.get(path)
        assert response.status_code == 404
        assert response.headers['content-type'].startswith('application/json')
    assert client.get('/health').json() == {'status':'ok'}
    assert 'paths' in client.get('/openapi.json').json()
