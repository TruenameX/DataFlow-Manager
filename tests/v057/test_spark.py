from datetime import datetime, timedelta, timezone
from ipaddress import ip_address,ip_network
import hashlib
import json
from pathlib import Path
import runpy
import threading
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from dataflow_manager.execution.backends import distributed_plan,resource_block,LocalBackend
from dataflow_manager.execution.spark import SparkBackend,observe,identity,profiles
from dataflow_manager.execution.domain import ExecutionError
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget

ROOT=Path(__file__).resolve().parents[2]
gateway=runpy.run_path(str(ROOT/'gateway/service.py'))
Registry=gateway['Registry']
fixtures=runpy.run_path(str(ROOT/'tests/v05/test_planner.py'))
graph,edge=fixtures['graph'],fixtures['edge']
op='a'*32


def plan(g):
    return distributed_plan(dict(definition=g,logical_plan=None,id='v1'),{'cluster':'fixture'})


def test_local():
    assert LocalBackend(None).validate(dict(definition=graph(),logical_plan=None))['strategy']=='postgres'
    assert resource_block()=='infrastructure_acceptance_pending'
    assert resource_block({'threads':1})=='two_slots_required'
    assert resource_block({'memory_mb':1024,'rss_mb':2048})


def test_plan():
    g=graph()
    p=plan(g)
    assert p==plan(g)
    assert [s['op'] for s in p['plan']['steps']]==['Source','Mapping']
    assert 'Table' not in json.dumps(p['plan'])
    g['nodes'][0]['config']['binding']['name']='changed'
    assert plan(g)['fingerprint']!=p['fingerprint']


@pytest.mark.parametrize('bad',['Sort','Distinct'])
def test_unsupported(bad):
    g=graph()
    g['nodes'].append(dict(id='x',type=bad,config={} if bad=='Distinct' else {'fields':[dict(attribute='s:c1',direction='asc',nulls='last')]}))
    g['edges']=[edge('s','x'),edge('x','m'),edge('m','t')]
    with pytest.raises(ExecutionError):
        plan(g)


def test_join():
    from dataflow_manager.pipelines.validation import validate_definition
    g=graph()
    b=fixtures['binding']()
    b['source_id']='33333333-3333-4333-8333-333333333333'
    g['nodes'].insert(1,dict(id='r',type='Source',config=dict(binding=b,columns=['c1'])))
    g['nodes'].insert(2,dict(id='j',type='Join',config=dict(join_type='inner',condition=dict(
        kind='binary',op='=',left=dict(kind='attribute',input='left',id='s:c1'),
        right=dict(kind='attribute',input='right',id='r:c1')))))
    g['edges']=[edge('s','j','left'),edge('r','j','right'),edge('j','m'),edge('m','t')]
    attrs=validate_definition(g)['schemas']['j']
    for i,f in enumerate(g['nodes'][3]['config']['fields']):
        f['expression']['id']=attrs[i]['id']
    assert plan(g)['plan']['steps'][2]['args']==[0,0]
    g['nodes'][2]['config']['join_type']='left'
    with pytest.raises(ExecutionError):
        plan(g)


def test_registry(tmp_path):
    tmp_path.chmod(0o700)
    db=Registry(tmp_path)
    row=db.register(op,'b'*64,60)
    assert row==db.register(op,'b'*64,60)
    with pytest.raises(ValueError):
        db.register(op,'c'*64,60)
    with pytest.raises(ValueError):
        db.register(op,'b'*64,61)
    db.advance(op,0,'ACCEPTED')
    with pytest.raises(ValueError):
        db.advance(op,0,'ACCEPTED')
    db.advance(op,1,'RUNNING','app-01-2')
    db.db.close()
    db=Registry(tmp_path)
    assert db.expired(op)
    assert db.register(op,'b'*64,60)['application_id']=='app-01-2'
    assert db.cancel(op)['state']=='CANCEL_REQUESTED'
    with pytest.raises(ValueError):
        db.advance(op,3,'SUCCEEDED')
    assert db.advance(op,3,'CANCELLED')['revision']==4
    db.db.close()


