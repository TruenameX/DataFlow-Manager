import asyncio
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
import duckdb
from dataflow_manager.execution.domain import ExecutionError,Limits
from dataflow_manager.execution.external import service_destination
from dataflow_manager.execution.profile import check_cast,check_expression,local_type
from dataflow_manager.execution.runtime import connection_store,_insert
from dataflow_manager.execution.values import target_value,to_local
from dataflow_manager.execution.runner import ExecutionRunner
from dataflow_manager.pipelines.compiler import _alias


def test_exact_target_conversion_before_materialization_and_canonical_keys(tmp_path):
    integer={'id':'key','data_type':'integer','nullable':False}
    with pytest.raises(ExecutionError,match='conversion_error'):target_value(Decimal('1.5'),integer)
    with pytest.raises(ExecutionError,match='unsupported_profile'):check_cast('numeric(12,2)','integer')
    db=connection_store(tmp_path,Limits())
    try:
        db.execute('CREATE TABLE checked ("'+_alias('key')+'" INTEGER)')
        rows=[(target_value(v,integer),) for v in ('01','1')]
        _insert(db,'checked',[integer],rows)
        assert db.execute('SELECT 1 FROM checked GROUP BY "'+_alias('key')+'" HAVING COUNT(*)>1').fetchone()==(1,)
        with pytest.raises(duckdb.Error):db.execute("SELECT * FROM read_csv('missing.csv')")
        with pytest.raises(duckdb.Error):db.execute('SET enable_external_access = true')
    finally:db.close()


def test_decimal_canonicalization_has_no_context_rounding():
    columns=[{'id':'amount','data_type':'numeric','nullable':False}]
    for raw in ('1'+'0'*100+'1','1.000','1.00','-0.00','0.00000000000000000000000000000000000000001'):
        original=Decimal(raw)
        text=to_local((target_value(original,columns[0]),),columns,numeric_text=True)[0]
        assert Decimal(text)==original
    assert to_local((Decimal('1.00'),),columns,numeric_text=True)==to_local((Decimal('1.0'),),columns,numeric_text=True)


def test_boolean_concat_is_postgres_only_instead_of_different_text():
    expression={'kind':'call','name':'CONCAT','args':[{'kind':'literal','data_type':'boolean','value':True},
        {'kind':'literal','data_type':'text','value':'X'}]}
    check_expression(expression,{},local=False)
    with pytest.raises(ExecutionError,match='unsupported_profile'):check_expression(expression,{},local=True)


def test_decimal_literals_and_parse_casts_never_silently_round():
    assert local_type('numeric','1e3')=='DECIMAL(4,0)'
    for after in ('numeric(12,2)','timestamp(0) without time zone'):
        with pytest.raises(ExecutionError,match='unsupported_profile'):check_cast('text',after)
    with pytest.raises(ExecutionError,match='unsupported_profile'):
        check_expression({'kind':'literal','data_type':'numeric','value':1.2345678901234567},{},local=False)


def test_watchdog_probe_timeout_aborts_instead_of_silently_disabling_limits(monkeypatch,tmp_path):
    import subprocess
    async def scenario():
        killed=asyncio.Event()
        class Input:
            def write(self,data):pass
            async def drain(self):pass
            def close(self):pass
        class Output:
            async def readline(self):await killed.wait();return b''
        child=SimpleNamespace(pid=43211,returncode=None,stdin=Input(),stdout=Output())
        async def wait():await killed.wait();return child.returncode
        child.wait=wait
        async def spawn(*args,**kwargs):return child
        def terminate(pid,sig):child.returncode=-9;killed.set()
        def stalled(*args,**kwargs):raise subprocess.TimeoutExpired('ps',2)
        monkeypatch.setattr(asyncio,'create_subprocess_exec',spawn)
        monkeypatch.setattr('dataflow_manager.execution.runner.os.killpg',terminate)
        monkeypatch.setattr(subprocess,'run',stalled)
        runner=ExecutionRunner(tmp_path)
        async def callback(event):return True
        result=await asyncio.wait_for(runner.run({'run_id':str(uuid4()),'mode':'execute',
            'specification':{'physical_plan':{'limits':Limits.parse({'deadline_seconds':120,'disk_mb':1}).json()}}},callback),6)
        assert result['error_code']=='cleanup_failed' and result['cleanup_confirmed'] and child.returncode==-9
    asyncio.run(scenario())


@pytest.mark.parametrize('guard_host',['localhost','127.0.0.1','::1'])
@pytest.mark.parametrize('address',['127.0.0.1','::1'])
def test_service_database_cannot_be_used_through_loopback_alias(guard_host,address):
    source={'host':'another-local-name','port':6543,'database':'service'}
    destination=SimpleNamespace(hostaddr=address)
    assert service_destination(source,destination,{'host':guard_host,'port':6543,'database':'service'})
    assert not service_destination(source,destination,{'host':guard_host,'port':6543,'database':'external'})


def test_repeated_cancel_during_spawn_keeps_owner_until_reaped(monkeypatch,tmp_path):
    async def scenario():
        spawning=asyncio.Event();release=asyncio.Event();reaping=asyncio.Event();reap=asyncio.Event()
        child=SimpleNamespace(pid=43210,returncode=None,stdin=None)
        async def wait():
            reaping.set();await reap.wait();child.returncode=-9;return -9
        child.wait=wait
        async def spawn(*args,**kwargs):
            spawning.set();await release.wait();return child
        killed=[]
        monkeypatch.setattr(asyncio,'create_subprocess_exec',spawn)
        monkeypatch.setattr('dataflow_manager.execution.runner.os.killpg',lambda pid,sig:killed.append(pid))
        runner=ExecutionRunner(tmp_path)
        async def callback(event):return True
        task=asyncio.create_task(runner.run({'run_id':str(uuid4()),'mode':'execute','specification':{'physical_plan':{'limits':Limits.parse({'disk_mb':1}).json()}}},callback))
        await asyncio.wait_for(spawning.wait(),1)
        task.cancel();await asyncio.sleep(0);task.cancel();await asyncio.sleep(0)
        assert not task.done()
        release.set();await asyncio.wait_for(reaping.wait(),1)
        for _ in range(3):task.cancel();await asyncio.sleep(0)
        assert not task.done() and not runner.cleanup_confirmed
        reap.set()
        with pytest.raises(asyncio.CancelledError):await task
        assert killed==[child.pid] and runner.cleanup_confirmed and not list(tmp_path.iterdir())
    asyncio.run(scenario())
