from pathlib import Path
import runpy
import struct
from uuid import uuid4
import pytest
from dataflow_manager.execution.distributed import binding,confirm,change
from dataflow_manager.execution.domain import ExecutionError,digest
from dataflow_manager.execution.exchange import describe
from dataflow_manager.execution.transfer import blocks

base=runpy.run_path(str(Path(__file__).with_name('test_completion.py')))
root=base['ROOT']
limits=base['limits']
rows=base['rows']


def test_admission():
    spec=base['spec']()['distributed']
    spec['plan']['engine']['cluster']='demo'
    spec['fingerprint']=digest(spec['plan'])
    run=uuid4()
    fixed=binding(spec,run)
    decision={k:fixed[k] for k in ('cluster','operation','sources','fingerprint')}
    for bad in (None,dict(decision,cluster='other'),dict(decision,sources=[])):
        with pytest.raises(ExecutionError,match='target_confirmation_required'):confirm(spec,run,bad)
    with pytest.raises(ExecutionError,match='resource_limit'):confirm(spec,run,decision)
    fixed.update(export_authorized=True)
    prior=change(fixed,dict(phase='INTENT',digest=fixed['fingerprint']))
    prior=change(prior,dict(phase='SUBMIT_INTENT',digest='a'*64))
    with pytest.raises(ExecutionError):change(prior,dict(phase='VERIFIED',digest='a'*64))
    got=change(prior,dict(phase='OBSERVE',observation=dict(operation=run.hex,state='RUNNING',revision=2,shuffle_read=44)))
    assert got['shuffle_read']=='44'
    with pytest.raises(ExecutionError):change(got,dict(phase='OBSERVE',observation=dict(operation=run.hex,state='RUNNING',revision=1)))


def test_driver_files(tmp_path,monkeypatch):
    monkeypatch.syspath_prepend(str(root/'gateway'))
    driver=runpy.run_path(str(root/'gateway/lifecycle.py'))
    directory=tmp_path/'registry'
    mount=tmp_path/'mount'
    for d in (directory,mount):d.mkdir(mode=0o700)
    jobs=base['make'](directory)
    remote=base['spec']()['distributed']
    fp=remote['fingerprint']
    key=uuid4().hex
    jobs.register(key,remote['plan'],fp)
    schema=remote['plan']['steps'][0]['schema']
    m=describe(rows,schema,limits,key,fp)
    scratch=dict(bytes=1048576)
    jobs.reserve(key,'scratch',scratch)
    jobs.reserve(key,'in-0',m)
    data=next(blocks(rows,schema,limits))[0]
    jobs.store.put(key,'in-0',0,data)
    jobs.submit(key,fp,digest([fp,[m],scratch]))
    peer=jobs.peer()
    assert peer.db is not jobs.db and peer.registry.timers is jobs.registry.timers
    assert peer.status(key)['state']=='ACCEPTED'
    peer.db.close()
    d=driver['Driver'](jobs,key,mount)
    with pytest.raises(ValueError):d.run(Path('none'),None)
    jobs.registry.claim_launch(key,fp)
    with pytest.raises(ValueError):jobs.registry.claim_launch(key,fp)
    assert d.stage()['input_rows']==2
    jobs.registry.advance(key,1,'RUNNING','app-01-2')
    raw=b'APP app-01-2 0\nJOB 5 10\nTASK 7 0 42 1 32 12 3 4 20\n'
    (mount/'events').write_bytes(raw)
    info=driver['telemetry'](raw)
    assert info['tasks']==1 and info['shuffle_read']==32 and info['executor_id']=='1'
    assert info['spark_job_id']=='5'
    jobs.registry.report(key,info)
    revision=jobs.registry.read(key)['revision']
    jobs.registry.report(key,info)
    assert jobs.registry.read(key)['revision']==revision
    (mount/'attempts/0-0-42').write_bytes(data)
    marks=struct.pack('>iiiqii',1,0,0,42,len(data),2)+bytes.fromhex(m['blocks'][0]['sha256'])
    (mount/'receipts').write_bytes(marks+struct.pack('>iiqii',0,-1,42,1,2))
    assert d.finish('app-01-2',1)['output_rows']==2
    assert jobs.block(key,fp,0)==data
    from types import SimpleNamespace
    guard=SimpleNamespace(fence=lambda *_:None,stopped=lambda *_:True,released=lambda *_:False)
    with pytest.raises(ValueError):driver['retire'](jobs,key,guard)
    jobs.cancel(key)
    with pytest.raises(ValueError):driver['retire'](jobs,key,guard)
    guard.released=lambda *_:True
    driver['supervise'](jobs,key,None,guard)
    driver['supervise'](jobs,key,None,guard)
    assert jobs.db.execute('SELECT digest FROM fenced WHERE op=?',(key,)).fetchone()[0]==fp
    jobs.db.close()
