"""Real target transactions with narrowly scoped, explicit failure injection."""
import asyncio
from copy import deepcopy
import os
import signal
import sys
from uuid import UUID,uuid4

from live_support import Harness,require
from scenarios import source,edge,column,attr,append_target
from dataflow_manager.execution.domain import ExecutionError


def simple(binding,target):
    g={'format_version':1,'nodes':[source('s',binding)],'edges':[]}
    return append_target(g,'s',target,{c['name']:attr('s:'+c['id']) for c in binding['columns'] if any(t['name']==c['name'] for t in target['columns'])})


async def main():
    h=Harness('faults');await h.start();original=h.controller.callback
    async def execute(name,g,*,expected='FAILED',code=None,hook=None,limits=None,strategy='auto'):
        fired=False
        def intercept(identifier,spec):
            base=original(identifier,spec)
            async def receive(event):
                nonlocal fired
                if hook is not None:
                    try:handled=await hook(identifier,event,base)
                    except ExecutionError:fired=True;raise
                    if handled is not None:fired=True;return handled
                return await base(event)
            return receive
        h.controller.callback=intercept
        try:result=await h.run(g,limits=limits,strategy=strategy)
        finally:h.controller.callback=original
        h.report[name]={k:result[k] for k in ('id','state','error_code','metrics','cleanup_confirmed')};h.save()
        require(result['state']==expected,name+'_STATE')
        if code:require(result['error_code']==code,name+'_CODE')
        require(result['cleanup_confirmed'],name+'_CLEANUP')
        h.passed(name,injection_fired=fired,expected_state=expected)
        return result
    try:
        data=h.fixture(h.pg14,['CREATE TABLE etl.data(id integer PRIMARY KEY,label text)',"INSERT INTO etl.data VALUES(1,'one'),(2,'two')"])
        b=data['bindings']['data']
        target=h.fixture(h.pg18,['CREATE TABLE etl.data(id integer PRIMARY KEY,label text CHECK(label<>\'two\'))'],write=True)
        await execute('constraint_failure_confirmed_rollback',simple(b,target['bindings']['data']),code='constraint_error')
        require(h.rows(target,'SELECT id,label FROM etl.data')==[],'CONSTRAINT_ATOMICITY')
        target=h.fixture(h.pg18,['CREATE TABLE etl.parent(id integer PRIMARY KEY)',
            'CREATE TABLE etl.data(id integer PRIMARY KEY,label text,FOREIGN KEY(id) REFERENCES etl.parent(id) DEFERRABLE INITIALLY DEFERRED)'],write=True)
        await execute('deferred_constraint_commit_rejection_rollback',simple(b,target['bindings']['data']),code='constraint_error')
        require(h.rows(target,'SELECT id,label FROM etl.data')==[],'DEFERRED_CONSTRAINT_ATOMICITY')

        # Two independent target transactions; first commit remains after the
        # second fails. All branches were extracted/checked before any load.
        target=h.fixture(h.pg18,['CREATE TABLE etl.good(id integer PRIMARY KEY,label text)',"CREATE TABLE etl.bad(id integer PRIMARY KEY,label text CHECK(label<>'two'))"],write=True)
        g=simple(b,target['bindings']['good'])
        mapping=next(n for n in g['nodes'] if n['type']=='Mapping');t=next(n for n in g['nodes'] if n['type']=='Target')
        mapping['id']='a_mapping';t['id']='a_target';g['edges']=[edge('s','a_mapping'),edge('a_mapping','a_target')]
        other=simple(b,target['bindings']['bad'])
        other['nodes']=[n for n in other['nodes'] if n['type']!='Source']
        other['nodes'][0]['id']='z_mapping';other['nodes'][1]['id']='z_target'
        g['nodes']+=other['nodes'];g['edges']+=[edge('s','z_mapping'),edge('z_mapping','z_target')]
        result=await execute('multiple_targets_partial',g,expected='PARTIAL',code='constraint_error')
        require(h.rows(target,'SELECT id,label FROM etl.good ORDER BY id')==[(1,'one'),(2,'two')],'PARTIAL_PRESERVES_COMMIT')
        require(h.rows(target,'SELECT id,label FROM etl.bad')==[],'PARTIAL_ROLLBACK_OTHER_TARGET')

        target=h.fixture(h.pg18,['CREATE TABLE etl.data(id integer PRIMARY KEY,label text)'],write=True)
        slow=h.fixture(h.pg14,["CREATE VIEW etl.data AS SELECT 1::integer AS id,'slow'::text AS label FROM pg_sleep(10)"])
        async def before_commit(identifier,event,base):
            if event['type']=='target' and event['state']=='COMMITTING':
                await base(event);await h.controller.cancel(identifier);return True
        result=await execute('cancel_before_commit_confirmed_rollback',simple(b,target['bindings']['data']),expected='CANCELLED',code='cancelled',hook=before_commit)
        require(h.rows(target,'SELECT id,label FROM etl.data')==[],'CANCEL_NO_TARGET_ROWS')

        # Actual COMMIT succeeds, but parent loses its notification. The engine
        # must preserve uncertainty and prohibit admission/retry after restart.
        target=h.fixture(h.pg18,['CREATE TABLE etl.data(id integer PRIMARY KEY,label text)'],write=True)
        async def lose_commit(identifier,event,base):
            if event['type']=='target' and event['state']=='COMMITTED':raise ExecutionError('execution_unavailable')
        result=await execute('lost_commit_confirmation',simple(b,target['bindings']['data']),expected='IN_DOUBT',hook=lose_commit)
        rid=UUID(result['id'])
        require(h.rows(target,'SELECT id,label FROM etl.data ORDER BY id')==[(1,'one'),(2,'two')],'ACTUAL_COMMIT_DESPITE_LOST_CONFIRMATION')
        require(result['metrics']['rows_committed_unknown_targets']==1,'UNKNOWN_METRIC')
        try:await h.controller.prepare(UUID(result['pipeline_id']) if 'pipeline_id' in result else h.pipeline_ids[-1],1)
        except ExecutionError as error:require(error.code=='recovery_required','RECOVERY_ADMISSION')
        else:raise RuntimeError('RECOVERY_BARRIER_BYPASSED')
        await h.controller.shutdown();await h.start();original=h.controller.callback
        require((await h.controller.db('read',rid))['state']=='IN_DOUBT' and h.controller.blocked,'RESTART_PRESERVES_DOUBT')
        resolved=await h.controller.resolve(rid,str(rid),[{'node_id':'target','state':'COMMITTED','rows_committed':2}],True)
        require(resolved['state']=='SUCCEEDED' and not h.controller.blocked,'OPERATOR_ATTESTATION')
        require((await h.controller.db('targets',rid))[0]['verification']=='operator_attestation','ATTESTATION_DISTINCT_FROM_ENGINE')
        h.passed('restart_recovery_barrier_manual_commit_attestation',no_automatic_retry=True)

        target=h.fixture(h.pg18,['CREATE TABLE etl.data(id integer PRIMARY KEY,label text)'],write=True)
        async def kill_worker(identifier,event,base):
            if event['type']=='stage' and event['state']=='RUNNING':
                await base(event);os.killpg(h.controller.runner.process.pid,signal.SIGKILL);return True
        await execute('worker_crash_before_target',simple(slow['bindings']['data'],target['bindings']['data']),hook=kill_worker,code='worker_failed')
        require(h.rows(target,'SELECT * FROM etl.data')==[],'CRASH_NO_WRITES')
    finally:await h.close()
    print('PASS real transaction constraint/partial/cancel/commit-unknown/recovery/worker crash scenarios and cleanup')


if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as error:
        print('FAULTS_FAILED '+(str(error) if isinstance(error,RuntimeError) else type(error).__name__),file=sys.stderr);sys.exit(1)
