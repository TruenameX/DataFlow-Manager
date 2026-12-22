"""One isolated HDFS/PG session. No historical databases, registrations or credentials."""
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

@contextmanager
def hadoop(p,sources,base):
    pg,_=p.fixtures(p.ROOT)
    folder=base/'gateway'
    ca,crt,key=pg.write_tls(folder)
    crt.rename(folder/'cert.pem')
    token=uuid4().hex
    (folder/'password').write_text(token)
    gateway_source=sources['gateway'].replace('http.server.HTTPServer(', 'http.server.ThreadingHTTPServer(')
    gateway_source=gateway_source.replace('    def log_message', '    protocol_version = "HTTP/1.1"\n    def log_message')
    gateway_source=gateway_source.replace("        self.send_response(response.status)", """        if op != 'OPEN':
            return self.send(response.status,response.read(1048577))
        self.send_response(response.status)
        self.send_header('Connection','close')""")
    (folder/'gateway.py').write_text(gateway_source.replace('        params = {"user.name"', '''        if op == "OPEN":print("OPEN",parsed.path,flush=True)
        params = {"user.name"'''))
    docker,plan=p.docker,p.PLAN
    def create(role,*args):
        tag=plan['session']+'-'+role
        p.recovery.record(p.JOURNAL,role+'.pending',tag)
        cid=p.recovery.identifier(docker('create','--pull=never','--label','dfm.preview='+tag,'--label','dfm.v054='+plan['nonce'],
            '--cpus','2','--pids-limit','512',*args))
        p.recovery.record(p.JOURNAL,role,cid)
        fields=p.recovery.projection(dict(Id=None,Image=None,Config=dict(Labels=None),Mounts=None,
            HostConfig=dict(Privileged=None,PortBindings=None,NetworkMode=None)))
        info=json.loads(docker('inspect','--format',fields,cid))
        assert info['Image']==plan[role] and info['Config']['Labels']['dfm.preview']==tag
        assert not info['HostConfig']['PortBindings'] and not info['HostConfig']['Privileged']
        assert all(m['Type']!='volume' for m in info['Mounts'])
        docker('start',cid)
        return cid
    print('hadoop startup',flush=True)
    cid=create('hdfs','--memory','1500m','--network','none','--tmpfs','/data:rw,size=16m',
               '--entrypoint','/bin/bash',plan['images']['hdfs'],'-ec',sources['start'].replace('wait\n','touch /tmp/dfs-ready\nwait\n'))
    gateway=create('gateway','--memory','128m','--read-only','--cap-drop','ALL','--network','container:'+cid,
        '-v',str(folder)+':/fixture:ro',plan['images']['gateway'],'python','-B','/fixture/gateway.py')
    for _ in range(45):
        if docker('exec',cid,'bash','-ec','if test -f /tmp/dfs-ready; then echo ready; fi')=='ready':break
        time.sleep(1)
    else:raise RuntimeError('HDFS startup')
    print('hadoop ready',docker('inspect','--format','{{.State.Running}}',gateway),flush=True)
    assert docker('exec',cid,'bash','-ec','echo >/dev/tcp/127.0.0.1/9843 && echo yes')=='yes'

    relay=module('relay',sources['relay'])
    hcli=module('bridge',sources['relay_hdfs']).Docker(Path(plan['socket']),plan['endpoint'],base,guarded=True)
    def register(pid):
        with (p.JOURNAL/'relay_pids').open('a') as log:log.write(str(pid)+'\n')
    def opened():
        return [s.removeprefix('OPEN /webhdfs/v1/data/') for s in docker('logs',gateway).splitlines() if s.startswith('OPEN ')]
    with relay.listen(lambda sock:hcli.pg_stream(gateway,sock),register) as server:
        p.recovery.record(p.JOURNAL,'hdfs_port',dict(port=server.port))
        import ssl, socket
        with socket.create_connection(('127.0.0.1',server.port),timeout=10) as conn:
            with ssl.create_default_context(cafile=str(ca)).wrap_socket(conn,server_hostname='127.0.0.1') as tls:
                print('HTTPS',tls.version(),flush=True)
        yield server.port,ca,token,opened,cid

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
    with hadoop(p,sources,base) as (port,ca,token,opened,cid):
        cfg=dict(host='127.0.0.1',root='/data',port=port)
        h=SimpleNamespace(dir=base,pg18=stand,ports=[stand.port,port],key=Fernet.generate_key().decode(),ca=base/'trust.pem',
            profiles=[dict(backend='hdfs',username='files',**cfg)])
        h.ca.write_bytes(ca.read_bytes()+Path(stand.ca).read_bytes())
        os.environ['DATAFLOW_FILE_ROOTS']='{}'
        os.environ['DATAFLOW_REMOTE_PROFILES']=json.dumps(h.profiles)
        tools=module('tools',sources['tools'].split('    tables=fixture')[0]+"""
    return fixture('h055','reader055',[
        'CREATE TABLE etl.feed(id bigint NOT NULL, name text NOT NULL)',
        "INSERT INTO etl.feed VALUES(1,'one'),(2,'two')",
        'CREATE TABLE etl.result(id bigint NOT NULL, name text NOT NULL)'],'SELECT,INSERT','PG live')
"""+sources['tools'][sources['tools'].index('def edge('):])
        tables=tools.seed_sql(stand,h,factory)
        pipes=PipelineService(factory)
        service=ConnectionService(factory,CryptoService(h.key))
        sid=UUID(service.create_connection(dict(connector_id='hdfs',connector_config_version=1,name='HDFS live',description='',
            configuration=cfg,credentials=dict(username='files',password=token),authentication_method='password',read_enabled=True))['source_id'])
        class Done(Exception):pass
        def report(*args,**kwargs):
            if args and args[0]=='Synthetic preview':
                url=args[1]
                p.recovery.record(p.JOURNAL,'ready',dict(port=int(url.split(':')[-1])))
                scenario(p,h,sid,tools,tables,service,pipes,opened,cid,url)
                raise Done
        server.print=report
        try:await server.serve(h,False,{})
        except Done:pass
        finally:engine.dispose()

