"""Negative controls at the exact admission, publication and monitoring boundaries."""
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import runpy
import sqlite3

import pytest
from dataflow_manager.execution.backends import IncompatibleNode,compile_steps
from dataflow_manager.execution.distributed import change
from dataflow_manager.execution.domain import ExecutionError,digest
from dataflow_manager.execution.repository import run_read,now
from dataflow_manager.execution.spark import SparkBackend,OPS
from dataflow_manager.execution.exchange import describe
from dataflow_manager.execution.transfer import blocks

base=runpy.run_path(str(Path(__file__).with_name('test_completion.py')))


def prepared(directory):
    j=base['make'](directory)
    remote=base['spec']()['distributed']
    fp,key=remote['fingerprint'],uuid4().hex
    j.register(key,remote['plan'],fp)
    schema=remote['plan']['steps'][0]['schema']
    rows,limits=base['rows'],base['limits']
    m=describe(rows,schema,limits,key,fp)
    scratch=dict(bytes=1048576)
    j.reserve(key,'scratch',scratch)
    j.reserve(key,'in-0',m)
    j.store.put(key,'in-0',0,next(blocks(rows,schema,limits))[0])
    return j,key,fp,digest([fp,[m],scratch])


@pytest.mark.parametrize('point',['submit','launch','delivery'])
def test_sqlite_full(tmp_path,point):
    j,key,fp,intent=prepared(tmp_path)
    try:
        if point!='submit':j.submit(key,fp,intent)
        if point=='delivery':
            j.registry.claim_launch(key,fp)
            base['reply'](j,key,None)
            seal=digest(j.result(key,fp))
        table={'submit':'plans','launch':'launches','delivery':'deliveries'}[point]
        operation='UPDATE' if point=='submit' else 'INSERT'
        j.db.execute('CREATE TABLE pressure(x BLOB)')
        j.db.execute(f'CREATE TRIGGER overflow BEFORE {operation} ON {table} BEGIN INSERT INTO pressure VALUES(zeroblob(131072)); END')
        j.db.execute('PRAGMA max_page_count='+str(j.db.execute('PRAGMA page_count').fetchone()[0]))
        with pytest.raises(sqlite3.DatabaseError) as err:
            if point=='submit':j.submit(key,fp,intent)
            elif point=='launch':j.registry.claim_launch(key,fp)
            else:j.claim_delivery(key,fp,seal)
        assert err.value.sqlite_errorcode==sqlite3.SQLITE_FULL
        assert j.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert not j.db.execute('SELECT * FROM deliveries').fetchone()
        if point!='delivery':assert not j.db.execute('SELECT * FROM launches').fetchone()
        if point=='submit':
            assert j.status(key)['state']=='REGISTERED'
            assert j.db.execute('SELECT intent FROM plans').fetchone()[0] is None
            with pytest.raises(ValueError):j.registry.claim_launch(key,fp)
    finally:j.db.close()


def test_stale_history():
    t=now()
    row=SimpleNamespace(pipeline_name='',version_number=1,state='RUNNING',error_code=None,cleanup_confirmed=False,
        id=uuid4(),pipeline_id=uuid4(),pipeline_version_id=uuid4(),specification_digest='a'*64,metrics={},
        readiness={'distributed':dict(updated=int(t.timestamp())-16,freshness='current')},
        created_at=t,updated_at=t,started_at=t,finished_at=None)
    assert run_read(row)['readiness']['distributed']['freshness']=='stale'
    assert row.readiness['distributed']['freshness']=='current'


@pytest.mark.parametrize('damage',['type','operation','targets'])
def test_incompatible_node(damage):
    s=base['spec']()
    graph,plan=s['definition'],s['physical_plan']
    if damage=='targets':plan['targets'].append({'node_id':'other'})
    if damage=='type':plan['stages'][0]['output_schema'][0]['data_type']='date'
    if damage=='operation':graph['nodes'][0]['type']='Distinct'
    with pytest.raises(IncompatibleNode) as exc:compile_steps(graph,plan)
    assert exc.value.node==('other' if damage=='targets' else 's')


