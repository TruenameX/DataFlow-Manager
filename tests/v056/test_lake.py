"""Private synthetic writer. No network or database service."""
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest

from dataflow_manager.connectors import iceberg as lake
from dataflow_manager.connectors.iceberg_io import guard_block, LocalFileIO
from dataflow_manager.connectors.local_fs import LocalStorage
from dataflow_manager.connectors.sdk import ConnectorError
from dataflow_manager.connectors.runtime import inspect
from dataflow_manager.connectors.file_dataset import validate_spec


def test_absent(monkeypatch):
    monkeypatch.setitem(sys.modules,'pyiceberg',None)
    with pytest.raises(ConnectorError,match='driver_unavailable'):
        lake.driver()


def test_expansion():
    with pytest.raises(ConnectorError,match='resource_limit'):
        guard_block({'type':'array','items':'null'}, b'\x80\x80\x10\0', 1, [1024])


@pytest.mark.parametrize('bad',['../a','file:///elsewhere/a','s3://bucket/data/a','https://server','file://other/root',
    'file:///root/t/data/%2e%2e/x.parquet','file:///root/t/data/../x.parquet','file:///root/t/data/.env'])
def test_boundary(bad):
    io=LocalFileIO(SimpleNamespace(root_path='/root'),'t/metadata/a.metadata.json')
    with pytest.raises(ConnectorError):io.relative(bad,'data')


@pytest.fixture(scope='module')
def table(tmp_path_factory):
    pytest.importorskip('pyiceberg')
    tmp=tmp_path_factory.mktemp('lake')
    mp=pytest.MonkeyPatch()
    mp.chdir(tmp)
    mp.setenv('HOME',str(tmp))
    mp.delenv('PYICEBERG_HOME',raising=False)
    spec=importlib.util.spec_from_file_location('fixture',Path(__file__).with_name('fixture.py'))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    data=module.create(tmp)
    mp.setenv('DATAFLOW_FILE_ROOTS',json.dumps({'demo':dict(path=str(tmp),identity=[tmp.stat().st_dev,tmp.stat().st_ino])}))
    try:
        with LocalStorage(SimpleNamespace(root='demo')) as storage:
            yield storage,tmp,data
    finally:
        mp.undo()


def test_evolution(table):
    s,root,f=table
    for key,ids in [('old',[1,2]),('middle',[1,2,3]),('current',[4])]:
        io,schema,v=lake.build(s,dict(metadata=f['path'],snapshot=f[key]))
        stats={'bytes_read':0,'files_read':0}
        rows=[r for b in lake.batches(io,schema,lambda:None,128,stats) for r in b]
        assert sorted(r['id'] for r in rows)==ids
        assert stats['files_read']==len(io.data) and stats['bytes_read']==io.total
        if key=='middle':
            assert dict(id=1,label='one',extra=None) in rows
            assert {a['spec_id'] for a in v['active']}=={0,1}
        assert v['pin']['snapshot']==f[key]
        assert all('orphan' not in a['path'] for a in v['active'])
    assert lake.build(s,dict(metadata=f['empty']))[2]['pin']['snapshot'] is None


