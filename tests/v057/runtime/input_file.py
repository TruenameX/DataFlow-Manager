import os,json,uuid
from datetime import datetime,timezone
from dataflow_manager.connectors.configuration import LocalConfig
from dataflow_manager.connectors.local_fs import LocalStorage
from dataflow_manager.connectors.metadata import binding
from dataflow_manager.connectors.file_dataset import file_object

def synthetic(work):
    import pyarrow as pa
    import pyarrow.parquet as pq
    folder=work/'lake'
    folder.mkdir(mode=0o700)
    st=folder.stat()
    os.environ['DATAFLOW_FILE_ROOTS']=json.dumps(dict(demo=dict(path=str(folder),identity=[st.st_dev,st.st_ino])))
    table=pa.table({'id':[i%8 for i in range(31)]},schema=pa.schema([pa.field('id',pa.int32(),nullable=False)]))
    pq.write_table(table,folder/'data.parquet')
    ident=str(uuid.uuid4())
    source=dict(id=ident,connector_id='local_fs',connector_config_version=1,configuration=dict(root='demo'),read_enabled=True)
    with LocalStorage(LocalConfig(root='demo')) as store:
        obj=file_object(source,store,dict(name='data.parquet',format='parquet',
            columns=[dict(name='id',data_type='integer',nullable=False)]),'metadata')
    return source,binding(ident,datetime.now(timezone.utc),uuid.uuid4(),0,obj)
