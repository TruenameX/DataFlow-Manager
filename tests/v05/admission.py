"""Real admission/ownership, immutable history and concurrent configuration guards."""
import asyncio
import json
import sys
import subprocess
from uuid import UUID,uuid4
from psycopg import sql
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from live_support import Harness,require
from faults import simple
from dataflow_manager.execution.controller import ExecutionController
from dataflow_manager.execution.domain import ExecutionError


async def main():
    h=Harness('admission');await h.start()
    try:
        slow=h.fixture(h.pg14,["CREATE VIEW etl.data AS SELECT 1::integer AS id,'slow'::text AS label FROM pg_sleep(8)"])
        dst=h.fixture(h.pg18,['CREATE TABLE etl.data(id integer PRIMARY KEY,label text)'],write=True)
        graph=simple(slow['bindings']['data'],dst['bindings']['data'])
        ready=[]
        for _ in range(6):
            record=await h.run(graph,start=False);require(record['state']=='READY','PREPARATIONS_READY');ready.append(UUID(record['id']))
        first=ready[0];await h.controller.launch(first,uuid4(),['target'],True)
        for _ in range(200):
            if any(n['state']=='RUNNING' for n in await h.controller.db('nodes',first)):break
            await asyncio.sleep(.05)
        else:raise RuntimeError('ACTIVE_READING')
        for rid in ready[1:5]:await h.controller.launch(rid,uuid4(),['target'],True)
        try:await h.controller.launch(ready[5],uuid4(),['target'],True)
        except ExecutionError as error:require(error.code=='execution_busy','QUEUE_CAPACITY')
        else:raise RuntimeError('UNBOUNDED_QUEUE')
        result=await h.controller.cancel(ready[1]);require(result['state']=='CANCELLED','WAITING_CANCEL')
        await h.controller.launch(ready[5],uuid4(),['target'],True)
        for rid in ready:
            await h.controller.cancel(rid)
        for rid in ready:
            record=await h.wait(rid,{'CANCELLED','FAILED'});require(record['state']=='CANCELLED','QUEUE_CLEAN_CANCEL')
        require(h.rows(dst,'SELECT * FROM etl.data')==[],'QUEUED_NOT_EXECUTED')
        h.passed('one_active_queue4_capacity_and_waiting_cancel',queued=4)

        competing=ExecutionController(h.engine,h.factory,root=h.pg18.private/'competing',key=h.key,policy=h.controller.policy,ca_file=str(h.ca),service_guard=h.controller.service_guard)
        try:await competing.start()
        except ExecutionError:pass
        else:
            await competing.shutdown();raise RuntimeError('SECOND_EXECUTION_OWNER')
        await asyncio.to_thread(h.controller.lease.check);h.passed('single_api_advisory_owner')

        # A digest plus database trigger protects the actual frozen JSON, not
        # merely the HTTP contract. Test role may update control columns only.
        frozen=await h.controller.db('specification',first)
        try:
            with h.engine.begin() as conn:conn.execute(text("UPDATE public.execution_runs SET specification=specification || jsonb_build_object('tamper',true) WHERE id=:id"),{'id':first})
        except DBAPIError as error:require(getattr(error.orig,'sqlstate',None)=='55000','IMMUTABLE_TRIGGER_CODE')
        else:raise RuntimeError('IMMUTABLE_SPEC_MODIFIED')
        require(await h.controller.db('specification',first)==frozen,'IMMUTABLE_SPEC_CONTENT')
        require(all(secret not in json.dumps(frozen) for secret in (h.key,slow['password'],dst['password'])),'HISTORY_NO_CREDENTIALS')
        h.passed('database_immutable_specification_and_no_credentials')

        # Prepare succeeds while live; loss of source availability afterwards
        # fails the launch's repeated preflight without target effects.
        prepared=await h.run(graph,start=False);rid=UUID(prepared['id'])
        with h.pg14.connect(h.pg14.database) as admin:admin.execute(sql.SQL('ALTER DATABASE {} ALLOW_CONNECTIONS false').format(sql.Identifier(slow['database'])))
        try:
            await h.controller.launch(rid,uuid4(),['target'],True)
            result=await h.wait(rid,{'FAILED','IN_DOUBT'})
            require(result['state']=='FAILED' and result['error_code']=='connection_error','SOURCE_UNAVAILABLE')
        finally:
            with h.pg14.connect(h.pg14.database) as admin:admin.execute(sql.SQL('ALTER DATABASE {} ALLOW_CONNECTIONS true').format(sql.Identifier(slow['database'])))
        h.passed('source_unavailable_after_preparation_no_target_effects')

        original=h.controller.callback
        for kind in ('patch','delete','revoke'):
            data=h.fixture(h.pg14,['CREATE TABLE etl.data(id integer PRIMARY KEY,label text)',"INSERT INTO etl.data VALUES(1,'one')"])
            target=h.fixture(h.pg18,['CREATE TABLE etl.data(id integer PRIMARY KEY,label text)'],write=True)
            graph=simple(data['bindings']['data'],target['bindings']['data']);fired=False
            def intercept(identifier,spec):
                base=original(identifier,spec)
                async def receive(event):
                    nonlocal fired
                    answer=await base(event)
                    if not fired and event['type']=='target' and event['state']=='COMMITTING':
                        fired=True
                        if kind=='patch':h.sources.update(data['source_id'],{'name':'Changed '+uuid4().hex})
                        elif kind=='delete':h.sources.delete(data['source_id'])
                        else:
                            grants=await h.controller.db('grants')
                            grant=next(g for g in grants if g['source_id']==str(target['source_id']))
                            await h.controller.db('revoke',UUID(grant['id']),write=True)
                    return answer
                return receive
            h.controller.callback=intercept
            try:result=await h.run(graph)
            finally:h.controller.callback=original
            expected={'patch':'source_changed','delete':'source_missing','revoke':'target_forbidden'}[kind]
            require(fired and result['state']=='FAILED' and result['error_code']==expected,'CONCURRENT_'+kind)
            require(h.rows(target,'SELECT * FROM etl.data')==[],'CONCURRENT_NO_COMMIT')
            outcomes=await h.controller.db('targets',UUID(result['id']));require(outcomes[0]['state']=='ROLLED_BACK','CONCURRENT_ROLLBACK')
            plan=await h.controller.plan(UUID(result['id']))
            require(plan['connections'][str(data['source_id'])]['database']==data['database'],'FROZEN_ENDPOINT_AFTER_CHANGE')
            h.passed('concurrent_'+kind+'_denies_commit_preserves_history')
        # A changed root must never masquerade as cleanup of the old workspace.
        original_controller=h.controller
        record=await h.run(graph,start=False)
        # Harness.run explicitly grants this synthetic destination again.
        if record['state']!='READY':raise RuntimeError('ROOT_PREPARATION_READY')
        identifier=UUID(record['id']);await original_controller.cancel(identifier)
        await original_controller.shutdown();h.controller=None
        nonce=str(uuid4());directory=original_controller.root/nonce;directory.mkdir(mode=0o700)
        marker=directory/'synthetic-marker';marker.write_text('synthetic temporary fixture')
        dead=subprocess.Popen([sys.executable,'-c','pass'],env={'PATH':'/usr/bin:/bin'});await asyncio.to_thread(dead.wait)
        (directory/'owner.json').write_text(json.dumps({'run_id':str(identifier),'nonce':nonce,'pid':dead.pid}))
        await original_controller.db('update',identifier,cleanup_confirmed=False,worker_nonce=nonce,worker_pid=dead.pid,write=True)
        wrong=ExecutionController(h.engine,h.factory,root=original_controller.root.parent/('changed_'+uuid4().hex),key=h.key,
            policy=original_controller.policy,ca_file=str(h.ca),service_guard=original_controller.service_guard)
        h.controller=wrong;await wrong.start()
        require(wrong.blocked and marker.is_file(),'CHANGED_ROOT_BARRIER')
        require(not (await wrong.db('read',identifier))['cleanup_confirmed'],'CHANGED_ROOT_NOT_CLEAN')
        try:await wrong.resolve(identifier,str(identifier),[{'node_id':'target','state':'NOT_STARTED','rows_committed':None}],True)
        except ExecutionError as error:require(error.code=='recovery_required','RESTORE_ORIGINAL_ROOT')
        else:raise RuntimeError('CHANGED_ROOT_RESOLUTION_ALLOWED')
        await wrong.shutdown();h.controller=None
        restored=ExecutionController(h.engine,h.factory,root=original_controller.root,key=h.key,
            policy=original_controller.policy,ca_file=str(h.ca),service_guard=original_controller.service_guard)
        h.controller=restored;await restored.start()
        require(not restored.blocked and not directory.exists() and (await restored.db('read',identifier))['cleanup_confirmed'],'ORIGINAL_ROOT_CLEANUP')
        h.passed('changed_workspace_root_cannot_claim_cleanup_then_restore')
    finally:await h.close()
    print('PASS queue/admission, ownership, immutable history, unavailable source, concurrent changes and root recovery')


if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as error:
        print('ADMISSION_FAILED '+(str(error) if isinstance(error,RuntimeError) else type(error).__name__),file=sys.stderr);sys.exit(1)
