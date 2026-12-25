"""Independent reviewer regressions: no external systems, network or migrations."""
import asyncio
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, Request
from sqlalchemy.dialects import postgresql

from dataflow_manager.api.routes import ApiProblem, problem_response
from dataflow_manager.execution.api import router
from dataflow_manager.execution.controller import ExecutionController
from dataflow_manager.execution.domain import ExecutionError, digest
from dataflow_manager.execution.repository import ExecutionRepository


class MemoryRun:
    def __init__(self, rid, state='IN_DOUBT', targets=None):
        self.rid=rid
        self.row=SimpleNamespace(state=state,metrics={})
        self.values=deepcopy(targets or [])

    def db(self,query):
        return query(SimpleNamespace(scalar=lambda sql,params:params["pid"]==10001))
    def get(self,*_,**__):return self.row
    def targets(self,*_):return deepcopy(self.values)
    def target_update(self,_run,node,values):
        next(t for t in self.values if t['node_id']==node).update(deepcopy(values))
    def event(self,*_,**__):pass
    def finish_nodes(self,*_,**__):pass
    def update(self,_run,**values):
        for k,v in values.items():setattr(self.row,k,v)
        return {'state':self.row.state}


def owner_for(rid,repo,spec):
    owner=object.__new__(ExecutionController)
    owner.owner=uuid4();owner.lock=asyncio.Lock();owner.lease=SimpleNamespace(check=lambda:None,pid=10001)
    owner.current=None;owner.root=Path('/tmp');owner.wake=asyncio.Event();owner.blocked=True
    async def db(method,*_,**__):
        if callable(method):return method(repo)
        if method=='active':
            if repo.row.state not in ('IN_DOUBT','COMMITTING','RECOVERY_REQUIRED'):return []
            return [{'id':str(rid),'state':repo.row.state,'cleanup_confirmed':True,'worker_pid':None,'worker_nonce':None}]
        if method=='read':return {'state':repo.row.state}
        if method=='specification':return spec
        if method=='targets':return repo.targets(rid)
        if method=='update':return repo.update(rid,**{k:v for k,v in __.items() if k!='write'})
        raise AssertionError(method)
    owner.db=db
    return owner


@pytest.mark.parametrize('known_state,connector', [('ACKNOWLEDGED','clickhouse'),('PUBLISHED','s3')])
def test_generic_operator_resolution_cannot_erase_confirmed_effects(known_state,connector):
    async def scenario():
        rid=uuid4();repo=MemoryRun(rid,targets=[
            {'node_id':'known','state':known_state,'rows_committed':None,'effects':{'acknowledged_rows':2}},
            {'node_id':'unknown','state':'IN_DOUBT','rows_committed':None,'effects':{}}])
        spec={'physical_plan':{'targets':[{'node_id':n,'binding':{'connector_id':connector}} for n in ('known','unknown')]}}
        owner=owner_for(rid,repo,spec)
        with pytest.raises(ExecutionError,match='invalid_request'):
            await owner.resolve(rid,str(rid),[{'node_id':n,'state':'ROLLED_BACK','rows_committed':None} for n in ('known','unknown')],True)
        with pytest.raises(ExecutionError,match='execution_conflict'):
            await owner.resolve(rid,str(rid),[{'node_id':n,'state':'NO_EFFECT','rows_committed':None} for n in ('known','unknown')],True)
        assert repo.values[0]['state']==known_state
    asyncio.run(scenario())


def test_restart_partial_effect_with_pending_upload_remains_blocked():
    async def scenario():
        rid=uuid4();repo=MemoryRun(rid,state='COMMITTING',targets=[{
            'node_id':'target','state':'PARTIAL_EFFECTS','rows_committed':None,
            'effects':{'pending_uploads':[{'key':'own/run/part','upload_id':'synthetic'}]}}])
        owner=owner_for(rid,repo,{'workspace_root_digest':digest('/tmp')})
        owner.blocked=False
        await owner.recover()
        assert repo.row.state=='IN_DOUBT'
        assert owner.blocked
        assert repo.values[0]['effects']['pending_uploads']
    asyncio.run(scenario())


