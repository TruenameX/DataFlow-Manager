"""Interrupt one owned worker at a durable publication checkpoint and restart its owner."""
import asyncio
import json
import sys
import traceback
from uuid import uuid4,UUID
from pathlib import Path
from live import Harness,Stand,HERE,simple
from dataflow_manager.execution.domain import ExecutionError


async def main(uid):
    stand=Stand(uid)
    stand.database='fault_'+uuid4().hex[:16]
    with stand.connect('postgres') as db:db.execute('CREATE DATABASE '+stand.database+' OWNER app054')
    h=Harness(stand)
    report={'stand':uid,'service_db':stand.database,'fixture':h.uid}
    try:
        await h.start()
        h.seed()
        h.register('local_fs',{'root':'demo'}, {},'none')
        left=h.file('local_fs','people.csv','csv')
        right=h.file('local_fs','fault/','parquet')
        graph=simple(left,right)
        try:await h.run(graph,grant=False)
        except ExecutionError as e:assert e.code=='target_forbidden'
        else:raise AssertionError
        report['denied_without_grant']=True
        run=await h.run(graph,start=False)
        assert run['state']=='READY'
        rid=UUID(run['id'])
        try:await h.controller.launch(rid,uuid4(),['target'],False)
        except ExecutionError as e:assert e.code=='target_confirmation_required'
        else:raise AssertionError
        report['denied_without_confirmation']=True
        await h.controller.cancel(rid)
        assert (await h.wait(rid,{'CANCELLED'}))['cleanup_confirmed']
        assert not (h.root/'fault').exists()
        report['cancelled_before_launch']=True
        run=await h.run(graph,start=False)
        rid=UUID(run['id'])
        (h.root/'people.csv').write_text('id,name\n8,drift\n')
        await h.controller.launch(rid,uuid4(),['target'],True)
        failed=await h.wait(rid,{'FAILED','SUCCEEDED'})
        assert failed['state']=='FAILED' and not (h.root/'fault').exists()
        report['changed_after_prepare']='rejected'
        graph=simple(h.file('local_fs','extra.csv','csv'),right)
        callback=h.controller.callback
        def wrap(identifier,spec):
            receive=callback(identifier,spec)
            async def fault(event):
                accepted=await receive(event)
                if event['type']=='checkpoint':
                    worker=h.controller.runner
                    assert worker.run_id==str(identifier) and worker.process.returncode is None
                    worker.process.kill()
                    report['interrupted_at']='first_part_checkpoint'
                return accepted
            return fault
        h.controller.callback=wrap
        result=await h.run(graph)
        assert result['state']=='IN_DOUBT' and result['cleanup_confirmed']
        report.update(run=result['id'],outcome=result['state'],local_reaped=True)
        await h.controller.shutdown()
        h.controller=None
        await h.start()
        assert h.controller.blocked
        try:await h.controller.admit()
        except ExecutionError as e:assert e.code=='recovery_required'
        else:raise AssertionError
        assert len(list(h.root.rglob('fault/**/*.parquet')))==1 and not list(h.root.rglob('_manifest.json'))
        report.update(after_restart='admission blocked',confirmed_parts=1,manifest=False,replay=False)
        (HERE/'fault-results.json').write_text(json.dumps(report,indent=2)+'\n')
        print('PASS fault and restart')
    finally:
        if h.controller:await h.controller.shutdown()
        h.engine.dispose()


if __name__=='__main__':
    try:asyncio.run(main(sys.argv[1]))
    except Exception as exc:
        print(type(exc).__name__,getattr(exc,'code',''),[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)])
        sys.exit(1)