def test_binding_and_time(table):
    s,root,f=table
    utc=datetime.fromtimestamp(f['time']/1000,timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
    args=dict(action='save',metadata=f['path'],utc=utc,name='sales',namespace='demo')
    obj=lake.operation(dict(id=str(uuid4())),s,args)['objects'][0]
    pin=obj['file_spec']['lakehouse_spec']
    assert pin['snapshot']==f['old'] and isinstance(pin['snapshot'],str)
    validate_spec(obj['file_spec'],'parquet','local_fs')
    with pytest.raises(ConnectorError):validate_spec(obj['file_spec'],'parquet','s3')
    lake.verify(s,obj)
    with pytest.raises(ConnectorError):lake.verify(s,obj,True)
    with pytest.raises(ConnectorError):lake.plan(s,dict(metadata=f['path'],snapshot='999'))
    with pytest.raises(ConnectorError):lake.plan(s,dict(metadata=f['path'],utc='1970-01-01T00:00:00Z'))
    pin['plan_hash']='0'*64
    with pytest.raises(ConnectorError):lake.verify(s,obj)


@pytest.mark.parametrize('kind',['version','property','branch','schema','unsupported','expired','missing','broken','symlink','outside','invalid'])
def test_reject(table,kind):
    s,root,f=table
    v=json.loads((root/f['path']).read_bytes())
    match=next(i for i in v['snapshots'] if str(i['snapshot-id'])==f['current'])
    folder=root/'demo/sales/metadata'
    if kind=='version':v['format-version']=3
    if kind=='property':v['properties']['py-io-impl']='no.dynamic.import'
    if kind=='branch':v['refs']['other']=v['refs']['main']
    if kind=='schema':match['schema-id']=555
    if kind=='unsupported':v['partition-specs'][-1]['fields'][0]['transform']='bucket[2]'
    if kind=='expired':v['snapshots'].remove(match)
    if kind=='missing':match['manifest-list']=(folder/'none.avro').as_uri()
    if kind=='broken':
        (folder/'broken.avro').write_bytes(b'bad')
        match['manifest-list']=(folder/'broken.avro').as_uri()
    if kind=='symlink':
        (folder/'link.avro').symlink_to(root/f['path'])
        match['manifest-list']=(folder/'link.avro').as_uri()
    if kind=='outside':match['manifest-list']='file:///other/metadata/a.avro'
    if kind=='invalid':v['location']='s3://example'
    path=folder/(kind+'.metadata.json')
    path.write_text(json.dumps(v))
    with pytest.raises(ConnectorError):
        lake.plan(s,dict(metadata=str(path.relative_to(root))))


def test_main_rollback_and_expired_log(table):
    s,root,f=table
    raw=json.loads((root/f['path']).read_bytes())
    raw['current-snapshot-id']=int(f['old'])
    raw['refs']['main']['snapshot-id']=int(f['old'])
    raw['snapshot-log'].append({'timestamp-ms':raw['last-updated-ms']+1000,'snapshot-id':int(f['old'])})
    raw['last-updated-ms']+=1000
    model=lake.driver().parse_obj(raw)
    utc='2040-01-01T00:00:00Z'
    assert lake.resolve(raw,model,None,utc).snapshot_id==int(f['old'])
    raw['snapshot-log'][-1]['snapshot-id']=1
    with pytest.raises(ConnectorError):lake.resolve(raw,model,None,utc)


@pytest.mark.parametrize('bad',[['x','y'],[1,1],[9,10],[1,2]])
def test_physical_id_mismatch(table,bad):
    import pyarrow as pa
    import pyarrow.parquet as pq
    s,root,f=table
    path='demo/sales/data/invalid.parquet'
    schema=pa.schema([pa.field('a',pa.string(),metadata={b'PARQUET:field_id':str(bad[0]).encode()}),
                      pa.field('b',pa.string(),metadata={b'PARQUET:field_id':str(bad[1]).encode()})])
    pq.write_table(pa.Table.from_arrays([['1'],['a']],schema=schema),root/path)
    io,expected,_=lake.plan(s,dict(metadata=f['path'],snapshot=f['old']))
    io.data={path:dict(info=s.stat(path),rows='1')}
    with pytest.raises(ConnectorError):
        list(lake.batches(io,expected,lambda:None,10))


def test_budgets_and_unsafe_uris(table):
    s,root,f=table
    io=LocalFileIO(s,f['path'])
    io.remaining=1
    with pytest.raises(ConnectorError,match='resource_limit'):io.read(f['path'])
    io.controls={str(i):None for i in range(250)}
    with pytest.raises(ConnectorError,match='resource_limit'):io.stat(f['path'])


def test_api_body():
    from dataflow_manager.connectors.api import LakeRequest
    from pydantic import ValidationError
    for bad in [2**63-1,'-4','1.1','01']:
        with pytest.raises(ValidationError):LakeRequest(action='inspect',snapshot=bad)
    assert LakeRequest(action='inspect',snapshot='9223372036854775807').snapshot=='9223372036854775807'
    with pytest.raises(ValidationError):LakeRequest(action='register',endpoint='https://invalid')
