"""Offline FG04 smoke driver validation. No live API, database or Docker."""
from pathlib import Path
import json
import runpy
import sys
import tempfile
from uuid import uuid4

assert __debug__ and sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode
here=Path(__file__).resolve().parent
preview=runpy.run_path(str(here.parent/'preview.py'))
preview['profile']()
smoke=runpy.run_path(str(here/'smoke.py'))
execute=smoke['execute']
for fault in [False,True]:
    pid,rid=str(uuid4()),str(uuid4())
    calls=[]
    records={}
    class Mock:
        status=200
        def __init__(self,*args,**kwargs):pass
        def close(self):pass
        def request(self,method,path,**kwargs):
            calls.append(path.split('/')[-1])
        def getresponse(self):return self
        def read(self,limit):
            state='FAILED' if fault else 'SUCCEEDED'
            response={'capabilities':{'admission_blocked':False},'permissions':{},
                'preparations':{'id':rid},'start':{},
                rid:dict(pipeline_id=pid,version_number=1,state=state if 'start' in calls else 'READY',
                         cleanup_confirmed=True,metrics={'rows_read':3},error_code=None),
                'targets':[dict(state='PUBLISHED',rows_transferred=3)]}
            return json.dumps(response[calls[-1]]).encode()
    execute.__globals__['HTTPConnection']=Mock
    try:
        execute('http://127.0.0.1:50000',pid,{},records.__setitem__)
        assert not fault and records['execution']['rows']==3
    except RuntimeError:
        assert fault and 'failure' in records
    assert calls.count('start')==1
with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
    base=Path(tmp)
    preview['validate'](base/'runtime')
    tree=runpy.run_path(str(here.parent/'completion/tree.py'))
    import time
    tree['prepare'](base,base/'runtime',preview['SITE'],preview['DEPS'],time.monotonic()+120,
                    (here.parent/'completion/tree.py').read_bytes())
    sys.path.extend([str(base/'runtime/src'),str(base/'runtime/deps')])
    preview['fixtures'](preview['ROOT'])
    import os
    from types import SimpleNamespace
    from datetime import datetime,timezone
    from unittest.mock import patch
    from dataflow_manager.connectors.local_fs import LocalStorage
    from dataflow_manager.connectors.metadata import binding
    from dataflow_manager.pipelines.validation import validate_definition
    home=base/'files'
    home.mkdir(mode=0o700)
    st=home.stat()
    os.environ['DATAFLOW_FILE_ROOTS']=json.dumps(dict(demo=dict(path=str(home),identity=[st.st_dev,st.st_ino])))
    (home/'input.csv').write_text('id,name\n1,alpha\n2,beta\n3,gamma\n')
    sid=uuid4()
    objects={}
    def publish(source,revision,payload):
        key=uuid4()
        objects[key]=payload['objects'][0]
        return dict(id=str(key))
    def service(action,*args,**kwargs):
        if action=='binding':
            return binding(sid,datetime.now(timezone.utc),args[1],0,objects[args[1]])
        if action=='create':
            verdict=validate_definition(args[0]['definition'])
            assert verdict['structural_valid'] and not any(i['severity']=='ERROR' for i in verdict['issues']),verdict['issues']
            return dict(id=pid,revision=1)
        assert action=='save_version'
    with patch('dataflow_manager.connectors.service.ConnectionService') as cs, patch(
            'dataflow_manager.pipelines.service.PipelineService') as ps, patch(
            'dataflow_manager.connectors.session.open_connector') as client:
        cs.return_value.create_connection.return_value=dict(source_id=str(sid))
        cs.return_value.worker_snapshot.return_value=dict(connector_id='local_fs',id=str(sid),revision=1)
        cs.return_value.publish_metadata.side_effect=publish
        client.side_effect=lambda *args: LocalStorage(SimpleNamespace(root='demo'))
        ps.return_value.run.side_effect=service
        from cryptography.fernet import Fernet
        smoke['pipeline'](SimpleNamespace(key=Fernet.generate_key().decode(),ports=[50000],ca='fixture'),None)
    import pyarrow as pa
    import pyarrow.parquet as pq
    folder=base/'uat'
    folder.mkdir()
    objects=[]
    for i,values in enumerate([['alpha','beta'],['gamma']]):
        path=folder/f'{i}.parquet'
        pq.write_table(pa.table({'id':list(range(1+i*2,1+i*2+len(values))),'name':values}),path)
        objects.append(dict(path='uat/'+path.name))
    (folder/'_manifest.json').write_text(json.dumps(dict(state='published',format_version=1,objects=objects)))
    assert smoke['read_target'](base)['status']=='PASS'
    pq.write_table(pa.table({'id':[3],'name':['wrong']}),path)
    try:smoke['read_target'](base)
    except AssertionError:pass
    else:raise AssertionError('bad target accepted')
print('PASS: startup, pins, fixture imports, one start, no retry, readback, mismatch rejection')