def test_unknown_capability():
    b=SparkBackend.__new__(SparkBackend)
    b.call=lambda path:dict(operations=OPS+['unknown'],submission=False)
    with pytest.raises(ExecutionError,match='unsupported_profile'):b.capabilities()


@pytest.mark.parametrize('field',['application_id','job_id'])
def test_observation_switch(field):
    prior=dict(operation=uuid4().hex,job_id='job1',application_id='app-01-1',revision=4)
    changed={**prior,field:'other', 'revision':5,'state':'SUCCEEDED'}
    with pytest.raises(ExecutionError,match='execution_conflict'):
        change(prior,dict(phase='OBSERVE',observation=changed))


def test_unconfirmed_snapshot_cannot_continue(tmp_path):
    import io
    protocol=runpy.run_path(str(base['ROOT']/'gateway/durability.py'))
    j,*_=prepared(tmp_path)
    try:
        stream=io.BytesIO()
        sink=protocol['Checkpoint'](j.db,io.BytesIO(b'0'*32),stream)
        with pytest.raises(RuntimeError,match='registry_unconfirmed'):sink.sync()
        data=stream.getvalue()
        assert int.from_bytes(data[:4],'big')==len(data)-4
        with pytest.raises(RuntimeError,match='registry_unavailable'):sink.sync()
        assert stream.getvalue()==data
    finally:j.db.close()


def test_attempt_must_be_successful_even_when_empty():
    from struct import pack
    parse=base['storage']['receipts']
    def manifest(second):
        return pack('>i',2)+pack('>iiqii',0,-1,9,0,0)+pack('>iiqii',1,-1,second,0,0)
    assert parse(manifest(10),2,1024,successful={9,10})==[]
    for second in (9,11):
        with pytest.raises(ValueError):parse(manifest(second),2,1024,successful={9,10})


@pytest.mark.parametrize('claimed',[True,False])
def test_abort_unconsumed_seal(monkeypatch,claimed):
    import asyncio
    from dataflow_manager.execution import distributed,controller
    calls=[]
    run=uuid4()
    record={'readiness':{'distributed':dict(revision=5,application_id='app-01-1',claimed=claimed)}}
    class Remote:
        def close_missing(self,k,fp):
            return dict(revision=5,state='SUCCEEDED',application_id='app-01-1',cleanup='PENDING')
        def cancel(self,k):
            calls.append(k)
        def recover(self,k,fp):
            return dict(revision=6,state='SUCCEEDED',application_id='app-01-1',delivery_cancelled=True,cleanup='CONFIRMED')
    monkeypatch.setattr(distributed,'client_for',lambda *_:Remote())
    monkeypatch.setattr(controller,'fence',lambda *_:SimpleNamespace(**record))
    async def db(fn,**kwargs):
        return fn(SimpleNamespace(update=lambda k,**values:record.update(values)))
    ctl=SimpleNamespace(db=db,lease=SimpleNamespace(check=lambda:None,pid=1),owner=uuid4(),policy=[])
    spec={'distributed':{'fingerprint':'a'*64}}
    assert asyncio.run(controller.ExecutionController.remote_clean(ctl,run,spec,record))== (not claimed)
    assert calls==([] if claimed else [run.hex])
    assert record['readiness']['distributed']['claimed']==claimed


def test_global_count_rejected_before_submit_at_both_boundaries():
    s=base['spec']()
    graph,plan=s['definition'],s['physical_plan']
    graph['nodes'].insert(1,dict(id='agg',type='Aggregate',config=dict(
        group_by=[],aggregates=[dict(function='count',attribute='s:c1')])))
    graph['edges'].append(dict(source='s',target='agg',target_port='in'))
    plan['stages'].insert(1,dict(id='agg',output_schema=[dict(data_type='bigint',nullable=False)]))
    with pytest.raises(IncompatibleNode) as error:compile_steps(graph,plan)
    assert error.value.node=='agg'
    steps=[dict(op='Source',args=[],parents=[],schema=[['integer',False]]),
           dict(op='Aggregate',args=[[],[0]],parents=[0],schema=[['bigint',False]]),
           dict(op='Mapping',args=[0],parents=[1],schema=[['bigint',False]])]
    with pytest.raises(ValueError,match='unsupported_plan'):base['compile_steps'](steps)