def test_no_default(monkeypatch):
    monkeypatch.delenv('DATAFLOW_SPARK_PROFILES',raising=False)
    assert profiles()=={}
    with pytest.raises(ExecutionError):
        SparkBackend('missing',None)
    assert observe(dict(operation=op,state='UNKNOWN'),op)['executors'] is None
    assert observe(dict(operation=op,state='SUCCEEDED',delivery_cancelled=True),op)['delivery_cancelled'] is True


def certificate(tmp_path,label,authority=None):
    key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,label)])
    now=datetime.now(timezone.utc)
    cert=(x509.CertificateBuilder().subject_name(name).issuer_name(authority[0].subject if authority else name)
          .public_key(key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(hours=1))
          .add_extension(x509.BasicConstraints(ca=not authority,path_length=None),critical=True)
          .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address('127.0.0.1'))]),critical=False)
          .sign(authority[1] if authority else key,hashes.SHA256()))
    for suffix,data in (('.pem',cert.public_bytes(serialization.Encoding.PEM)),('.key',key.private_bytes(
        serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))):
        p=tmp_path/(label+suffix)
        p.write_bytes(data)
        p.chmod(0o600)
    return cert,key


def test_real_mtls(tmp_path,monkeypatch):
    # Loopback only. No Spark cluster or real user keys.
    import socket
    tmp_path.chmod(0o700)
    ca=certificate(tmp_path,'ca')
    certificate(tmp_path,'server',ca)
    client,_=certificate(tmp_path,'client',ca)
    certificate(tmp_path,'wrong')
    artifact=tmp_path/'synthetic'
    import zipfile
    with zipfile.ZipFile(artifact,'w') as jar:
        jar.writestr('META-INF/MANIFEST.MF','Main-Class: dfm.Application\nImplementation-Version: 0.5.7-dev.0\nDFM-Protocol: 1\nSpark-Version: 4.3.0\n')
        for name in ('Application','Transform'):
            jar.writestr('dfm/'+name+'.class',b'SYNTHETIC TEST ONLY')
    config=tmp_path/'config.toml'
    config.write_text(f'''[clusters.demo]
host="127.0.0.1"
port=8443
revision=1
artifact="{hashlib.sha256(artifact.read_bytes()).hexdigest()}"
ca="{tmp_path}/ca.pem"
certificate="{tmp_path}/client.pem"
key="{tmp_path}/client.key"
''')
    config.chmod(0o600)
    monkeypatch.setenv('DATAFLOW_SPARK_PROFILES',str(config))
    policy=NetworkPolicy((NetworkTarget('127.0.0.1',frozenset({8443}),(ip_network('127.0.0.1/32'),)),))
    backend=SparkBackend('demo',policy)
    registry=Registry(tmp_path)
    registry.register(op,'b'*64,60)
    with gateway['service'](('127.0.0.1',0),backend.identity(),registry,tmp_path/'server.pem',
            tmp_path/'server.key',tmp_path/'ca.pem',client.fingerprint(hashes.SHA256()).hex(),artifact) as server:
        connect=socket.create_connection
        def private(addr,timeout):
            assert addr==('127.0.0.1',8443)
            return connect(server.server_address,timeout)
        monkeypatch.setattr(socket,'create_connection',private)
        t=threading.Thread(target=server.serve_forever)
        t.start()
        try:
            assert backend.capabilities()['blocked']
            absent='d'*32
            assert backend.close_missing(absent,'e'*64)['cleanup']=='CONFIRMED'
            assert backend.close_missing(absent,'e'*64)['state']=='CANCELLED'
            with pytest.raises(ValueError):registry.register(absent,'e'*64,60)
            assert backend.close_missing(op,'b'*64)['cleanup']=='PENDING'
            status=backend.recover(op)
            assert status['state']=='REGISTERED' and status['revision']==0 and status['updated'] and status['freshness']=='current'
            assert backend.cancel(op)['state']=='CANCELLED'
            with pytest.raises(ExecutionError,match='resource_limit'):
                backend.submit(op,'b'*64)
            from dataflow_manager.execution.spark import ContractTransport
            from dataflow_manager.execution.domain import Limits,digest
            from dataflow_manager.execution.exchange import describe
            from dataflow_manager.execution.transfer import blocks
            storage=runpy.run_path(str(ROOT/'gateway/storage.py'))
            compile_steps=runpy.run_path(str(ROOT/'gateway/compiler.py'))['instructions']
            wire=ContractTransport(backend)
            key='c'*32
            pinned=distributed_plan(dict(id='1',definition=graph(),logical_plan=None),backend.identity())
            fp=pinned['fingerprint']
            with pytest.raises(ExecutionError):
                wire.register(key,pinned['plan'],fp)
            jobs=storage['Jobs'](storage['Spool'](registry,1024),compile_steps,backend.identity())
            server.contract_transport=jobs
            assert wire.register(key,pinned['plan'],fp)['state']=='REGISTERED'
            schema=pinned['plan']['steps'][0]['schema']
            values=[(42,'synthetic')]
            manifest=describe(values,schema,Limits(),key,fp)
            scratch=dict(bytes=128)
            wire.reserve(key,'scratch',scratch)
            wire.reserve(key,'in-0',manifest)
            data=next(blocks(values,schema,Limits()))[0]
            wire.put(key,'in-0',0,data)
            intent=digest([fp,[manifest],scratch])
            assert wire.submit(key,fp,intent)==wire.submit(key,fp,intent)
            assert wire.status(key)['state']=='ACCEPTED'
            registry.advance(key,1,'RUNNING','app-01-2')
            jobs.reserve(key,'out',manifest)
            jobs.store.put(key,'out',0,data)
            jobs.finish(key,2)
            assert wire.result(key,fp)==manifest and wire.get(key,'out',0)==data
            limit=registry.timers[key]
            registry.timers[key]=0
            with pytest.raises(ExecutionError):
                wire.get(key,'out',0)
            registry.timers[key]=limit
            wire.claim_delivery(key,fp,digest(manifest))
            with pytest.raises(ExecutionError):
                wire.get(key,'out',0)
            with pytest.raises(ExecutionError):
                wire.claim_delivery(key,fp,digest(manifest))
            jobs.store.clean(key)
            assert jobs.store.used()==0
            server.identity['protocol']=2
            with pytest.raises(ExecutionError):
                backend.capabilities()
            backend.c['ca']=str(tmp_path/'wrong.pem')
            with pytest.raises(ExecutionError,match='tls_error'):
                backend.capabilities()
        finally:
            server.shutdown()
            t.join()
            registry.db.close()