def scenario(p,h,sid,t,tables,service,pipes,opened,cid,url):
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
    ref=service.worker_snapshot(sid)
    def client():
        return open_connector(ref,dict(policy=[dict(host='127.0.0.1',ports=h.ports,cidrs=['127.0.0.1/32'])],
            fernet_key=h.key,ca_file=str(h.ca)))
    columns=[dict(name='id',data_type='bigint',nullable=False),dict(name='name',data_type='text',nullable=False)]
    def bind(snapshot):
        return pipes.run('binding',sid,UUID(snapshot),0)
    def dataset(folder,**args):
        with client() as remote:
            obj=file_object(ref,remote,dict(name=folder+'/',format='parquet',columns=columns,**args),'metadata')
        saved=service.publish_metadata(sid,ref['revision'],dict(format_version=2,server_version='hdfs',
            scope=['hdfs'],completeness='visible_only',objects=[obj],connector_id='hdfs'))
        return saved['id']
    def write(path,i,bad=False):
        file=h.dir/'data.parquet'
        schema=pa.schema([pa.field('id',pa.int64(),False),pa.field('name' if not bad else 'wrong',pa.string(),False)])
        pq.write_table(pa.Table.from_arrays([[i],[f'row{i}']],schema=schema),file)
        with client() as remote:remote.put(path,file,cancel=lambda:None)
    def rows():
        with h.pg18.connect('h055') as db:
            return db.execute('SELECT id,name FROM etl.result ORDER BY id').fetchall()
    def execute(title,left,right,first=False,change=None,negative=False):
        mode='create' if right['kind']=='files' else 'append'
        graph=dict(format_version=1,nodes=[t.source('input',left)],edges=[])
        t.append_target(graph,'input',right,{c['name']:t.attr('input:'+t.column(left,c['name'])) for c in right['columns']},mode=mode)
        draft=pipes.run('create',dict(name=title,definition=graph),write=True)
        pipes.run('save_version',UUID(draft['id']),draft['revision'],write=True)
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
        if title in ('added','modified','combined'):
            stage=next(s for s in ex(path+'/plan')['stages'] if s['id']=='input')
            choice=stage['file_plan']['selection']
            assert stage['file_plan']['path_pruning'] and choice['snapshot_id']==left['snapshot_id']
            assert choice['files']==len(left['file_spec']['hdfs_selection']['indices'])
            record(title+'_plan',choice)
        if row['state']=='READY':
            if change:change()
            ex(path+'/start',dict(idempotency_key=str(uuid4()),confirmed_targets=['target'],acknowledge_effects=True))
            row=wait('SUCCEEDED')
        reads=opened()[len(before):]
        record(title,dict(run=row['id'],state=row['state'],error=row['error_code'],cleanup=row['cleanup_confirmed'],reads=reads,
            targets=[x['state'] for x in ex(path+'/targets')]))
        assert row['state']==('FAILED' if negative else 'SUCCEEDED') and row['cleanup_confirmed']
        return reads
    print('start data',flush=True)
    with client() as remote:
        for folder in ('src','src/year=2026','src/year=2026/month=01','src/year=2026/month=02','bad'):
            print('mkdir',folder,flush=True)
            remote.mkdir(folder)
    path=lambda m:'src/year=2026/month=0'+str(m)+'/data.parquet'
    write(path(1),1)
    write(path(2),2)
    old=dataset('src',pattern='*.parquet')
    execute('legacy',bind(old),tables['result'],True)
    assert rows()==[(1,'row1'),(2,'row2')]
    execute('publish',tables['feed'],bind(dataset('dest',partition_columns=['id'])),True)
    print('dest success',flush=True)
    # Independent HDFS client: Hadoop CLI in this private NameNode namespace.
    import base64,re
    def hdfs(*args):
        return p.docker('exec',cid,'bash','-ec','export HADOOP_CONF_DIR=/tmp/conf HADOOP_HEAPSIZE_MAX=180; hdfs dfs "$@"','dfm',*args)
    files=[s.split()[-1] for s in hdfs('-ls','-R','/data/dest').splitlines() if s.startswith('-')]
    manifest,=[f for f in files if f.endswith('/_manifest.json')]
    payload=json.loads(hdfs('-cat',manifest))
    assert payload['state']=='published' and len(payload['objects'])==2
    verified=[]
    for obj in payload['objects']:
        key='/data/'+obj['path']
        assert key in files and re.fullmatch(r'/data/dest/[A-Za-z0-9._/-]+/id=[12]/part-[0-9]+[.]parquet',key)
        content=p.docker('exec',cid,'bash','-ec','set -o pipefail; export HADOOP_CONF_DIR=/tmp/conf HADOOP_HEAPSIZE_MAX=180; hdfs dfs -cat "$1" | base64','dfm',key)
        table=pq.ParquetFile(pa.BufferReader(base64.b64decode(content))).read()
        verified.extend((r['id'],r['name']) for r in table.to_pylist())
    assert sorted(verified)==[(1,'one'),(2,'two')]
    record('independent_hdfs',dict(manifest='published',rows=verified))
    with client() as remote:remote.mkdir('src/year=2026/month=03')
    write(path(3),3)
    extra='src/year=2026/month=02/extra.parquet'
    write(extra,4)
    current=dataset('src',pattern='*.parquet')
    def catalog(snapshot,**more):
        return call('connector-snapshots/partitions',dict(snapshot_id=snapshot,object_index=0,**more))['partitions']
    def selection(snapshot,ids):
        selected=call('connector-snapshots/partition-selection',dict(snapshot_id=snapshot,object_index=0,partition_ids=ids))
        return bind(selected['id'])
    baseline=opened()
    statuses={r['status']:r for r in catalog(current,compare_to=old)}
    assert set(statuses)=={'ADDED','MODIFIED','UNCHANGED'}
    assert opened()==baseline
    record('compare',{k:v['file_count'] for k,v in statuses.items()})
    expected=rows()
    for title,states,files,ids in [
        ('added',['ADDED'],[path(3)],[3]),
        ('modified',['MODIFIED'],[path(2),extra],[2,4]),
        ('combined',['ADDED','MODIFIED'],[path(2),extra,path(3)],[2,3,4])]:
        previous=opened()
        chosen=selection(current,[statuses[state]['id'] for state in states])
        assert previous==opened()
        reads=execute(title,chosen,tables['result'])
        assert sorted(reads)==sorted(files)
        expected.extend((i,'row'+str(i)) for i in ids)
        assert rows()==sorted(expected)
        record(title+'_target',rows())
    write('bad/wrong.parquet',8,True)
    broken=dataset('bad',pattern='*.parquet')
    chosen=selection(broken,[catalog(broken)[0]['id']])
    execute('bad_schema',chosen,tables['result'],negative=True)
    assert rows()==sorted(expected)
    def drift():
        record('drift_after_ready',True)
        hdfs('-touch','-m','/data/'+path(1))
    chosen=selection(current,[statuses['UNCHANGED']['id']])
    execute('drift',chosen,tables['result'],change=drift,negative=True)
    assert rows()==sorted(expected)
    record('negative_targets_unchanged',True)
    prior=opened()
    explicit=call('connections/'+str(sid)+'/metadata',dict(
        name=path(1),files=[path(1),path(2)],columns=columns,format='parquet'))
    assert 'id' in explicit,explicit.get('error_category')
    parts=catalog(explicit['id'])
    assert len(parts)==2 and all(r['selectable'] for r in parts)
    derived=selection(explicit['id'],[parts[1]['id']])
    assert len(derived['file_spec']['hdfs_selection']['indices'])==1 and opened()==prior
    record('explicit_catalog',dict(groups=len(parts),selected=1,opens=0))
