"""Fresh file metadata and a pinned nullable integer Parquet snapshot."""
import os,json
from uuid import UUID
import pyarrow as pa
import pyarrow.parquet as pq
from dataflow_manager.connectors.service import ConnectionService
from dataflow_manager.connectors.file_dataset import file_object
from dataflow_manager.connectors.configuration import LocalConfig
from dataflow_manager.connectors.local_fs import LocalStorage
from dataflow_manager.security.crypto import CryptoService

def build(graph,pipes,factory,key,work,mode=None):
    folder=work/'lake'
    folder.mkdir(mode=0o700)
    st=folder.stat()
    os.environ['DATAFLOW_FILE_ROOTS']=json.dumps(dict(demo=dict(path=str(folder),identity=[st.st_dev,st.st_ino])))
    data=[-1,None,0,0,2**31-1]*8
    values=[1,1,None,1,None]*8
    schema=pa.schema([pa.field('id',pa.int32()),pa.field('value',pa.int32())])
    if mode=='unicode':
        data=list(range(32))
        values=['Ё雪🌍','é','é',None]*8
        schema=pa.schema([pa.field('id',pa.int32(),nullable=False),pa.field('value',pa.string())])
    if mode=='empty':data=[-1,None]*20
    pq.write_table(pa.table({'id':data,'value':values},schema=schema),folder/'data.parquet')
    connections=ConnectionService(factory,CryptoService(key))
    connection=connections.create_connection(dict(connector_id='local_fs',connector_config_version=1,
        name='Synthetic Parquet',description='FIN',configuration=dict(root='demo'),credentials={},
        authentication_method='none',read_enabled=True))
    sid=UUID(connection['source_id'])
    ref=connections.worker_snapshot(sid)
    with LocalStorage(LocalConfig(root='demo')) as store:
        obj=file_object(ref,store,dict(name='data.parquet',format='parquet',
            columns=[dict(name=n,data_type='text' if mode=='unicode' and n=='value' else 'integer',nullable=mode!='unicode' or n!='id') for n in ('id','value')]),'metadata')
    saved=connections.publish_metadata(sid,ref['revision'],dict(format_version=2,server_version='local_fs',
        scope=['local_fs'],completeness='visible_only',objects=[obj],connector_id='local_fs'))
    binding=pipes.run('binding',sid,UUID(saved['id']),0)
    cols=[c['id'] for c in binding['columns']]
    x,y=['s:'+c for c in cols]
    m,t=graph['nodes'][-2:]
    for field,name in zip(m['config']['fields'],['a:all','a:present']):field['expression']['id']=name
    graph['nodes']=[
        dict(id='s',type='Source',config=dict(binding=binding,columns=cols)),
        dict(id='p',type='Select',config=dict(fields=[dict(attribute=x),dict(attribute=y)])),
        dict(id='f',type='Filter',config=dict(condition=dict(kind='binary',op='>=',
            left=dict(kind='attribute',id=x),right=dict(kind='literal',data_type='integer',value=0)))),
        dict(id='c',type='Cast',config=dict(fields=[dict(attribute=x,to='bigint')])),
        dict(id='a',type='Aggregate',config=dict(group_by=[x],aggregates=[
            dict(id='all',name='n',function='count'),dict(id='present',name='k',attribute=y,function='count')])),m,t]
    graph['edges']=[dict(id=i+j,source=i,source_port='out',target=j,target_port='in') for i,j in zip('spfcam','pfcamt')]

    if mode=='unicode':
        for field,name in zip(m['config']['fields'],[x,y]):field['expression']['id']=name
        graph['nodes']=[graph['nodes'][0],m,t]
        graph['edges']=[dict(id=i+j,source=i,source_port='out',target=j,target_port='in') for i,j in zip('sm','mt')]
