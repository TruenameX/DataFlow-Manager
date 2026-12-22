"""Synthetic inventories. No network, external profiles or database credentials."""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from dataflow_manager.connectors import api
from dataflow_manager.connectors.file_dataset import file_object, verify, validate_spec, encoded
from dataflow_manager.connectors.metadata import fingerprint
from dataflow_manager.connectors.partition_catalog import Inventory, catalog, hive_keys
from dataflow_manager.connectors.sdk import ConnectorError
from dataflow_manager.main import app

SOURCE = dict(id=str(uuid4()), connector_id='hdfs')
COLS = [dict(name='id', data_type='bigint', nullable=False)]
A = 'lake/year=2026/month=01/a.parquet'
B = 'lake/year=2026/month=02/b.parquet'
C = 'lake/year=2026/month=03/c.parquet'
D = 'lake/unpartitioned.parquet'


class Storage:
    def __init__(self, names):
        self.items = {k: dict(directory=False, size=17, file_id=str(int(fingerprint(k)[:10], 16)),
                              mtime=10, path=k) for k in names}

    def list(self, folder):
        assert folder == 'lake'
        return list(self.items.values())

    def stat(self, path):
        return deepcopy(self.items[path])


def snapshot(storage, cols=COLS, **kwargs):
    if not kwargs:
        kwargs['pattern'] = '*.parquet'
    obj = file_object(SOURCE, storage, dict(name='lake/', format='parquet', columns=cols, **kwargs), 'metadata')
    return dict(id=str(uuid4()), source_id=SOURCE['id'], source_revision='r', format_version=2,
                stale=False, collected_at='2026-12-21T00:00:00Z',
                payload=dict(connector_id='hdfs', scope=['/demo'], completeness='visible_only', objects=[obj]))


def load(snap):
    return Inventory.load(snap, 0)


def rows(current, old=None):
    return {p['files'][0]['path']: p for p in catalog(load(current), load(old) if old else None)['partitions']}


def test_mixed_and_nested():
    paths = [A, D, A.replace('01','1'), A.replace('01','__HIVE_DEFAULT_PARTITION__'),
             A.replace('01',encoded('юг')), A.replace('01','2026-12-21')]
    data = rows(snapshot(Storage(paths)))
    assert data[D]['keys'] == []
    assert [data[p]['keys'][-1]['value'] for p in paths if p != D] == ['01','1',None,'юг','2026-12-21']
    assert len({r['id'] for r in data.values()}) == 6
    assert sum(r['bytes'] for r in data.values()) == 102


@pytest.mark.parametrize('bad', ['x=/a','x=1/x=2/a','=/a','x=../.key','../x=1/a','/x=1/a',
                                  'x=1//a','a/%2e%2e/a','a/.env','url?x/a','x=1/a.pem','x=_b64_!/a',
                                  'x=1/..','x=1/credentials','x=1/a\\b','x='+encoded('\x00')+'/a',
                                  '/'.join(f'x{i}=z' for i in range(9))+'/f'])
def test_reject_unsafe_keys(bad):
    with pytest.raises(ConnectorError):
        hive_keys(bad)


def test_changes_with_file_evidence():
    old = snapshot(Storage([A,B,D]))
    current = Storage([A,C,D])
    current.items[A]['mtime'] += 1
    data = rows(snapshot(current),old)
    assert {k:v['status'] for k,v in data.items()} == {A:'MODIFIED',B:'DELETED',C:'ADDED',D:'UNCHANGED'}
    assert not data[B]['selectable'] and data[B]['file_count']==0
    assert data[A]['files'][0]['before']['size']==data[A]['files'][0]['after']['size']
    assert data[A]['files'][0]['before']['mtime']==10
    assert data[A]['files'][0]['after']['mtime']==11


def test_partial_and_legacy_no_absence_proof():
    old = snapshot(Storage([A,B]))
    new = snapshot(Storage([A,C]))
    old['payload']['objects'][0]['native_metadata'].pop('inventory_complete')
    new['payload']['completeness']='partial'
    data=rows(new,old)
    assert data[B]['status']==data[C]['status']=='UNKNOWN'
    assert not data[B]['selectable']


