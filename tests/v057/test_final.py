"""FIN admission is explicit, registry recovery never initializes storage."""
import runpy
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from dataflow_manager.execution.distributed import EngineeringAdmission,confirm
from dataflow_manager.execution.domain import ExecutionError,digest

gateway=Path(__file__).parents[2]/'gateway'
Registry=runpy.run_path(str(gateway/'service.py'))['Registry']
storage=runpy.run_path(str(gateway/'storage.py'))


@pytest.mark.parametrize('damage',['missing','truncate','corrupt','foreign','schema','intact'])
def test_replacement(tmp_path,damage):
    key,owner=uuid4().hex,'b'*64
    directory=tmp_path/'registry'
    scratch=tmp_path/'blocks'
    for folder in (directory,scratch):folder.mkdir(mode=0o700)
    db=Registry(directory,owner=owner,initialize=True)
    jobs=storage['Jobs'](storage['Spool'](db,1024,scratch=scratch),None,None)
    db.register(key,'f'*64,60)
    db.advance(key,0,'ACCEPTED')
    db.claim_launch(key,'f'*64)
    db.advance(key,1,'RUNNING','app-01-2')
    with db.db:
        db.db.execute('INSERT INTO chunks VALUES(?,?,?,?)',(key,'in-0',0,b'input'))
        assert not db.db.execute("SELECT 1 FROM main.sqlite_master WHERE name='chunks'").fetchone()
        assert jobs.store.get(key,'in-0',0)==b'input'
        if damage=='schema':db.db.execute('DROP TABLE deliveries')
    db.db.close()
    path=directory/'jobs.sqlite'
    if damage=='missing':path.unlink()
    if damage=='truncate':path.write_bytes(b'')
    if damage=='corrupt':path.write_bytes(b'corrupt')
    if damage=='foreign':owner='c'*64
    if damage!='intact':
        with pytest.raises((ValueError,sqlite3.Error)):Registry(directory,owner=owner)
        if damage=='missing':assert not path.exists()
        return
    recovered=Registry(directory,owner=owner)
    try:
        assert recovered.status(key)['state']=='UNKNOWN'
        assert recovered.read(key)['application_id']=='app-01-2'
        with pytest.raises(ValueError):recovered.claim_launch(key,'f'*64)
    finally:recovered.db.close()


def test_commissioned_operation(tmp_path):
    service=dict(host='127.0.0.1',port=55432,database='dfm_service')
    ctl=SimpleNamespace(root=tmp_path,service_guard=service)
    engine=dict(cluster='demo',endpoint='https://127.0.0.1:8443')
    plan=dict(engine=engine,limits=dict(threads=2))
    remote=dict(plan=plan,fingerprint=digest(plan),sources=['s'])
    key=uuid4()
    consent=dict(operation=key.hex,cluster='demo',sources=['s'],fingerprint=digest(plan))
    with pytest.raises(ExecutionError):confirm(remote,key,consent)
    profile=EngineeringAdmission(engine=engine,fingerprint=digest(plan),service=service,workspace=tmp_path,
        deadline=int(time.time())+60,verify=lambda k,f:True,operation=key.hex,limits=plan['limits'])
    with pytest.raises(ExecutionError):profile.permit(ctl,remote,uuid4())
    permit=profile.permit(ctl,remote,key)
    with pytest.raises(ExecutionError):confirm(remote,key,None,permit)
    assert confirm(remote,key,consent,permit)['scope']=='isolated_engineering'
    profile.end=0
    with pytest.raises(ExecutionError):profile.permit(ctl,remote,key)
