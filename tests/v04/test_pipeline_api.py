"""HTTP boundary tests; real PostgreSQL integration is recorded separately."""
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from dataflow_manager.main import app
from dataflow_manager.pipelines import api
from dataflow_manager.services.sources import ServiceError

client=TestClient(app,base_url='http://127.0.0.1')
ID=str(uuid4())


def test_registry_is_bounded_and_contains_all_components():
    value=client.get('/api/v1/pipelines/registry')
    assert value.status_code==200
    assert {v['type'] for v in value.json()}=={'Source','Filter','Select','Transform','Cast','Constant','Join','Union','Aggregate','Sort','Distinct','Mapping','Target'}
    assert all(v['config_schema']['additionalProperties'] is False for v in value.json())


@pytest.mark.parametrize('body',[{'name':'x','password':'private-marker'}, {'name':123},
    {'name':'x','definition':[]}, {'name':'x','layout':False}])
def test_bad_body_never_echoes_input(body):
    response=client.post('/api/v1/pipelines',json=body)
    assert response.status_code==422
    assert 'private-marker' not in response.text


@pytest.mark.parametrize('data',['{"name":"a","name":"private-marker"}','{"name":NaN}','[', '\ud800'])
def test_duplicate_keys_non_json_numbers_and_encoding_are_rejected(data):
    response=client.post('/api/v1/pipelines',content=data.encode('utf-8','surrogatepass'),headers={'Content-Type':'application/json'})
    assert response.status_code==400
    assert 'private-marker' not in response.text


def test_large_body_media_and_local_browser_guards():
    assert client.post('/api/v1/pipelines',content=b'x'*(2*1024*1024+1),headers={'Content-Type':'application/json'}).status_code==413
    assert client.post('/api/v1/pipelines',content='{"name":"a"}',headers={'Content-Type':'text/plain'}).status_code==415
    assert client.post('/api/v1/pipelines',json={'name':'a'},headers={'Origin':'https://foreign.invalid'}).status_code==403
    assert client.post('/api/v1/pipelines',json={'name':'a'},headers={'Sec-Fetch-Site':'cross-site'}).status_code==403


@pytest.mark.parametrize('method,path,body',[
    ('patch',f'/api/v1/pipelines/{ID}',{'expected_revision':True}),
    ('patch',f'/api/v1/pipelines/{ID}',{'expected_revision':1,'name':None}),
    ('delete',f'/api/v1/pipelines/{ID}?expected_revision=1&expected_revision=2',None),
    ('delete',f'/api/v1/pipelines/{ID}',None),
    ('get',f'/api/v1/pipelines/{ID}/versions/0',None),
    ('get','/api/v1/pipelines?limit=101',None),
    ('get',f'/api/v1/pipelines/{ID}/export?format=sql',None),
    ('post','/api/v1/pipelines/bindings',{'source_id':'private-marker','snapshot_id':ID,'object_index':0}),
])
def test_query_revision_and_identifiers_are_strict(method,path,body):
    response=client.request(method,path,**({'json':body} if body is not None else {}))
    assert response.status_code==422
    assert 'private-marker' not in response.text


def test_fixed_conflict_and_no_execution_routes(monkeypatch):
    class Fake:
        def run(self,*args,**kwargs):
            raise ServiceError('pipeline_conflict')
    monkeypatch.setattr(api,'service',lambda request:Fake())
    response=client.patch(f'/api/v1/pipelines/{ID}',json={'expected_revision':1,'name':'next'})
    assert response.status_code==409
    assert response.json()['error']['code']=='pipeline_conflict'
    assert client.post(f'/api/v1/pipelines/{ID}/execute',json={}).status_code in (404,405)
    assert client.post(f'/api/v1/pipelines/{ID}/run',json={}).status_code in (404,405)


def test_import_requires_unique_explicit_remaps():
    ref={'node_id':'n','source_id':ID,'snapshot_id':ID,'object_index':0}
    response=client.post('/api/v1/pipelines/import',json={'name':'x','bindings':[ref,ref]})
    assert response.status_code==422