@pytest.mark.parametrize('field',['file_id','mtime'])
def test_metadata_unknown(field):
    s=Storage([A])
    old=snapshot(s)
    del s.items[A][field]
    r=rows(snapshot(s),old)[A]
    assert r['status']=='UNKNOWN' and not r['selectable']


def test_schema_and_composition():
    old=snapshot(Storage([A]))
    s=Storage([A,A.replace('a.parquet','d.parquet')])
    newer=snapshot(s)
    r=rows(newer,old)[A]
    assert r['file_count']==2 and r['status']=='MODIFIED'
    assert [f['status'] for f in r['files']]==['UNCHANGED','ADDED']
    changed=snapshot(s,[dict(COLS[0],name='new_id')])
    assert catalog(load(changed),load(newer))['schema_status']=='CHANGED'
    assert rows(changed,newer)[A]['status']=='MODIFIED'


@pytest.mark.parametrize('different',['scope','revision','pattern','explicit','owner'])
def test_incompatible(different):
    s=Storage([A])
    old=snapshot(s)
    new=snapshot(s)
    if different=='scope':new['payload']['scope']=['/other']
    if different=='revision':new['source_revision']='other'
    if different=='pattern':new=snapshot(s,pattern='a*')
    if different=='explicit':new=snapshot(s,files=[A])
    if different=='owner':new['source_id']=str(uuid4())
    with pytest.raises(ConnectorError):catalog(load(new),load(old))


def test_freeze_narrow_and_verify_before_read():
    storage=Storage([A,B,C])
    original=snapshot(storage)
    inventory=load(original)
    data=rows(original)
    ids=[data[C]['id'],data[A]['id']]
    payload=inventory.selection(ids)
    assert 'hdfs_selection' not in inventory.obj['file_spec']
    obj=payload['objects'][0]
    assert obj['file_spec']['hdfs_selection']==dict(indices=[0,2],snapshot_id=original['id'],bytes=34,partitions=2)
    assert [r['path'] for r in verify(storage,obj)]==[A,C]
    derived=dict(original,payload=payload,id=str(uuid4()))
    assert set(rows(derived))=={A,C}
    with pytest.raises(ConnectorError):load(derived).selection([data[B]['id']])
    storage.items[A]['file_id']='12'
    with pytest.raises(ConnectorError,match='schema_drift'):verify(storage,obj)


def test_existing_filter_and_legacy_read():
    storage=Storage([A,B])
    old=snapshot(storage,pattern='*.parquet',partition_columns=['month'],partition_filters={'month':'01'})
    inv=load(old)
    assert set(rows(old))=={A}
    assert [i['path'] for i in verify(storage,inv.obj)]==[A]
    assert [i['path'] for i in verify(storage,inv.selection([rows(old)[A]['id']])['objects'][0])]==[A]


def test_bounded_and_no_amplification():
    s=Storage([f'lake/x={i}/f.parquet' for i in range(250)])
    inv=load(snapshot(s))
    ids=[r['id'] for r in catalog(inv)['partitions']]
    assert len(ids)==250
    for bad in ([],ids*2,ids[:1]*2,['foreign']):
        with pytest.raises(ConnectorError):inv.selection(bad)
    assert len(verify(s,inv.selection(ids)['objects'][0]))==250
    s.items['extra']=s.items[next(iter(s.items))]
    with pytest.raises(ConnectorError):snapshot(s)


@pytest.mark.parametrize('bad', [[True],[0,0],[1,0],[-1],[250],[]])
def test_bad_indices(bad):
    snap=snapshot(Storage([A,B]))
    spec=load(snap).selection([rows(snap)[A]['id']])['objects'][0]['file_spec']
    with pytest.raises(ConnectorError):validate_spec(spec,'parquet','s3')
    spec['hdfs_selection']['indices']=bad
    with pytest.raises(ConnectorError):validate_spec(spec,'parquet','hdfs')


@pytest.mark.parametrize('key,value',[('size',True),('size',-1),('mtime',-1),('file_id','invalid'),('directory',True)])
def test_bad_evidence(key,value):
    snap=snapshot(Storage([A]))
    obj=snap['payload']['objects'][0]
    inventory=obj['native_metadata']['objects']
    inventory[0][key]=value
    obj['structure_digest']=fingerprint([obj['format'],obj['columns'],obj['file_spec'],inventory])
    with pytest.raises(ConnectorError):load(snap)


