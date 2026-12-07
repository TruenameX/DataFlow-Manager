"""Real bounded-resource, authorization, drift and cancellation scenarios."""
import asyncio
from uuid import UUID,uuid4
from psycopg import sql
import sys
from live_support import Harness,require
from faults import simple
from scenarios import source,edge,column,attr,binary,literal,append_target
from dataflow_manager.execution.domain import ExecutionError


async def main():
    h=Harness('controls');await h.start()
    async def verify(name,g,*,state='FAILED',codes=(),strategy='auto',limits=None):
        result=await h.run(g,strategy=strategy,limits=limits)
        h.report[name]={k:result[k] for k in ('state','error_code','metrics','cleanup_confirmed')};h.save()
        require(result['state']==state,name+'_STATE')
        if codes:require(result['error_code'] in codes,name+'_CODE')
        require(result['cleanup_confirmed'],name+'_CLEANUP');h.passed(name)
        return result
    def target(ddl='id integer PRIMARY KEY,label text'):
        return h.fixture(h.pg18,['CREATE TABLE etl.data('+ddl+')'],write=True)
    def empty(fixture):require(h.rows(fixture,'SELECT * FROM etl.data')==[],'NO_TARGET_EFFECTS')
    try:
        data=h.fixture(h.pg14,['CREATE TABLE etl.data(id integer PRIMARY KEY,label text)'])
        dst=target();await verify('empty_input',simple(data['bindings']['data'],dst['bindings']['data']),state='SUCCEEDED');empty(dst)

        for strategy in ('postgres','local'):
            data=h.fixture(h.pg14,['CREATE TABLE etl.data(id numeric(12,2))','INSERT INTO etl.data VALUES(1.50)'])
            dst=target('id integer PRIMARY KEY')
            await verify('exact_conversion_'+strategy,simple(data['bindings']['data'],dst['bindings']['data']),codes=('conversion_error',),strategy=strategy);empty(dst)
            data=h.fixture(h.pg14,['CREATE TABLE etl.data(id text)',"INSERT INTO etl.data VALUES('01'),('1')"])
            dst=target('id integer PRIMARY KEY')
            g=simple(data['bindings']['data'],dst['bindings']['data']);t=next(n for n in g['nodes'] if n['type']=='Target')
            # Add an explicitly updated payload so Upsert is meaningful.
            with h.pg18.connect(dst['database']) as admin:admin.execute("ALTER TABLE etl.data ADD COLUMN label text DEFAULT 'default'")
            h.refresh_binding(dst);g=simple(data['bindings']['data'],dst['bindings']['data']);m=next(n for n in g['nodes'] if n['type']=='Mapping');t=next(n for n in g['nodes'] if n['type']=='Target')
            m['config']['fields'].append({'target':column(dst['bindings']['data'],'label'),'expression':literal('new','text')})
            t['config'].update(mode='upsert',conflict_keys=[column(dst['bindings']['data'],'id')],update_columns=[column(dst['bindings']['data'],'label')])
            await verify('canonical_duplicate_upsert_'+strategy,g,codes=('duplicate_target_keys',),strategy=strategy);empty(dst)

        data=h.fixture(h.pg14,['CREATE TABLE etl.data(a integer,b integer,v text)',"INSERT INTO etl.data VALUES(1,1,'new'),(1,2,'two'),(2,1,'three')"])
        dst=target('a integer,b integer,v text,PRIMARY KEY(a,b)')
        with h.pg18.connect(dst['database']) as admin:admin.execute("INSERT INTO etl.data VALUES(1,1,'old'),(9,9,'sentinel')")
        g=simple(data['bindings']['data'],dst['bindings']['data']);t=next(n for n in g['nodes'] if n['type']=='Target')
        t['config'].update(mode='upsert',conflict_keys=[column(dst['bindings']['data'],n) for n in ('a','b')],update_columns=[column(dst['bindings']['data'],'v')])
        await verify('composite_upsert_preserves_other_rows',g,state='SUCCEEDED')
        require(h.rows(dst,'SELECT a,b,v FROM etl.data ORDER BY a,b')==[(1,1,'new'),(1,2,'two'),(2,1,'three'),(9,9,'sentinel')],'COMPOSITE_EXACT_VALUES')

        data=h.fixture(h.pg14,['CREATE TABLE etl.data(id integer PRIMARY KEY,label text)',"INSERT INTO etl.data VALUES(1,'one'),(2,'two')"])
        dst=h.fixture(h.pg18,['CREATE TABLE etl.data(id integer PRIMARY KEY,label text)',
            'CREATE FUNCTION etl.suppress() RETURNS trigger LANGUAGE plpgsql AS $$BEGIN RETURN NULL; END$$',
            'CREATE TRIGGER suppress BEFORE INSERT ON etl.data FOR EACH ROW EXECUTE FUNCTION etl.suppress()'],write=True)
        result=await verify('server_trigger_affected_row_metrics',simple(data['bindings']['data'],dst['bindings']['data']),state='SUCCEEDED')
        require(result['metrics']['rows_committed']==0 and result['metrics']['rows_transferred']==2,'SERVER_AFFECTED_NOT_SUBMITTED');empty(dst)

        dst=target()
        try:await h.run(simple(data['bindings']['data'],dst['bindings']['data']),grant=False)
        except ExecutionError as error:require(error.code=='target_forbidden','DEFAULT_DENY')
        else:raise RuntimeError('TARGET_DEFAULT_DENY_MISSING')
        empty(dst);h.passed('target_default_deny_before_worker')

        dst=target()
        with h.pg18.connect(dst['database']) as admin:admin.execute(sql.SQL('REVOKE INSERT ON etl.data FROM {}').format(sql.Identifier(dst['role'])))
        await verify('insufficient_target_privilege',simple(data['bindings']['data'],dst['bindings']['data']),codes=('insufficient_privilege',));empty(dst)

        dst=target();original_policy=h.controller.policy
        h.controller.policy=[{'host':'127.0.0.1','ports':[h.pg18.port],'cidrs':['127.0.0.1/32']}]
        try:await verify('forbidden_network_source',simple(data['bindings']['data'],dst['bindings']['data']),codes=('network_policy_denied',))
        finally:h.controller.policy=original_policy
        empty(dst)

        h.controller.policy=[{'host':'127.0.0.1','ports':[h.pg14.port],'cidrs':['127.0.0.1/32']}]
        try:await verify('forbidden_network_target',simple(data['bindings']['data'],dst['bindings']['data']),codes=('network_policy_denied',))
        finally:h.controller.policy=original_policy
        empty(dst)

        # Drift after preparation is detected again at actual launch.
        dst=target();ready=await h.run(simple(data['bindings']['data'],dst['bindings']['data']),start=False)
        rid=UUID(ready['id']);require(ready['state']=='READY','DRIFT_READY')
        with h.pg18.connect(dst['database']) as admin:admin.execute('ALTER TABLE etl.data ALTER COLUMN id TYPE bigint')
        await h.controller.launch(rid,uuid4(),['target'],True)
        result=await h.wait(rid,{'FAILED','IN_DOUBT'})
        require(result['state']=='FAILED' and result['error_code']=='schema_drift','DRIFT_FAILS_BEFORE_LOAD');empty(dst)
        h.passed('actual_schema_drift_after_preparation')

        slow=h.fixture(h.pg14,["CREATE VIEW etl.data AS SELECT 1::integer AS id,'slow'::text AS label FROM pg_sleep(8)"])
        dst=target()
        await verify('bounded_deadline_during_source_read',simple(slow['bindings']['data'],dst['bindings']['data']),codes=('timeout',),limits={'deadline_seconds':2,'disk_mb':256});empty(dst)

        original_callback=h.controller.callback
        def cancellation(kind):
            def wrap(identifier,spec):
                base=original_callback(identifier,spec)
                async def receive(event):
                    result=await base(event)
                    if event['type']=='stage' and event['state']=='RUNNING' and (kind=='read' or event['stage_id']=='join'):
                        await asyncio.sleep(.01);await h.controller.cancel(identifier)
                    return result
                return receive
            return wrap
        dst=target();h.controller.callback=cancellation('read')
        try:await verify('cancel_during_read',simple(slow['bindings']['data'],dst['bindings']['data']),state='CANCELLED',codes=('cancelled',))
        finally:h.controller.callback=original_callback
        empty(dst)

        # Materialize a substantial cross product only inside the bounded worker.
        a=h.fixture(h.pg14,['CREATE TABLE etl.data(id integer)','INSERT INTO etl.data SELECT generate_series(1,10000)'])
        b=h.fixture(h.pg18,['CREATE TABLE etl.data(id integer)','INSERT INTO etl.data SELECT generate_series(1,10000)'])
        dst=target('a integer,b integer')
        g={'format_version':1,'nodes':[source('a',a['bindings']['data']),source('b',b['bindings']['data']),
            {'id':'join','type':'Join','config':{'join_type':'inner','condition':literal(True,'boolean')}}],'edges':[edge('a','join','left'),edge('b','join','right')]}
        from dataflow_manager.pipelines.validation import validate_definition
        cols=validate_definition(g)['schemas']['join']
        append_target(g,'join',dst['bindings']['data'],{'a':attr(cols[0]['id']),'b':attr(cols[1]['id'])})
        h.controller.callback=cancellation('transform')
        try:await verify('cancel_during_local_transform',g,state='CANCELLED',codes=('cancelled',))
        finally:h.controller.callback=original_callback
        empty(dst)

        wide=h.fixture(h.pg14,['CREATE TABLE etl.data(id integer,label text)',
            "INSERT INTO etl.data SELECT g,string_agg(md5(g::text||':'||j::text),'') FROM generate_series(1,100000) g CROSS JOIN generate_series(1,16) j GROUP BY g"])
        dst=target()
        await verify('temporary_disk_cap',simple(wide['bindings']['data'],dst['bindings']['data']),codes=('disk_limit','resource_limit'),limits={'disk_mb':1,'deadline_seconds':120});empty(dst)
        dst=target()
        await verify('memory_allocator_or_rss_guard',simple(wide['bindings']['data'],dst['bindings']['data']),codes=('memory_limit','resource_limit'),
            limits={'memory_mb':32,'rss_mb':128,'disk_mb':256,'deadline_seconds':120});empty(dst)

        # Config changes do not silently rebind the frozen run.
        dst=target();ready=await h.run(simple(data['bindings']['data'],dst['bindings']['data']),start=False);rid=UUID(ready['id'])
        h.sources.update(data['source_id'],{'name':'Changed synthetic '+uuid4().hex})
        try:await h.controller.launch(rid,uuid4(),['target'],True)
        except ExecutionError as error:require(error.code=='source_changed','SOURCE_REVISION')
        else:raise RuntimeError('SOURCE_CHANGED_WAS_REBOUND')
        await h.controller.cancel(rid);empty(dst);h.passed('source_revision_change_before_start')
        print('PASS controls/types/permissions/drift/resource/cancellation real PG14/18 scenarios')
    finally:await h.close()


if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as error:
        print('CONTROLS_FAILED '+(str(error) if isinstance(error,RuntimeError) else type(error).__name__),file=sys.stderr);sys.exit(1)