def test_wire():
    from dataflow_manager.execution.transfer import blocks,verify,encode
    from dataflow_manager.execution.domain import Limits,digest
    from io import BytesIO
    limits=Limits(batch_rows=1)
    schema=[['integer',False],['bigint',True],['boolean',True],['text',True]]
    rows=[(-2**31,2**63-1,None,'Я'),(2**31-1,None,False,'')]
    chunks=list(blocks(iter(rows),schema,limits))
    raw=b''.join(b for b,_ in chunks)
    manifest=dict(operation=op,fingerprint='f'*64,schema=digest(schema),rows=2,bytes=len(raw),
        blocks=[dict(number=i,size=len(b),rows=count,sha256=hashlib.sha256(b).hexdigest())
                for i,(b,count) in enumerate(chunks)])
    result=[]
    assert verify(BytesIO(raw),manifest,op,'f'*64,schema,limits,result.append)==2
    assert result==rows
    for values in (dict(blocks='',rows=0,bytes=0),dict(rows=True),dict(bytes=False)):
        with pytest.raises(ExecutionError):
            verify(BytesIO(b''),dict(manifest,**values),op,'f'*64,schema,limits,lambda r:None)
    for damaged in (raw[:-1],raw+b'1',raw+raw,b'0'+raw[1:]):
        with pytest.raises(ExecutionError):
            verify(BytesIO(damaged),manifest,op,'f'*64,schema,limits,lambda r:None)
    for value in (2**31,None,True):
        with pytest.raises(ExecutionError):
            encode((value,None,None,None),schema,128)


def test_gateway_instructions():
    compile_steps=runpy.run_path(str(ROOT/'gateway/compiler.py'))['instructions']
    steps=plan(graph())['plan']['steps']
    assert compile_steps(steps)[:4]==bytes([0,0,0,2])
    for key,value in [('sql','forbidden'),('parents',[1]),('args',[-1]),('op','UDF')]:
        with pytest.raises(ValueError):
            compile_steps([steps[0],dict(steps[1],**{key:value})])


