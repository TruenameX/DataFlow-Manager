"""One saved synthetic CSV -> Parquet pipeline. No historical test imports."""
from http.client import HTTPConnection
import hashlib
import json
import time
from urllib.parse import urlsplit
from uuid import UUID, uuid4


def pipeline(h, factory):
    from dataflow_manager.security.crypto import CryptoService
    from dataflow_manager.connectors.service import ConnectionService
    from dataflow_manager.connectors.session import open_connector
    from dataflow_manager.connectors.file_dataset import file_object
    from dataflow_manager.pipelines.service import PipelineService

    connections = ConnectionService(factory, CryptoService(h.key))
    pipelines = PipelineService(factory)
    source = connections.create_connection(dict(connector_id='local_fs', connector_config_version=1,
        name='FG04 local', description='Synthetic CSV', configuration=dict(root='demo'),
        credentials={}, authentication_method='none', read_enabled=True))
    sid = UUID(source['source_id'])
    columns = [dict(name='id', data_type='bigint',nullable=False), dict(name='name', data_type='text',nullable=True)]

    def bind(name, fmt, **options):
        ref = connections.worker_snapshot(sid)
        policy = [dict(host='127.0.0.1',ports=h.ports,cidrs=['127.0.0.1/32'])]
        with open_connector(ref,dict(policy=policy,fernet_key=h.key,ca_file=str(h.ca))) as storage:
            obj = file_object(ref,storage,dict(name=name,format=fmt,columns=columns,**options),'metadata')
        saved = connections.publish_metadata(sid,ref['revision'],dict(format_version=2,
            server_version='local_fs',scope=['local_fs'],completeness='visible_only',
            objects=[obj],connector_id='local_fs'))
        return pipelines.run('binding',sid,UUID(saved['id']),0)

    left = bind('input.csv','csv')
    right = bind('uat/','parquet',max_rows_per_file=2)
    ids = {c['name']:c['id'] for c in left['columns']}
    fields = [dict(target=c['id'],expression=dict(kind='attribute',id='input:'+ids[c['name']]))
              for c in right['columns']]
    nodes = [dict(id='input',type='Source',config=dict(binding=left,columns=list(ids.values()))),
             dict(id='mapping',type='Mapping',config=dict(binding=right,fields=fields)),
             dict(id='target',type='Target',config=dict(binding=right,mode='create',
                                                       conflict_keys=[],update_columns=[]))]
    edges = [dict(id=a+'_'+b+'_in',source=a,source_port='out',target=b,target_port='in')
             for a,b in [('input','mapping'),('mapping','target')]]
    draft = pipelines.run('create',dict(name='FG04 CSV to Parquet',
                         definition=dict(format_version=1,nodes=nodes,edges=edges)),write=True)
    pipelines.run('save_version',UUID(draft['id']),draft['revision'],write=True)
    return draft['id'], {k:right[k] for k in ('source_id','snapshot_id','object_index')}


def execute(url, pid, grant, record):
    port = urlsplit(url).port
    assert url==f'http://127.0.0.1:{port}' and 1024<=port<=65535 and port!=5432
    record('api',dict(port=port,pipeline=pid,version=1))
    def call(path, body=None):
        client = HTTPConnection('127.0.0.1',port,timeout=12)
        try:
            client.request('GET' if body is None else 'POST','/api/v1/execution/'+path,
                body=None if body is None else json.dumps(body),
                headers={'Origin':url,'Content-Type':'application/json'})
            response = client.getresponse()
            assert 200<=response.status<300, response.status
            return json.loads(response.read(1048576))
        finally:
            client.close()

    assert not call('capabilities')['admission_blocked']
    call('permissions',dict(**grant,modes=['create'],confirm_destination=True))
    prepared = call('preparations',dict(pipeline_id=pid,version=1,
                    limits=dict(deadline_seconds=120,disk_mb=256)))
    rid = str(UUID(prepared['id']))
    path = 'runs/'+rid
    def wait(state):
        end = time.monotonic()+125
        while time.monotonic()<end:
            row = call(path)
            assert row['pipeline_id']==pid and row['version_number']==1
            if row['state']==state:
                return row
            if row['state'] in {'FAILED','PARTIAL','CANCELLED','IN_DOUBT','SUCCEEDED'}:
                record('failure',dict(state=row['state'],code=row['error_code']))
                raise RuntimeError('unexpected terminal state')
            time.sleep(.25)
        raise TimeoutError
    wait('READY')
    record('ready',dict(run=rid,mode='create',target='target'))
    call(path+'/start',dict(idempotency_key=str(uuid4()),confirmed_targets=['target'],
                            acknowledge_effects=True))
    row = wait('SUCCEEDED')
    target, = call(path+'/targets')
    record('execution',dict(run=rid,state=row['state'],cleanup=row['cleanup_confirmed'],
           target=target['state'],rows=target['rows_transferred'],read=row['metrics'].get('rows_read')))
    assert target['state']=='PUBLISHED' and target['rows_transferred']==3 and row['cleanup_confirmed']


def read_target(root):
    # Runs in the launcher after API shutdown. No DataFlow reader or API metrics.
    import duckdb
    folder = root/'uat'
    assert folder.resolve(strict=True)==folder
    files = sorted(folder.rglob('*.parquet'))
    manifest, = folder.rglob('_manifest.json')
    assert len(files)==2
    assert all(p.resolve(strict=True)==p and p.is_file() for p in [manifest,*files])
    payload = json.loads(manifest.read_bytes())
    assert payload['state']=='published' and payload['format_version']==1
    assert sorted(x['path'] for x in payload['objects'])==[p.relative_to(root).as_posix() for p in files]
    with duckdb.connect(':memory:',config={'autoload_known_extensions':'false',
            'autoinstall_known_extensions':'false','threads':'1'}) as db:
        cursor = db.execute('select * from read_parquet(?) order by id',[[str(p) for p in files]])
        assert [x[0] for x in cursor.description]==['id','name']
        rows = cursor.fetchall()
        assert rows==[(1,'alpha'),(2,'beta'),(3,'gamma')]
    return dict(status='PASS',reader='DuckDB '+duckdb.__version__,rows=rows,
                hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [manifest,*files]})
