from pathlib import Path
import runpy
from uuid import uuid4
import pytest
import duckdb
from dataflow_manager.execution.exchange import Exchange,describe
from dataflow_manager.execution.domain import Limits,digest,ExecutionError
from dataflow_manager.execution.backends import distributed_plan
from dataflow_manager.execution.planner import physical_plan,table,_alias
from dataflow_manager.execution.transfer import blocks
from dataflow_manager.pipelines.validation import validate_definition
from dataflow_manager.pipelines.planning import logical_plan

ROOT=Path(__file__).resolve().parents[2]
storage=runpy.run_path(str(ROOT/'gateway/storage.py'))
compile_steps=runpy.run_path(str(ROOT/'gateway/compiler.py'))['instructions']
Registry=runpy.run_path(str(ROOT/'gateway/service.py'))['Registry']
graph=runpy.run_path(str(ROOT/'tests/v05/test_planner.py'))['graph']
identity={'cluster':'test'}
limits=Limits()
rows=[(1,'ok'),(2,None)]

def make(root):
    root.chmod(0o700)
    registry=Registry(root)
    return storage['Jobs'](storage['Spool'](registry,2048*1024**2),compile_steps,identity)

def spec():
    g=graph()
    f=dict(id=str(uuid4()),definition=g,logical_plan=logical_plan(g,validate_definition(g)))
    return dict(pipeline_version_id=f['id'],definition=g,logical_plan=f['logical_plan'],
        distributed=distributed_plan(f,identity),physical_plan=physical_plan(g,strategy='local'))

class Control:
    def check(self):pass

def reply(j,key,control):
    r=j.registry
    r.advance(key,1,'RUNNING','app-01-2')
    schema=j.plan(key)['steps'][-1]['schema']
    manifest=describe(rows,schema,limits,key,r.read(key)['digest'])
    j.reserve(key,'out',manifest)
    for n,(data,_) in enumerate(blocks(rows,schema,limits)):
        j.store.put(key,'out',n,data)
        j.store.put(key,'out',n,data)
    j.finish(key,2)

@pytest.mark.parametrize('fault',['ok','lost_ack','denied','changed','corrupt','cancel','late_cancel','tamper'])
def test_bridge(tmp_path,fault):
    jobs=make(tmp_path)
    s=spec()
    key=uuid4().hex
    events=[]
    def allow(k,fp):
        if fault=='denied' and 'VERIFIED' in events:
            raise ExecutionError('target_forbidden')
    def wait(k,c):
        if fault=='cancel':
            raise ExecutionError('cancelled')
        reply(jobs,k,c)
        if fault=='late_cancel':
            jobs.cancel(k)
        if fault=='tamper':
            with jobs.db:
                m=jobs.store.manifest(k,'out')
                m.update(rows=0,bytes=0,blocks=[])
                jobs.db.execute("UPDATE streams SET manifest=? WHERE slot='out'",(storage['canonical'](m),))
        if fault=='corrupt':
            with jobs.db:
                jobs.db.execute("UPDATE chunks SET data=x'00' WHERE slot='out'")
    if fault=='lost_ack':
        submit=jobs.submit
        def lost(*a):
            submit(*a)
            raise TimeoutError
        jobs.submit=lost
    ex=Exchange(jobs,identity,allow,lambda k,d,state:events.append(state),wait)
    if fault=='changed':
        s['distributed']['fingerprint']='f'*64
        with pytest.raises(ExecutionError,match='source_changed'):ex.preflight(s,key)
        jobs.db.close()
        return
    ex.preflight(s,key)
    with duckdb.connect(config={'threads':1,'enable_external_access':'false'}) as db:
        db.execute(f'CREATE TABLE "{table("s")}" ("{_alias("s:c1")}" INTEGER,"{_alias("s:c2")}" VARCHAR)')
        db.executemany(f'INSERT INTO "{table("s")}" VALUES (?,?)',rows)
        if fault in ('corrupt','cancel','late_cancel','tamper'):
            with pytest.raises((ValueError,ExecutionError)):ex.transform(db,Control(),s,limits)
            assert 'VERIFIED' not in events
        else:
            ex.transform(db,Control(),s,limits)
            assert db.execute(f'SELECT * FROM "{table("m")}" ORDER BY 1').fetchall()==rows
            if fault=='denied':
                with pytest.raises(ExecutionError,match='target_forbidden'):ex.claim()
            else:
                ex.claim()
                assert events.count('DELIVERY_CLAIMED')==1
                jobs.db.close()
                jobs=make(tmp_path)
                with pytest.raises(ValueError):
                    jobs.claim_delivery(key,ex.fp,digest(jobs.store.manifest(key,'out')))
    if fault=='cancel':
        assert jobs.status(key)['state']=='CANCEL_REQUESTED'
        with pytest.raises(ValueError):jobs.store.clean(key)
        jobs.registry.advance(key,2,'CANCELLED')
    jobs.store.clean(key)
    assert jobs.store.used()==0
    jobs.db.close()