def test_active_query_includes_remote_pending_for_terminal_runs():
    statements=[]
    class Session:
        def scalars(self,statement):statements.append(statement);return []
    repo=object.__new__(ExecutionRepository)
    repo.db=lambda operation:operation(Session())
    assert repo.active()==[]
    compiled=statements[0].compile(dialect=postgresql.dialect())
    assert 'execution_target_outcomes' in str(compiled)
    assert 'effects' in str(compiled)
    assert 'pending_uploads' in compiled.params.values()


def cleanup_application(clean, upload_id, monkeypatch):
    rid=uuid4();sid=uuid4();prefix='runs/'+str(rid)+'/target/'
    app=FastAPI();app.include_router(router)
    @app.exception_handler(ApiProblem)
    async def problem(_request:Request,error:ApiProblem):return problem_response(error.code,error.fields)
    lease_checks=[]
    owner=SimpleNamespace(lock=asyncio.Lock(),lease=SimpleNamespace(check=lambda:lease_checks.append(True)),current=None)
    async def db(method,*_,**__):
        if method=='read':return {'state':'IN_DOUBT','cleanup_confirmed':clean}
        if method=='specification':return {'physical_plan':{'targets':[{
            'node_id':'target','binding':{'connector_id':'s3','source_id':str(sid),'source_revision':'revision','path':[['prefix','runs/']]}}]}}
        if method=='targets':return [{'node_id':'target','effects':{'pending_uploads':[{'key':prefix+'part','upload_id':upload_id}]}}]
        raise AssertionError('No mutation expected: '+str(method))
    owner.db=db;app.state._dfm_execution=owner;app.state._dfm_db_resources=(None,None)
    # Any attempt to spawn a cleanup worker is a failed guard in these tests.
    from dataflow_manager.connectors import api as connectors_api
    class Runner:
        def __init__(self):self.run=AsyncMock(side_effect=AssertionError('unexpected network worker'))
        async def shutdown(self):pass
    monkeypatch.setattr(connectors_api,'ConnectorRunner',Runner)
    return app,rid,lease_checks


@pytest.mark.parametrize('clean,upload_id,expected',[(False,'known-id',503),(True,None,422)])
def test_cleanup_requires_local_reap_and_unknown_create_settlement(clean,upload_id,expected,monkeypatch):
    async def scenario():
        app,rid,checks=cleanup_application(clean,upload_id,monkeypatch)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as client:
            result=await client.post('/api/v1/execution/runs/'+str(rid)+'/object-cleanup',json={
                'run_confirmation':str(rid),'confirm_abort_owned_uploads':True})
        assert result.status_code==expected
        assert checks==[True]
    asyncio.run(scenario())


def test_known_partial_pending_remote_upload_blocks_after_local_cleanup(monkeypatch):
    async def scenario():
        rid=uuid4();repo=MemoryRun(rid,state='QUEUED',targets=[{
            'node_id':'target','state':'PARTIAL_EFFECTS','rows_transferred':10,'rows_committed':None,
            'effects':{'pending_uploads':[{'key':'own/run/part','upload_id':'synthetic'}]}}])
        repo.row.error_code=None
        spec={'definition':{'nodes':[]},'physical_plan':{'stages':[],'targets':[]}}
        owner=owner_for(rid,repo,spec);owner.blocked=False;owner.lease.pid=10001
        owner.payload=AsyncMock(return_value={})
        from dataflow_manager.execution import controller as module
        monkeypatch.setattr(module,'fence',lambda repo,*_:repo.row)
        class Runner:
            cleanup_confirmed=True
            def __init__(self,*_):self.calls=0
            async def run(self,*_):
                self.calls+=1
                if self.calls==1:return {'state':'READY','readiness':{'ready':True,'objects':{}},'cleanup_confirmed':True}
                repo.row.state='COMMITTING'
                return {'state':'PARTIAL','cleanup_confirmed':True,'metrics':{}}
        monkeypatch.setattr(module,'ExecutionRunner',Runner)
        await owner.perform(rid,'QUEUED')
        assert repo.row.cleanup_confirmed is True  # local reap succeeds
        assert repo.row.state=='IN_DOUBT'           # remote cleanup still pending
        assert owner.blocked
    asyncio.run(scenario())


