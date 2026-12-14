"""All file operations inside fresh owned roots, including negative fixtures."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import socket
from uuid import uuid4
import pytest

from dataflow_manager.connectors.configuration import LocalConfig
from dataflow_manager.connectors.file_dataset import encoded,partitions,file_object,verify,describe
from dataflow_manager.connectors.formats import REGISTRY,write_batch,read_batches
from dataflow_manager.connectors.local_fs import LocalStorage
from dataflow_manager.connectors.sdk import ConnectorError
from dataflow_manager.connectors.s3 import S3Connector
from dataflow_manager.connectors.storage import capabilities
from dataflow_manager.connectors.publication import publish

SOURCE={'id':str(uuid4()),'connector_id':'local_fs'}
COLS=[dict(name='id',data_type='bigint',nullable=True)]


@pytest.fixture
def storage(tmp_path,monkeypatch):
    root=tmp_path/'demo'
    root.mkdir(mode=0o700)
    st=root.stat()
    monkeypatch.setenv('DATAFLOW_FILE_ROOTS',json.dumps(dict(demo=dict(path=str(root),identity=[st.st_dev,st.st_ino]))))
    with LocalStorage(LocalConfig(root='demo')) as storage:
        storage.root=root
        yield storage


def test_root_replaced(storage):
    with pytest.raises(ConnectorError):LocalStorage(LocalConfig(root='unregistered'))
    root=storage.root
    root.rename(root.with_name('previous'))
    root.mkdir(mode=0o700)
    (root/'injected').touch()
    assert storage.list()==[]
    with pytest.raises(ConnectorError):LocalStorage(LocalConfig(root='demo'))


@pytest.mark.parametrize('key',['../x','%s/../x'%'root','/etc/passwd','//server/foo','a//b','s3://bucket/test',
    'file:///etc/passwd','http://bad','..','a\\b','x\0y','\nuser','.git/config','.ssh/config','a.pem','secret.key','credentials','x\u202egpj'])
def test_invalid(storage,key):
    with pytest.raises(ConnectorError):storage.stat(key)
    with pytest.raises(ConnectorError):storage.put(key,storage.root,cancel=lambda:None)


def test_special(storage,monkeypatch):
    root=storage.root
    outside=root.parent/'outside'
    outside.write_bytes(b'forbidden')
    (root/'link').symlink_to(outside)
    (root/'sub').symlink_to(root.parent)
    os.link(outside,root/'hard')
    os.mkfifo(root/'fifo')
    with socket.socket(socket.AF_UNIX) as sock:
        monkeypatch.chdir(root)
        sock.bind('unix')
        for name in ('sub/outside','link','hard','fifo','unix'):
            with pytest.raises(ConnectorError):storage.stat(name)
        assert storage.list()==[]


def test_concurrent(storage):
    def create(i):
        path=storage.root.parent/str(i)
        path.write_bytes(bytes([i])*2048)
        try:storage.put('out/result',path,cancel=lambda:None)
        except ConnectorError as error:
            assert error.code=='object_exists'
            return None
        return i
    with ThreadPoolExecutor(8) as pool:
        winner,=[i for i in pool.map(create,range(8)) if i is not None]
    info=storage.stat('out/result')
    assert storage.read_range('out/result',0,2048,info)==bytes([winner])*2048
    assert list((storage.root/'out').iterdir())==[storage.root/'out/result']


@pytest.mark.parametrize('fault',['cancel','disk','swap'])
def test_before_publication(storage,monkeypatch,fault):
    root=storage.root
    path=root.parent/'input'
    path.write_bytes(b'output')
    calls=0
    def cancel():
        nonlocal calls
        calls+=1
        if calls!=3:return
        if fault=='cancel':raise ConnectorError('cancelled')
        if fault=='swap':
            (root/'out').rename(root/'old')
            (root/'out').symlink_to(root.parent)
    if fault=='disk':
        def failed(fd):raise OSError(28,'ENOSPC')
        monkeypatch.setattr(os,'fsync',failed)
    with pytest.raises(ConnectorError):storage.put('out/result',path,cancel=cancel)
    assert not (root/'out/result').exists() and not (root.parent/'result').exists()
    assert not list(root.rglob('.dfm-*'))


@pytest.mark.parametrize('fmt',REGISTRY)
def test_each_format(storage,fmt):
    import pyarrow as pa
    path=storage.root.parent/'batch'
    batch=pa.record_batch({'id':[1,None,3],'text':['世界','0002',None]})
    write_batch(path,batch,fmt)
    name='in/people.'+fmt
    info=storage.put(name,path,cancel=lambda:None)
    assert storage.list('in')==[info]
    out=path.with_name('read')
    storage.download(name,out,max_bytes=65536,expected=info,cancel=lambda:None)
    assert out.read_bytes()==path.read_bytes()
    assert [v for b in read_batches(out,fmt,batch.schema,batch_rows=2) for v in b.to_pylist()]==batch.to_pylist()
    with pytest.raises(ConnectorError):storage.download(name,out.with_name('limited'),max_bytes=1,expected=info,cancel=lambda:None)


def test_schema_preview(storage):
    value='synthetic-preview-canary-905187'
    (storage.root/'data.csv').write_text('id\n'+value+'\n')
    params=dict(name='data.csv',format='csv')
    with pytest.raises(ConnectorError):file_object(SOURCE,storage,params,'metadata')
    assert file_object(SOURCE,storage,params,'preview')['rows']==[{'id':value}]
    obj=file_object(SOURCE,storage,dict(params,sample_data_read=True),'metadata')
    assert value not in json.dumps(obj)
    assert obj['native_metadata']['schema_origin']=='sample'
    (storage.root/'data.csv').write_text('id\nchanged\n')
    with pytest.raises(ConnectorError,match='schema_drift'):verify(storage,obj)


def test_partitions(storage):
    values=[None,'__HIVE_DEFAULT_PARTITION__','..','/../','Юникод','a:b','', '12','_b64_']
    assert len(set(map(encoded,values)))==len(values)
    for v in values:
        folder='dataset/year='+encoded(v)
        storage.mkdir(folder)
        path=folder+'/part.csv'
        assert partitions(path)=={'year':v}
        (storage.root/path).write_text('id\n1\n')
    params=dict(name='dataset/',pattern='*.csv',partition_columns=['year'],partition_filters={'year':'12'},format='csv',columns=COLS)
    obj=file_object(SOURCE,storage,params,'metadata')
    assert len(verify(storage,obj))==1
    (storage.root/'dataset/year=12/new.csv').touch()
    with pytest.raises(ConnectorError,match='schema_drift'):verify(storage,obj)
    for values in (dict(pattern='**'),dict(pattern=None,files=['a','a']),dict(partition_filters={'missing':None})):
        with pytest.raises(ConnectorError):file_object(SOURCE,storage,{**params,**values},'metadata')


@pytest.mark.parametrize('fault',['part','manifest'])
def test_fault_accounting(storage,monkeypatch,fault):
    target=file_object(SOURCE,storage,dict(name='new/',columns=COLS,format='csv'),'metadata')
    from types import SimpleNamespace
    ctl=SimpleNamespace(directory=storage.root.parent,check=lambda:None)
    original=storage.put
    def fail(key,*args,**kwargs):
        if fault=='part' or key.endswith('_manifest.json'):raise ConnectorError('unknown_write_result')
        return original(key,*args,**kwargs)
    monkeypatch.setattr(storage,'put',fail)
    effect=dict(created_objects=[],acknowledged_rows=0)
    with pytest.raises(ConnectorError,match='unknown_write_result'):
        publish(storage,target,'new/run/',[[(1,)]],COLS,ctl,effect,dict(rows_transferred=0),lambda _:None)
    assert effect['partial'] and effect['acknowledged_rows']==int(fault=='manifest')
    assert not (storage.root/'new/run/_manifest.json').exists()


def test_multipart_ownership():
    s3=object.__new__(S3Connector)
    s3.uploads=set()
    s3._key=lambda k:k
    aborted=[]
    def call(method,**params):
        if method=='list_multipart_uploads':return dict(Uploads=[dict(Key='run/part',UploadId=i) for i in ('foreign','own')])
        aborted.append(params['UploadId'])
    s3._call=call
    with pytest.raises(ConnectorError):s3.recover_uploads(['run/part'])
    s3.recover_uploads(['run/part'],'own')
    assert aborted==['own']


def test_grant():
    for backend in ('local_fs','sftp','hdfs','s3'):
        assert not capabilities(backend,readable=False,confirmed=True,granted=True).write_file
        assert not capabilities(backend,readable=True,confirmed=True).write_file
        assert not capabilities(backend,readable=True,granted=True).write_file
        assert capabilities(backend,readable=True,confirmed=True,granted=True,conditional=True).write_file


def test_credential_overlap_excluded(storage,monkeypatch):
    from dataflow_manager.connectors.storage import worker_environment
    monkeypatch.setenv('DATAFLOW_EXECUTION_ROOT',str(storage.root/'runtime'))
    assert json.loads(worker_environment()['DATAFLOW_FILE_ROOTS'])=={}
    monkeypatch.setenv('DATAFLOW_EXECUTION_ROOT',str(storage.root.parent/'runtime'))
    assert list(json.loads(worker_environment()['DATAFLOW_FILE_ROOTS']))==['demo']
    monkeypatch.setenv('DFM_DB_PASSWORD_FILE',str(storage.root/'password'))
    assert json.loads(worker_environment()['DATAFLOW_FILE_ROOTS'])=={}


def test_runtime_storage_rejected(storage):
    (storage.root/'runtime.duckdb').touch()
    with pytest.raises(ConnectorError):LocalStorage(LocalConfig(root='demo'))


def test_catalog_missing_extras(monkeypatch):
    from dataflow_manager.connectors import registry
    monkeypatch.setattr(registry,'find_spec',lambda value: value if value not in ('fastavro','openpyxl') else None)
    for backend in ('sftp','hdfs','local_fs','s3'):
        available=registry.registry.get(backend).public()['available_formats']
        assert 'avro' not in available and 'xlsx' not in available and 'csv' in available


def test_connector_worker_rss(monkeypatch):
    import asyncio,subprocess
    from types import SimpleNamespace
    from dataflow_manager.connectors.api import ConnectorRunner,CollectionError
    class Output:
        async def read(self,n):await asyncio.sleep(2)
    monkeypatch.setattr(subprocess,'run',lambda *args,**kwargs:SimpleNamespace(returncode=0,stdout=b'600000'))
    with pytest.raises(CollectionError) as error:
        asyncio.run(ConnectorRunner().read_output(SimpleNamespace(pid=1,stdout=Output())))
    assert error.value.code=='resource_limit'


def test_file_row_bound(storage):
    from types import SimpleNamespace
    from dataflow_manager.connectors.api import MetadataRequest
    params=dict(name='out/',columns=COLS,format='csv',max_rows_per_file=2)
    target=file_object(SOURCE,storage,MetadataRequest(**params).model_dump(),'metadata')
    assert target['file_spec']['max_rows_per_file']==2
    control=SimpleNamespace(directory=storage.root.parent,check=lambda:None)
    effect=dict(created_objects=[],acknowledged_rows=0)
    outcome=dict(rows_transferred=0)
    publish(storage,target,'out/run/',[[(i,) for i in range(5)]],COLS,control,effect,outcome,lambda _:None)
    assert outcome['state']=='PUBLISHED' and outcome['rows_transferred']==5
    import csv
    chunks=[]
    for file in sorted((storage.root/'out/run').glob('part-*.csv')):
        with file.open() as source:
            chunks.append([int(r['id']) for r in csv.DictReader(source)])
    assert chunks==[[0,1],[2,3],[4]]
    for invalid in (True,0,10001,1.5):
        with pytest.raises(ConnectorError):
            file_object(SOURCE,storage,{**params,'max_rows_per_file':invalid},'metadata')
    with pytest.raises(ConnectorError):
        file_object(SOURCE,storage,{**params,'name':'file.csv'},'metadata')