def test_shared_quota(tmp_path):
    j=make(tmp_path)
    a,b=uuid4().hex,uuid4().hex
    p=spec()['distributed']
    for k in (a,b):j.register(k,p['plan'],p['fingerprint'])
    j.reserve(a,'scratch',{'bytes':j.store.capacity-1})
    with pytest.raises(OverflowError):j.reserve(b,'scratch',{'bytes':2})
    j.reserve(b,'scratch',{'bytes':1})
    j.cancel(a)
    j.store.clean(a)
    assert j.store.used()==1
    j.db.close()


def test_receipts():
    from struct import pack
    block=pack('>iiqii',0,0,9,20,1)+bytes(32)
    raw=pack('>i',2)+block+pack('>iiqii',0,-1,9,1,1)+pack('>iiqii',1,-1,10,0,0)
    assert storage['receipts'](raw,2,20)[0][0]=='0-0-9'
    for bad in [raw[:-1],raw[:-24],raw+raw,raw[:4]+block+raw[4:]]:
        with pytest.raises(ValueError):storage['receipts'](bad,2,20)
    with pytest.raises(ValueError):storage['receipts'](raw,2,19)


def test_job_quota_and_restart(tmp_path):
    jobs=make(tmp_path)
    p=spec()['distributed']['plan']
    p['limits']['disk_mb']=1
    key=uuid4().hex
    jobs.register(key,p,digest(p))
    with pytest.raises(OverflowError):jobs.reserve(key,'scratch',{'bytes':1048577})
    jobs.db.close()
    jobs=make(tmp_path)
    assert jobs.registry.status(key)['state']=='CANCELLED'
    jobs.db.close()


@pytest.mark.parametrize('fault',['ok','deny_commit','deny_grant','lost_commit','target_unavailable'])
def test_writer_contract(tmp_path,monkeypatch,fault):
    from dataflow_manager.execution import runtime
    from types import SimpleNamespace
    import threading
    jobs=make(tmp_path)
    s=spec()
    key=uuid4().hex
    permissions=[]
    commands=[]
    transferred=[]
    events=[]
    class Cursor:
        rowcount=2
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def execute(self,*args):self.batch=rows
        def fetchmany(self,n):
            batch,self.batch=self.batch[:n],self.batch[n:]
            return batch
        def copy(self,sql):
            assert sql.startswith('COPY ')
            return self
        def write_row(self,value):transferred.append(value)
    class Connection:
        info=SimpleNamespace(backend_pid=999)
        def cursor(self,**kwargs):return Cursor()
        def execute(self,query):
            commands.append(query)
            if query=='COMMIT' and fault=='lost_commit':raise ConnectionError
        def close(self):pass
    class Worker(Control):
        directory=tmp_path
        cancelled=threading.Event()
        def send(self,event):events.append(event)
        def permission(self,kind,node):
            permissions.append(kind)
            if fault=='deny_commit':raise ExecutionError('cancelled')
    def connect(*args):
        if fault=='target_unavailable' and any(e['type']=='validated' for e in events):
            raise ExecutionError('connection_error')
        return Connection()
    monkeypatch.setattr(runtime,'connect',connect)
    monkeypatch.setattr(runtime,'begin',lambda *args,**kwargs:None)
    monkeypatch.setattr(runtime,'inspect',lambda *args,**kwargs:None)
    def authorize(k,fp):
        if fault=='deny_grant':raise ExecutionError('target_forbidden')
    exchange=Exchange(jobs,identity,authorize,lambda *args:None,lambda k,c:reply(jobs,k,c))
    payload=dict(specification=s,run_id=key,sources={s['physical_plan']['source_ids'][0]:{}})
    worker=Worker()
    result=runtime.execute(payload,worker,exchange=exchange)
    if getattr(worker,'duck',None):worker.duck.close()
    assert commands.count('COMMIT')==int(fault in ('ok','lost_commit')),result
    if fault=='target_unavailable':
        assert not transferred and result['error_code']=='connection_error'
        assert not any(e['type']=='target' for e in events)
    elif fault=='deny_grant':assert transferred==[] and result['error_code']=='target_forbidden'
    else:assert transferred==rows
    if fault=='lost_commit':assert result['state']=='IN_DOUBT'
    if fault=='ok':
        assert permissions==['commit_intent','outcome']
        assert result['state']=='SUCCEEDED' and 'error_code' not in result
    if fault=='deny_commit':
        assert permissions==['commit_intent']
        assert result['outcomes'][0]['state']=='ROLLED_BACK'
    jobs.db.close()
