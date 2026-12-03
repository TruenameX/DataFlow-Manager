"""Metadata boundary tests supplement real HTTP/DB acceptance, not replace it."""
from uuid import uuid4
from fastapi.testclient import TestClient
from dataflow_manager.main import app

client=TestClient(app,base_url='http://127.0.0.1')
source=str(uuid4())


def test_new_mutations_keep_same_origin_and_content_type_guards():
    path=f'/api/v1/sources/{source}/metadata/collections'
    for headers in [{'Origin':'https://foreign.invalid'}, {'Sec-Fetch-Site':'cross-site'}]:
        response=client.post(path,json={'schemas':['public']},headers=headers)
        assert response.status_code==403
        assert 'foreign.invalid' not in response.text
    response=client.post(path,content='{"schemas":["public"]}',headers={'Content-Type':'text/plain'})
    assert response.status_code==415


def test_bad_collection_input_never_echoes_secrets():
    marker='secret-synthetic-private-marker'
    for body in [{'schemas':[]},{'schemas':['public','public']},{'schemas':['\x00']},
                 {'schemas':[marker*100]},{'schemas':['public'],'password':marker}]:
        response=client.post(f'/api/v1/sources/{source}/metadata/collections',json=body)
        assert response.status_code==422
        assert marker not in response.text
        assert set(response.json())=={'error'}


def test_bad_comparison_export_search_are_safe():
    marker='secret-synthetic-private-marker'
    response=client.post('/api/v1/metadata/compare',json={'left':marker,'right':marker})
    assert response.status_code==422 and marker not in response.text
    response=client.post(f'/api/v1/metadata/snapshots/{source}/export',json={'format':marker})
    assert response.status_code==422 and marker not in response.text
    for path in ['/api/v1/metadata/search?search=',f'/api/v1/metadata/search?search=a&offset={marker}',
                 f'/api/v1/metadata/snapshots/{source}/objects?limit={marker}',f'/api/v1/metadata/snapshots/{source}/objects?limit=99999']:
        response=client.get(path)
        assert response.status_code==422 and marker not in response.text


def test_new_spa_route_does_not_capture_api_or_missing_assets():
    assert client.get('/metadata').status_code==200
    assert client.get('/api/v1/metadata/no-such-route').status_code==404
    assert client.get('/metadata/no-such-route').status_code==404