def test_lost_canary_response_is_unknown_and_never_retried(monkeypatch):
    from dataflow_manager.connectors import runtime
    from dataflow_manager.connectors.sdk import ConnectorError
    calls=[]
    class Cursor:
        def execute(self,*_):return self
        def close(self):pass
    class Adapter:
        def _key(self,key):return key
        def _call(self,method,**_):calls.append(method);raise ConnectorError('connection_error')
        def close(self):pass
    monkeypatch.setattr(runtime,'open_connector',lambda *_:Adapter())
    outcome={'node_id':'target','state':'NOT_STARTED','rows_transferred':0,'rows_committed':None}
    target={'node_id':'target','mapping_node':'mapping','publication_strategy':'manifest_publication',
        'binding':{'format_version':2,'connector_id':'s3','path':[['prefix','safe/']],'format':'parquet','columns':[]}}
    control=SimpleNamespace(directory=Path('/tmp'),permission=lambda *_:None,send=lambda _:None,committing=True)
    with pytest.raises(ConnectorError,match='unknown_write_result'):
        runtime.load({},target,SimpleNamespace(cursor=lambda:Cursor()),{'limits':{},'schemas':{'mapping':[]}},
            {'run_id':str(uuid4())},control,outcome)
    assert outcome['state']=='IN_DOUBT'
    assert outcome['effects']['unknown'] is True
    assert calls==['put_object']


@pytest.mark.parametrize('native,value', [('timestamp[ms, tz=UTC]',123456),('timestamp[s, tz=UTC]',1000)])
def test_native_arrow_target_precision_checked_before_batch_construction(native,value):
    from datetime import datetime,timezone
    from dataflow_manager.execution.values import target_value
    column={'name':'at','data_type':'timestamp with time zone','native_type':native,'nullable':False}
    with pytest.raises(ExecutionError,match='conversion_error'):
        target_value(datetime(2026,1,1,0,0,0,value,tzinfo=timezone.utc),column)


@pytest.mark.parametrize('native,value', [('int8',128),('uint8',-1),('uint64',2**64)])
def test_native_arrow_target_integer_range_checked_before_batch_construction(native,value):
    from dataflow_manager.execution.values import target_value
    column={'name':'n','data_type':'numeric(38,0)','native_type':native,'nullable':False}
    with pytest.raises(ExecutionError,match='conversion_error'):target_value(value,column)


def test_declared_schema_cannot_override_trusted_native_metadata():
    from pydantic import ValidationError
    from dataflow_manager.connectors.api import DeclaredField
    with pytest.raises(ValidationError):
        DeclaredField.model_validate({'name':'at','data_type':'timestamp with time zone',
            'native_type':'timestamp[ms, tz=UTC]','nullable':False})


def test_explicit_sampling_retains_schema_warning_without_sample_values():
    import json
    from dataflow_manager.connectors.configuration import S3Config
    from dataflow_manager.connectors.metadata import s3_object
    from dataflow_manager.connectors.sdk import ConnectorError
    marker='SYNTHETIC_SAMPLE_VALUE_MUST_NOT_BE_RETAINED'
    calls=[]
    class Connector:
        config=S3Config(host='127.0.0.1',bucket='synthetic',prefixes=('safe/',))
        def sample(self,key):calls.append(key);return ('id,label\n1,'+marker+'\n').encode()
        def metadata(self,key):return {'key':key,'etag':'opaque','size':128}
    params={'name':'safe/data.csv','format':'csv','columns':None}
    with pytest.raises(ConnectorError):s3_object(uuid4(),Connector(),params)
    assert calls==[]
    result=s3_object(uuid4(),Connector(),{**params,'sample_data_read':True})
    assert calls==['safe/data.csv']
    assert result['native_metadata']['schema_origin']=='sample'
    assert result['native_metadata']['schema_warning']=='sampled_schema_may_not_describe_entire_dataset'
    assert marker not in json.dumps(result)
    assert [c['name'] for c in result['columns']]==['id','label']


