"""One isolated Iceberg/PG session. No historical databases, registrations or credentials."""
import os,sys,time,json
from http.client import HTTPConnection
from types import ModuleType,SimpleNamespace
from pathlib import Path
from uuid import UUID,uuid4
from contextlib import contextmanager

def module(name,source):
    m=ModuleType(name)
    exec(compile(source,name,'exec'),vars(m))
    return m

async def serve(p,sources,stand,base,smoke,server):
    from alembic import command
    from alembic.config import Config
    from cryptography.fernet import Fernet
    from dataflow_manager.db.config import load_database_config
    from dataflow_manager.db.session import _create_intermediate_resources
    from dataflow_manager.security.crypto import CryptoService
    from dataflow_manager.connectors.service import ConnectionService
    from dataflow_manager.pipelines.service import PipelineService
    server.PYTHON=Path(sys.executable)
    engine,factory=_create_intermediate_resources(load_database_config(stand.env()))
    with engine.begin() as conn:
        cfg=Config(str(p.RUNTIME/'alembic.ini'))
        cfg.attributes['connection']=conn
        command.upgrade(cfg,'0010_storage')
    root=base/'lake'
    root.mkdir(mode=0o700)
    fixture=module('fixture',sources['fixture']).create(root)
    if fixture:
        h=SimpleNamespace(dir=base,pg18=stand,ports=[stand.port],key=Fernet.generate_key().decode(),ca=Path(stand.ca),profiles=[])
        os.environ['DATAFLOW_FILE_ROOTS']=json.dumps({'lake':dict(path=str(root),identity=[root.stat().st_dev,root.stat().st_ino])})
        os.environ['DATAFLOW_REMOTE_PROFILES']=json.dumps(h.profiles)
        tools=module('tools',sources['tools'].split('    tables=fixture')[0]+"""
    return fixture('l056','reader055',[
        'CREATE TABLE etl.feed(id bigint, name text)',
        "INSERT INTO etl.feed VALUES(1,'one'),(2,'two')",
        'CREATE TABLE etl.result(id bigint, name text)'],'SELECT,INSERT','PG live')
"""+sources['tools'][sources['tools'].index('def edge('):])
        tables=tools.seed_sql(stand,h,factory)
        pipes=PipelineService(factory)
        service=ConnectionService(factory,CryptoService(h.key))
        sid=UUID(service.create_connection(dict(connector_id='local_fs',connector_config_version=1,name='Local Iceberg',description='',
            configuration=dict(root='lake'),credentials={},authentication_method='none',read_enabled=True))['source_id'])
        class Done(Exception):pass
        def report(*args,**kwargs):
            if args and args[0]=='Synthetic preview':
                url=args[1]
                p.recovery.record(p.JOURNAL,'ready',dict(port=int(url.split(':')[-1])))
                scenario(p,h,sid,tools,tables,service,pipes,root,fixture,url)
                raise Done
        server.print=report
        try:await server.serve(h,False,{})
        except Done:pass
        finally:engine.dispose()