def test_preview_does_not_submit(monkeypatch):
    import httpx,asyncio
    from unittest.mock import AsyncMock
    from uuid import uuid4
    from dataflow_manager.execution import spark
    app,controller=runpy.run_path(str(ROOT/'tests/v05/test_api.py'))['application']()
    app.state._dfm_check_policy=NetworkPolicy(())
    monkeypatch.setattr(spark,'profiles',lambda:dict(demo=dict(host='127.0.0.1',artifact='a'*64,revision=1)))
    frozen=dict(definition=graph(),id=str(uuid4()),logical_plan=None)
    controller.db=AsyncMock(return_value=frozen)
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as c:
            url='/api/v1/execution/backends/preview'
            body=dict(cluster='demo',pipeline_id=str(uuid4()),version=1)
            r=await c.post(url,json=body)
            assert r.status_code==200 and r.json()['blocked']=='infrastructure_acceptance_pending'
            assert 'sql' not in r.text and 'Table' not in r.text
            assert (await c.post(url,json=dict(body,endpoint='https://invalid'))).status_code>=400
            assert (await c.post('/api/v1/execution/preparations',json=body)).status_code>=400
            controller.prepare.assert_not_awaited()
    asyncio.run(scenario())


def test_index():
    from functools import partial
    index=partial(runpy.run_path(str(ROOT/'gateway/compiler.py'))['input_index'],
                  stage_bytes=32,batch_bytes=65536,batch_rows=100,row_bytes=1024)
    steps=plan(graph())['plan']['steps']
    b=dict(number=0,rows=1,size=18,sha256='a'*64)
    assert index(steps,{0:[b]})[-32:]==bytes.fromhex(b['sha256'])
    for bad in [dict(b,number=1),dict(b,size=8388609),dict(b,path='bad')]:
        with pytest.raises(ValueError):
            index(steps,{0:[bad]})
    for invalid in ({False:[b]},{0:''},{0:[b,dict(b,number=1)]}):
        with pytest.raises(ValueError):
            index(steps,invalid)


def test_filter_cast_count_local_reference():
    import duckdb
    from dataflow_manager.execution.planner import physical_plan,local_query,table
    from dataflow_manager.pipelines.compiler import _alias
    g=graph()
    s,m,t=g['nodes']
    for node in (m,t):
        for col in node['config']['binding']['columns']:
            col['data_type']='bigint'
    m['config']['fields'][0]['expression']['id']='a:all'
    m['config']['fields'][1]['expression']['id']='a:present'
    g['nodes']=[s,dict(id='f',type='Filter',config=dict(condition=dict(kind='binary',op='>=',
        left=dict(kind='attribute',id='s:c1'),right=dict(kind='literal',data_type='integer',value=0)))),
        dict(id='c',type='Cast',config=dict(fields=[dict(attribute='s:c1',to='bigint')])),
        dict(id='a',type='Aggregate',config=dict(group_by=['s:c1'],aggregates=[
            dict(id='all',name='n',function='count'),dict(id='present',name='k',attribute='s:c2',function='count')])),m,t]
    g['edges']=[edge(a,b) for a,b in zip('sfcam','fcamt')]
    stages=plan(g)['plan']['steps']
    assert stages[3]['args']==[[0],[-1,1]]
    assert runpy.run_path(str(ROOT/'gateway/compiler.py'))['instructions'](stages)
    local=physical_plan(g,strategy='local')
    with duckdb.connect(config={'enable_external_access':'false','threads':1}) as db:
        db.execute(f'CREATE TABLE "{table("s")}" ("{_alias("s:c1")}" INTEGER,"{_alias("s:c2")}" VARCHAR)')
        db.executemany(f'INSERT INTO "{table("s")}" VALUES (?,?)',[(-1,'x'),(0,None),(0,'y'),(2**31-1,None)])
        for k in 'fcam':
            sql,params=local_query(g,local,k)
            db.execute(f'CREATE TABLE "{table(k)}" AS '+sql,params)
        assert sorted(db.execute(f'SELECT * FROM "{table("m")}"').fetchall())==[(1,0),(2,1)]