def test_clickhouse_preview_stays_projection_only_without_pg_downstream_sql():
    from dataflow_manager.pipelines.compiler import sql_preview
    col={'id':'c1','name':'c`x','data_type':'integer','nullable':False,'has_default':False,'identity':'','generated':''}
    binding={'format_version':2,'connector_id':'clickhouse','source_id':str(uuid4()),'source_revision':'2026-01-01T00:00:00Z',
        'snapshot_id':str(uuid4()),'object_index':0,'dataset_id':'ds_'+'a'*64,'structure_digest':'b'*64,
        'path':[['database','db`x'],['table','t`x']],'name':'t`x','kind':'table','columns':[col],'unique_keys':[],'has_checks':False}
    graph={'format_version':1,'nodes':[{'id':'src','type':'Source','config':{'binding':binding,'columns':['c1']}},
        {'id':'select','type':'Select','config':{'fields':[{'attribute':'src:c1','name':'renamed'}]}}],
        'edges':[{'id':'edge','source':'src','source_port':'out','target':'select','target_port':'in'}]}
    preview=sql_preview(graph,{'structural_valid':True,'order':['src','select'],
        'schemas':{'src':[{**col,'id':'src:c1'}],'select':[{**col,'id':'src:c1','name':'renamed'}]}})
    assert len(preview['fragments'])==1
    assert preview['fragments'][0]['dialect']=='clickhouse'
    assert preview['fragments'][0]['sql']=='SELECT `c\\`x` FROM `db\\`x`.`t\\`x`'
    assert [o['node_id'] for o in preview['logical_operations']]==['select']


def test_unsupported_native_types_are_unknown_in_offline_comparison():
    from dataflow_manager.connectors.metadata import compare_datasets
    left={'name':'data.parquet','kind':'object','columns':[{'name':'value','data_type':'unsupported','native_type':'binary','nullable':True}]}
    right={'name':'data.parquet','kind':'object','columns':[{'name':'value','data_type':'unsupported','native_type':'struct<child: int64>','nullable':True}]}
    result=compare_datasets(left,right)
    assert result['status']=='unknown'
    assert 'columns.value.type' in result['unknown_properties']
    assert 'columns.native_type' in result['native_specific_properties']


def test_sample_inference_requires_explicit_read_and_hard_cap():
    from dataflow_manager.connectors.formats import infer_sample
    from dataflow_manager.connectors.sdk import ConnectorError
    with pytest.raises(ConnectorError,match='write_forbidden'):infer_sample(b'id\n1\n','csv')
    with pytest.raises(ConnectorError,match='resource_limit'):infer_sample(b'x'*65537,'csv',explicit_data_read=True)


def test_clickhouse_reader_requests_raw_strings_and_rejects_nested_nanosecond_precision():
    from dataflow_manager.connectors.clickhouse import ClickHouseConnector
    from dataflow_manager.connectors.type_mapping import clickhouse_type
    from dataflow_manager.connectors.sdk import ConnectorError
    connector=object.__new__(ClickHouseConnector);connector.config=SimpleNamespace(database='synthetic')
    requests=[]
    class Stream:
        def __enter__(self):return iter([[(b'\xff\x00',)]])
        def __exit__(self,*_):pass
    def query(sql,**kwargs):requests.append((sql,kwargs));return Stream()
    connector.client=SimpleNamespace(server_version='25.8.33.6',query_row_block_stream=query)
    connector.metadata=lambda _: {'kind':'table','columns':[{'name':'value','universal_type':clickhouse_type('String')}]}
    assert list(connector.read_batches('synthetic',('value',)))==[[(b'\xff\x00',)]]
    assert requests[0][1]['query_formats']=={'String':'bytes'}
    for native in ("DateTime64(9, 'UTC')", "Array(Tuple(value DateTime64(9, 'UTC')))"):
        requests.clear()
        connector.metadata=lambda _,native=native: {'kind':'table','columns':[{'name':'value','universal_type':clickhouse_type(native)}]}
        with pytest.raises(ConnectorError,match='unsupported_operation'):
            list(connector.read_batches('synthetic',('value',)))
        assert requests==[]