def scenario(p,h,sid,t,tables,service,pipes,root,fixture,url):
    import pyarrow as pa
    import pyarrow.parquet as pq
    from dataflow_manager.connectors.file_dataset import file_object
    from dataflow_manager.connectors.session import open_connector
    port=int(url.split(':')[-1])
    assert url==f'http://127.0.0.1:{port}' and port!=5432
    def record(k,v):
        p.recovery.record(p.JOURNAL,k,v)
        print(k,v,flush=True)
    def call(path,body=None,expect=None):
        assert time.time()<p.PLAN['wall']
        con=HTTPConnection('127.0.0.1',port,timeout=20)
        try:
            con.request('GET' if body is None else 'POST','/api/v1/'+path,None if body is None else json.dumps(body),
                    {'Origin':url,'Content-Type':'application/json'})
            response=con.getresponse()
            data=json.loads(response.read())
            if expect:
                assert data['error']['code']==expect,(response.status,data.get('error',{}).get('code'))
            else:assert 200<=response.status<300,(response.status,data.get('error',{}).get('code'))
            return data
        finally:con.close()
    def ex(path,*args):return call('execution/'+path,*args)
    def opened():
        path=h.dir/'parquet.log'
        return path.read_text().splitlines() if path.exists() else []
    def bind(snapshot):
        return pipes.run('binding',sid,UUID(snapshot),0)
    def rows():
        with h.pg18.connect('l056') as db:
            return db.execute('SELECT id,name FROM etl.result ORDER BY id').fetchall()
    def execute(title,left,right,first=False,change=None,negative=False,repeat=False):
        mode='create' if right['kind']=='files' else 'append'
        graph=dict(format_version=1,nodes=[t.source('input',left)],edges=[])
        parent='input'
        if title=='middle':
            parent='filtered'
            graph['nodes'].append(dict(id=parent,type='Filter',config=dict(
                condition=t.binary('>',t.attr('input:'+t.column(left,'id')),t.literal(1)))))
            graph['edges'].append(t.edge('input',parent))
        t.append_target(graph,parent,right,{c['name']:t.attr('input:'+t.column(left,'label' if c['name']=='name' and left['columns'][1]['name']=='label' else c['name'])) for c in right['columns']},mode=mode)
        if not repeat:
            draft=pipes.run('create',dict(name=title,definition=graph),write=True)
            history[title]=draft
            pipes.run('save_version',UUID(draft['id']),draft['revision'],write=True)
        else:draft=history['historical']
        assert call('pipelines/'+draft['id']+'/versions/1')['definition']['nodes'][0]['config']['binding']['snapshot_id']==left['snapshot_id']
        request=dict(pipeline_id=draft['id'],version=1,limits=dict(deadline_seconds=120,disk_mb=256))
        if first:
            ex('preparations',request,'target_forbidden')
            record('denied_'+title,True)
            ex('permissions',dict(**{k:right[k] for k in ('source_id','snapshot_id','object_index')},modes=[mode],confirm_destination=True))
        before=opened()
        path='runs/'+ex('preparations',request)['id']
        def wait(state):
            end=time.monotonic()+120
            while time.monotonic()<end:
                row=ex(path)
                if row['state']==state or row['state'] in ('SUCCEEDED','FAILED','PARTIAL','CANCELLED','IN_DOUBT'):return row
                time.sleep(.5)
            raise TimeoutError
        row=wait('READY')
        if not negative:
            stage=next(s for s in ex(path+'/plan')['stages'] if s['id']=='input')
            assert stage['file_plan']['iceberg']['snapshot']==left['file_spec']['lakehouse_spec']['snapshot']
        if row['state']=='READY':
            if change:change()
            ex(path+'/start',dict(idempotency_key=str(uuid4()),confirmed_targets=['target'],acknowledge_effects=True))
            row=wait('SUCCEEDED')
        reads=opened()[len(before):]
        record(title,dict(pipeline=draft['id'],version=1,filter=title=='middle',run=row['id'],state=row['state'],error=row['error_code'],cleanup=row['cleanup_confirmed'],reads=reads,
            targets=[x['state'] for x in ex(path+'/targets')]))
        assert row['state']==('FAILED' if negative else 'SUCCEEDED') and row['cleanup_confirmed']
        return reads
    from datetime import datetime,timezone
    import subprocess
    history={}
    endpoint='connections/'+str(sid)+'/lakehouse'
    def lake(action,**args):
        data=call(endpoint,dict(action=action,**args))
        assert data.get('status')!='failed',(action,data.get('error_category'))
        return data
    saved=lake('register',metadata=fixture['path'],name='sales',namespace='demo')
    reg=saved['id']
    assert call(endpoint)['tables'][0]['id']==reg
    utc=datetime.fromtimestamp(fixture['time']/1000,timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
    old=lake('inspect',registration=reg,utc=utc)
    assert old['pin']['snapshot']==fixture['old']
    choices={}
    for key in ('current','old','middle'):
        selection=dict(registration=reg,snapshot=fixture[key])
        v=lake('inspect',**selection)
        assert v['pin']['snapshot']==fixture[key]
        pin=lake('save',**selection,plan_hash=v['pin']['plan_hash'])
        choices[key]=bind(pin['id'])
    assert not opened()
    record('catalog',dict(utc=utc,snapshots=len(old['snapshots']),expected=fixture['active'],metadata_opens=0))
    preview=lake('preview',registration=reg,snapshot=fixture['middle'],plan_hash=choices['middle']['file_spec']['lakehouse_spec']['plan_hash'])
    assert sorted(preview['rows'],key=lambda x:x['id'])==[dict(id='1',label='one',extra=None),dict(id='2',label='two',extra=None),dict(id='3',label='three',extra='new')]
    record('evolution',dict(preview=True,field_id=True))
    frontend=p.ROOT/'frontend'
    print('browser',flush=True)
    env=dict(PATH='/usr/local/bin:/usr/bin:/bin',HOME=str(h.dir),TMPDIR=str(h.dir),PLAYWRIGHT_BROWSERS_PATH=str(frontend/'.browsers'))
    browser=subprocess.run([frontend/'node_modules/.bin/node','scripts/lake-browser.mjs',url,str(sid),fixture['old'],utc[:-1]],
        cwd=frontend,env=env,capture_output=True,timeout=180)
    if browser.returncode:
        print([x[:120] for x in browser.stderr.decode().splitlines() if 'Error:' in x or 'waiting for' in x or 'lake-browser.mjs:' in x][:5],flush=True)
    assert browser.returncode==0
    record('browser',json.loads(browser.stdout))
    target=tables['result']
    expect=[]
    for title,key,batch in [('current','current',[(4,'four')]),('historical','old',[(1,'one'),(2,'two')]),
                            ('repeat','old',[(1,'one'),(2,'two')]),('middle','middle',[(2,'two'),(3,'three')])]:
        reads=execute(title,choices[key],target,first=title=='current',repeat=title=='repeat')
        assert sorted(reads)==fixture['active'][fixture[key]]
        expect.extend(batch)
        assert rows()==sorted(expect)
        record(title+'_target',rows())
    file_target=call('connections/'+str(sid)+'/metadata',dict(name='dest/',format='parquet',columns=[
        dict(name='id',data_type='bigint',nullable=True),dict(name='name',data_type='text',nullable=True)]))
    assert 'id' in file_target,file_target.get('error_category')
    reads=execute('publish',choices['old'],bind(file_target['id']),first=True)
    assert sorted(reads)==fixture['active'][fixture['old']]
    files=list((root/'dest').rglob('*.parquet'))
    assert len(files)==1 and list((root/'dest').rglob('*.json'))
    independent=pq.ParquetFile(files[0]).read().to_pylist()
    assert independent==[dict(id=1,name='one'),dict(id=2,name='two')]
    record('file_target',independent)
    import fastavro
    raw=json.loads((root/fixture['path']).read_bytes())
    snap=next(s for s in raw['snapshots'] if str(s['snapshot-id'])==fixture['current'])
    folder=root/'demo/sales/metadata'
    with (folder/Path(snap['manifest-list']).name).open('rb') as stream:
        r=fastavro.reader(stream)
        entries=list(r)
        entries[0]['content']=1
        with (folder/'delete.avro').open('wb') as out:
            fastavro.writer(out,r.writer_schema,entries,metadata={k:v for k,v in r.metadata.items() if not k.startswith('avro.')})
    snap['manifest-list']=(folder/'delete.avro').as_uri()
    (folder/'delete.metadata.json').write_text(json.dumps(raw))
    result=call(endpoint,dict(action='register',name='bad',namespace='demo',metadata='demo/sales/metadata/delete.metadata.json'))
    assert result.get('error_category')=='unsupported_operation',result.get('error_category')
    record('deletes_denied',True)
    current=next(root.rglob(fixture['active'][fixture['current']][0]))
    def drift():
        record('drift_after_ready',True)
        os.utime(current,None)
    assert not execute('drift',choices['current'],target,change=drift,negative=True)
    historical=next(root.rglob(fixture['active'][fixture['old']][0]))
    historical.unlink()
    assert not execute('missing',choices['old'],target,negative=True)
    assert rows()==sorted(expect)
    record('negative_targets_unchanged',True)