def test_api_boundary(monkeypatch):
    s=snapshot(Storage([A,B]))
    inv=load(s)
    published=[]
    class Service(api.ConnectionService):
        def __init__(self,*args):pass
        def partition_inventory(self,identifier,index):
            assert str(identifier)==s['id'] and index==0
            return inv
        def publish_metadata(self,source,rev,payload):
            assert str(source)==s['source_id'] and rev=='r'
            published.append(payload)
            return dict(id=str(uuid4()),source_id=str(source))
    monkeypatch.setattr(api,'ConnectionService',Service)
    monkeypatch.setattr(app.state,'_dfm_db_resources',(None,None),raising=False)
    client=TestClient(app,base_url='http://127.0.0.1')
    root='/api/v1/connector-snapshots/'
    params={'snapshot_id':s['id']}
    response=client.post(root+'partitions',json=params)
    assert response.status_code==200,response.text
    ident=response.json()['partitions'][0]['id']
    def post(**fields):
        return client.post(root+'partition-selection',json={**params,**fields})
    for invalid in [dict(partition_ids=[]),dict(partition_ids=[ident]*2),dict(partition_ids=['invalid']),
                    dict(snapshot_id='bad',partition_ids=[ident]),dict(object_index=-1,partition_ids=[ident]),
                    dict(partition_ids=[ident],files=['../../other'])]:
        assert post(**invalid).status_code==422
    assert not published
    assert post(partition_ids=[ident]).status_code==200 and len(published)==1
    s['stale']=True
    assert post(partition_ids=[ident]).status_code==409


def test_explicit_multifile_from_explorer_and_reordered_scope():
    s = Storage([A, B])
    def saved(paths):
        obj = file_object(SOURCE, s, dict(name=paths[0], files=paths, columns=COLS, format='parquet'), 'metadata')
        value = snapshot(s)
        value['payload']['objects'] = [obj]
        return load(value)
    current = saved([B, A])
    result = catalog(current, saved([A, B]))
    assert len(result['partitions']) == 2 and 'список' in result['scope']
    assert all(p['status']=='UNCHANGED' for p in result['partitions'])
    subset = current.selection([result['partitions'][0]['id']])['objects'][0]
    assert [r['path'] for r in verify(s,subset)] == [A]


def test_native_schema_and_other_hdfs_attributes():
    s = Storage([A])
    def typed(native):
        return load(snapshot(s,[dict(COLS[0], data_type='smallint', native_type=native)]))
    old = typed('int8')
    changed = catalog(typed('int16'), old)
    assert changed['schema_status']=='CHANGED' and changed['columns'][0]['native_type']=='int16'
    assert changed['partitions'][0]['status']=='MODIFIED'
    s.items[A]['owner']='hidden_owner'
    result = catalog(typed('int8'), old)
    f = result['partitions'][0]['files'][0]
    assert f['properties_changed'] and f['status']=='MODIFIED'
    assert 'hidden_owner' not in str(result)


def test_same_logical_subset_different_origin_positions_and_bytes():
    def derived(storage, path):
        s = snapshot(storage)
        return load(dict(s,id=str(uuid4()),payload=load(s).selection([rows(s)[path]['id']])))
    old = derived(Storage([B]), B)
    s = Storage([A,B])
    s.items[B]['size'] += 10
    current = derived(s,B)
    assert catalog(current,old)['partitions'][0]['status']=='MODIFIED'
    with pytest.raises(ConnectorError):catalog(current,derived(s,A))
    with pytest.raises(ConnectorError):catalog(current,load(snapshot(s)))


@pytest.mark.parametrize('path',['partitions','partition-selection'])
def test_partition_body_bounded_duplicate_keys(path):
    from dataflow_manager.pipelines.definition import MAX_BYTES
    c=TestClient(app,base_url='http://127.0.0.1')
    def send(data):
        return c.post('/api/v1/connector-snapshots/'+path,content=data,headers={'Content-Type':'application/json'})
    assert send('{"partition_ids":[],"partition_ids":[]}').status_code==400
    assert send(' '*(MAX_BYTES+1)).status_code==413