def test_runtime_rejects_missing_conditional_multipart_guarantee_before_result_files(tmp_path,monkeypatch):
    from dataflow_manager.connectors import runtime
    from dataflow_manager.connectors.sdk import ConnectorError
    calls=[]
    class Cursor:
        def execute(self,*_):return self
        def close(self):pass
    class Adapter:
        def _key(self,key):return key
        def _call(self,method,**kwargs):
            calls.append((method,kwargs['Key']))
            if len(calls)==2:raise ConnectorError('object_exists')
            return {}
        def put_new(self,key,path,operation,**kwargs):
            assert kwargs['multipart_threshold']==1
            assert Path(path).read_bytes()==b'v2'
            calls.append(('multipart_conditional_ignored',key))
            return {'key':key}  # endpoint ignored IfNoneMatch on completion
        def close(self):pass
    monkeypatch.setattr(runtime,'open_connector',lambda *_:Adapter())
    outcome={'node_id':'target','state':'NOT_STARTED','rows_transferred':0,'rows_committed':None}
    target={'node_id':'target','mapping_node':'mapping','publication_strategy':'manifest_publication',
        'binding':{'format_version':2,'connector_id':'s3','path':[['prefix','safe/']],'format':'parquet','columns':[]}}
    control=SimpleNamespace(directory=tmp_path,permission=lambda *_:None,send=lambda _:None,check=lambda:None,committing=True)
    with pytest.raises(ExecutionError,match='unsupported_profile'):
        runtime.load({},target,SimpleNamespace(cursor=lambda:Cursor()),{'limits':{},'schemas':{'mapping':[]}},
            {'run_id':str(uuid4())},control,outcome)
    assert len(calls)==3
    assert all(key.endswith('/_conditional_probe') for _,key in calls)
    assert outcome['state']=='PARTIAL_EFFECTS'
    assert outcome['effects']['published_objects']==[]
    assert list(tmp_path.iterdir())==[]


@pytest.mark.parametrize('bad_objects',[
    [{'key':'outside/file.parquet','etag':'opaque','size':1}],
    [{'key':'safe/other/file.parquet','etag':'opaque','size':1}],
    [{'key':'safe/chosen/part.parquet','etag':'opaque','size':1}]*2,
])
def test_manifest_rejects_outside_selected_prefix_and_duplicate_parts(bad_objects):
    import io,json
    from dataflow_manager.connectors.s3 import S3Connector
    from dataflow_manager.connectors.configuration import S3Config
    from dataflow_manager.connectors.sdk import ConnectorError
    connector=object.__new__(S3Connector)
    connector.config=S3Config(host='127.0.0.1',bucket='synthetic',prefixes=('safe/',))
    raw=json.dumps({'format_version':1,'state':'published','objects':bad_objects}).encode()
    connector.metadata=lambda _: {'etag':'manifest-etag','size':len(raw),'version_id':None}
    connector._call=lambda *_,**__: {'Body':io.BytesIO(raw)}
    with pytest.raises(ConnectorError):connector.manifest('safe/chosen/_manifest.json','safe/chosen/')


def test_manifest_part_identity_mismatch_fails_before_get(tmp_path):
    from dataflow_manager.connectors.s3 import S3Connector
    from dataflow_manager.connectors.configuration import S3Config
    from dataflow_manager.connectors.sdk import ConnectorError
    connector=object.__new__(S3Connector)
    connector.config=S3Config(host='127.0.0.1',bucket='synthetic',prefixes=('safe/',))
    connector.metadata=lambda _: {'etag':'new-etag','size':10,'version_id':'new-version'}
    def forbidden(*_,**__):raise AssertionError('Changed object body must not be read')
    connector._call=forbidden
    with pytest.raises(ConnectorError,match='schema_drift'):
        connector.download('safe/part.parquet',tmp_path/'file',expected={'etag':'old-etag','size':10,'version_id':'old-version'})
    assert not (tmp_path/'file').exists()


def test_manifest_publisher_rejects_output_larger_than_reader_cap_before_put(tmp_path):
    from dataflow_manager.connectors.s3 import S3Connector
    from dataflow_manager.connectors.configuration import S3Config
    from dataflow_manager.connectors.sdk import ConnectorError,Operation
    connector=object.__new__(S3Connector)
    connector.config=S3Config(host='127.0.0.1',bucket='synthetic',prefixes=('safe/',));connector.uploads=set()
    prefix='safe/'+('segment/'*117)+'run/'
    objects=[{'key':prefix+f'part-{i:05d}.parquet','etag':'"'+'a'*32+'"','version_id':None,'size':8388608} for i in range(250)]
    assert all(connector.config.allows(o['key']) for o in objects)
    connector.created={o['key']:None for o in objects}
    def forbidden(*_,**__):raise AssertionError('Oversized manifest must never be published')
    connector.put_new=forbidden
    with pytest.raises(ConnectorError,match='resource_limit'):
        connector.publish(prefix,objects,tmp_path/'manifest',Operation())
    assert not (tmp_path/'manifest').exists()
