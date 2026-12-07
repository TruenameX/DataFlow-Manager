"""First real persisted, isolated-worker Append. No protected/old stand writes."""
import asyncio
from copy import deepcopy
from datetime import datetime,timedelta,timezone
from decimal import Decimal
import importlib.util
import json
import os
from pathlib import Path
import sys
from uuid import UUID,uuid4

import psycopg
from psycopg import sql
from cryptography.fernet import Fernet

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'))
from dataflow_manager.db.config import load_database_config
from dataflow_manager.db.session import _create_intermediate_resources
from dataflow_manager.security.crypto import CryptoService
from dataflow_manager.services.sources import SourceService
from dataflow_manager.metadata.catalog import collect
from dataflow_manager.metadata.service import MetadataService
from dataflow_manager.pipelines.service import PipelineService
from dataflow_manager.execution.planner import physical_plan
from dataflow_manager.execution.repository import ExecutionStore
from dataflow_manager.execution.runner import ExecutionRunner
from dataflow_manager.execution.domain import terminal_outcome
from v04.storage_scenarios import build_definition


def require(value,code):
    if not value:raise RuntimeError(code)


async def run():
    os.umask(0o077)
    ref=json.loads((ROOT/'tests/v05/stand-reference.json').read_text());registry=ROOT/ref['registry']
    state=json.loads(registry.read_text());private=Path(state['private_dir'])
    require(state['purpose']=='v05_execution_isolated' and state['metadata_revision']=='0005_execution' and state['host_port']!=5432,'STAND_IDENTITY')
    env={k:v for k,v in os.environ.items() if not k.startswith('PG')}
    env.update(DFM_DB_HOST='127.0.0.1',DFM_DB_PORT=str(state['host_port']),DFM_DB_NAME=state['database'],DFM_DB_USER=state['test_role'],
        DFM_TEST_RUN_ID=str(UUID(hex=state['run_id'])),DFM_TEST_STAND_REGISTRY=str(registry),DFM_TEST_APPROVED_CLIENT_PORT=str(state['host_port']),DFM_TEST_EXPECTED_SERVER_ADDRESS=state['server_address'])
    sp=importlib.util.spec_from_file_location('v05gate',ROOT/'tests/integration/isolated_pg18_gate.py');gate=importlib.util.module_from_spec(sp);sp.loader.exec_module(gate);gate.verify_stand(env)
    env.update(DFM_DB_PASSWORD=(private/'test_password').read_text().strip(),DFM_DB_POOL_SIZE='3',DFM_DB_MAX_OVERFLOW='1',DFM_DB_POOL_TIMEOUT='5',
        DFM_DB_CONNECT_TIMEOUT='3',DFM_DB_POOL_PRE_PING='true',DFM_DB_POOL_RECYCLE='1800',DFM_DB_ISOLATION_LEVEL='READ COMMITTED')
    engine,factory=_create_intermediate_resources(load_database_config(env))
    adminpw=(private/'admin_password').read_text().strip();key=Fernet.generate_key().decode();crypto=CryptoService(key)
    service=SourceService(factory,crypto);metadata=MetadataService(factory);pipelines=PipelineService(factory);store=ExecutionStore(factory)
    suffix=uuid4().hex[:16];dbnames=['etl_src_'+suffix,'etl_dst_'+suffix];roles=['etl_read_'+suffix,'etl_write_'+suffix];passwords=[uuid4().hex,uuid4().hex]
    source_ids=[];pid=run_id=None;created_db=[];created_role=[];admin=None;controller=None;controlled_runs=[]
    report={'stand_run_id':state['run_id'],'results':{},'protected_resources_touched':False}
    out=ROOT/'tests/v05/first-append-results.json'
    def save():out.write_text(json.dumps(report,indent=2)+'\n')
    def connect(database,user,pw):
        return psycopg.connect(host='127.0.0.1',hostaddr='127.0.0.1',port=state['host_port'],dbname=database,user=user,password=pw,
            sslmode='verify-full',sslrootcert=state['metadata_ca'],sslcertmode='disable',require_auth='scram-sha-256',
            gssencmode='disable',passfile=os.devnull,connect_timeout=3,autocommit=True)
    count=30005;base=datetime(2026,1,1,tzinfo=timezone.utc)
    try:
        admin=connect(state['database'],state['admin_role'],adminpw);bindings=[]
        for i in range(2):
            admin.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE').format(sql.Identifier(roles[i]),sql.Literal(passwords[i])));created_role.append(roles[i])
            admin.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0 ENCODING \'UTF8\' LC_COLLATE \'C\' LC_CTYPE \'C\'').format(sql.Identifier(dbnames[i])));created_db.append(dbnames[i])
            with connect(dbnames[i],state['admin_role'],adminpw) as fixture:
                fixture.execute('CREATE SCHEMA etl')
                fixture.execute('CREATE TABLE etl.data (id integer PRIMARY KEY,amount numeric(12,2) NOT NULL,label text,observed_at timestamptz NOT NULL)')
                fixture.execute(sql.SQL('GRANT USAGE ON SCHEMA etl TO {}').format(sql.Identifier(roles[i])))
                fixture.execute(sql.SQL('GRANT SELECT '+(',INSERT,UPDATE' if i else '')+' ON etl.data TO {}').format(sql.Identifier(roles[i])))
                if i==0:
                    with fixture.cursor() as cursor:
                        with cursor.copy('COPY etl.data FROM STDIN') as copy:
                            for n in range(1,count+1):copy.write_row((n,Decimal(n%10000).scaleb(-2),'Строка '+str(n),base+timedelta(seconds=n,microseconds=n%1000)))
                else:fixture.execute('INSERT INTO etl.data VALUES (-1,3.14,%s,%s)',('sentinel',base))
            source=service.create({'name':'First ETL '+suffix+str(i),'host':'127.0.0.1','port':state['host_port'],'database':dbnames[i],'username':roles[i],'password':passwords[i]})
            source_ids.append(source.id)
            with connect(dbnames[i],roles[i],passwords[i]) as reader:catalog=collect(reader,['etl'])
            snap=metadata.run('publish',source.id,source.updated_at,catalog,write=True)
            index=next(j for j,obj in enumerate(catalog['objects']) if obj['name']=='data')
            bindings.append(pipelines.run('binding',source.id,UUID(snap['id']),index))
        graph=build_definition(*bindings)
        draft=pipelines.run('create',{'name':'First ETL '+suffix,'definition':graph},write=True);pid=UUID(draft['id'])
        pipelines.run('save_version',pid,draft['revision'],write=True)
        version=store.run('version',pid,1)
        plan=physical_plan(graph,version['logical_plan'],limits={'deadline_seconds':120,'disk_mb':256})
        # No grant is implicit in registration, metadata or successful planning.
        try:store.run('check_grants',graph)
        except Exception as error:require(getattr(error,'code',None)=='target_forbidden','DEFAULT_DENY')
        else:raise RuntimeError('DEFAULT_DENY_MISSING')
        b=bindings[1];store.run('grant',{k:b[k] for k in ('source_id','snapshot_id','object_index')},['append'],write=True)
        spec={'format_version':1,'pipeline_id':str(pid),'pipeline_version_id':version['id'],'definition':graph,'logical_plan':version['logical_plan'],'physical_plan':plan}
        run=store.run('create',version,spec,write=True);run_id=UUID(run['id'])
        report['results']['real_metadata_version_default_deny_explicit_grant']='PASS';save()
        payload={'run_id':str(run_id),'mode':'prepare','sources':store.run('sources',graph,secret=True),'specification':spec,'readiness':{},
            'fernet_key':key,'ca_file':state['metadata_ca'],'policy':[{'host':'127.0.0.1','ports':[state['host_port']],'cidrs':['127.0.0.1/32']}],
            'service_guard':{'host':'127.0.0.1','port':state['host_port'],'database':state['database']}}
        runner=ExecutionRunner(private/'first_execution')
        async def callback(event):
            kind=event['type']
            if kind in ('stage','target','validated'):
                report.setdefault('worker_events',[]).append(event);save()
            if kind=='spawning':store.run('update',run_id,worker_nonce=UUID(event['nonce']),cleanup_confirmed=False,write=True)
            elif kind=='spawned':store.run('update',run_id,worker_pid=event['pid'],write=True)
            elif kind=='target':store.run('target_update',run_id,event['node_id'],{k:v for k,v in event.items() if k not in ('type','node_id')},write=True)
            elif kind=='commit_intent':
                def permit(repo):
                    repo.sources(graph,lock=True);repo.check_grants(graph,lock=True)
                    repo.update(run_id,state='COMMITTING');repo.event(run_id,'COMMIT_INTENT',event['node_id'])
                    return True
                return store.run(permit,write=True)
            elif kind=='outcome':return True # target event above was durably committed
            elif kind=='stage':store.run('node_update',run_id,event['stage_id'],event['state'],{'rows_returned':event['rows'],'grouped':event['grouped']},write=True)
            return True
        ready=await runner.run(payload,callback)
        report['prepare']={k:v for k,v in ready.items() if k in ('state','error_code','cleanup_confirmed')};save()
        require(ready['state']=='READY' and ready['cleanup_confirmed'],'PREPARE_WORKER')
        store.run('update',run_id,state='READY',readiness=ready['readiness'],cleanup_confirmed=True,write=True)
        store.run('update',run_id,state='QUEUED',write=True);store.run('update',run_id,state='VALIDATING',write=True);store.run('update',run_id,state='RUNNING',write=True)
        payload.update(mode='execute',readiness=ready['readiness']);payload.pop('worker_nonce',None)
        result=await runner.run(payload,callback)
        report['execute']={k:v for k,v in result.items() if k in ('state','error_code','cleanup_confirmed','metrics')};save()
        require(result['state']=='SUCCEEDED', 'APPEND_'+str(result.get('error_code','FAILED')))
        require(result['cleanup_confirmed'],'WORKER_CLEANUP')
        require(result['metrics']['batches']>=4 and result['metrics']['peak_batch_rows']<=10000 and result['metrics']['peak_batch_bytes']<=8*1024**2,'BOUNDED_BATCHES')
        store.run('update',run_id,state='SUCCEEDED',metrics=result['metrics'],cleanup_confirmed=True,write=True)
        with connect(dbnames[1],state['admin_role'],adminpw) as verify:
            verify.execute('BEGIN READ ONLY')
            with verify.cursor(name='verify_synthetic_rows') as cursor:
                cursor.execute('SELECT id,amount,label,observed_at FROM etl.data ORDER BY id')
                n=-1
                for row in cursor:
                    if n==-1:require(row==(-1,Decimal('3.14'),'sentinel',base),'APPEND_PRESERVES_EXISTING');n=1;continue
                    require(row==(n,Decimal(n%10000).scaleb(-2),'Строка '+str(n),base+timedelta(seconds=n,microseconds=n%1000)),'ACTUAL_ROW_CONTENT')
                    n+=1
                require(n==count+1,'ACTUAL_ROW_COUNT')
            verify.execute('ROLLBACK')
        report['results']['isolated_worker_append_actual_rows_decimal_timezone_unicode']='PASS'
        report['metrics']=result['metrics'];report['rows_content_verified']=count+1
        if '--control' in sys.argv:
            from dataflow_manager.execution.controller import ExecutionController
            async def boot():
                value=ExecutionController(engine,factory,root=private/'controlled_execution',key=key,
                    policy=payload['policy'],ca_file=state['metadata_ca'],service_guard=payload['service_guard'])
                await value.start();return value
            async def wait_for(rid,states):
                for _ in range(600):
                    record=await controller.db('read',rid)
                    if record['state'] in states:return record
                    if controller.blocked:raise RuntimeError('CONTROLLER_BLOCKED')
                    await asyncio.sleep(.1)
                raise RuntimeError('CONTROLLER_DEADLINE')
            controller=await boot()
            prepared=await controller.prepare(pid,1,{'deadline_seconds':120,'disk_mb':256})
            rid=UUID(prepared['id']);controlled_runs.append(rid)
            ready=await wait_for(rid,{'READY','FAILED'});require(ready['state']=='READY','CONTROL_PREPARE')
            request_id=uuid4()
            first=await controller.launch(rid,request_id,['target'],True)
            duplicate=await controller.launch(rid,request_id,['target'],True)
            require(first['id']==duplicate['id'],'CONTROL_IDEMPOTENCY')
            failed=await wait_for(rid,{'FAILED','IN_DOUBT','SUCCEEDED'})
            report['controller_failed_append']={k:failed[k] for k in ('state','error_code','cleanup_confirmed')};save()
            require(failed['state']=='FAILED' and failed['error_code']=='constraint_error','CONTROL_ROLLBACK')
            outcomes=await controller.db('targets',rid)
            require(outcomes[0]['state']=='ROLLED_BACK' and outcomes[0]['rows_committed'] is None,'CONFIRMED_ROLLBACK')
            await controller.shutdown();controller=None
            controller=await boot()
            require((await controller.db('read',rid))['state']=='FAILED','CONTROL_RESTART_HISTORY')
            cancelled=await controller.prepare(pid,1,{'deadline_seconds':120,'disk_mb':256})
            cid=UUID(cancelled['id']);controlled_runs.append(cid)
            await controller.cancel(cid)
            stopped=await wait_for(cid,{'CANCELLED','FAILED'})
            require(stopped['state']=='CANCELLED','CONTROL_CANCEL_PREPARE')
            report['results']['controller_prepare_idempotency_rollback_restart_cancel']='PASS';save()
            upsert=deepcopy(graph)
            target=next(n for n in upsert['nodes'] if n['type']=='Target')
            target['config'].update(mode='upsert',conflict_keys=[bindings[1]['columns'][0]['id']],
                update_columns=[c['id'] for c in bindings[1]['columns'][1:]])
            current=pipelines.run('get',pid)
            draft=pipelines.run('update',pid,{'expected_revision':current['revision'],'definition':upsert},write=True)
            pipelines.run('save_version',pid,draft['revision'],write=True)
            store.run('grant',{k:b[k] for k in ('source_id','snapshot_id','object_index')},['append','upsert'],write=True)
            prepared=await controller.prepare(pid,2,{'deadline_seconds':120,'disk_mb':256})
            uid=UUID(prepared['id']);controlled_runs.append(uid)
            ready=await wait_for(uid,{'READY','FAILED'});require(ready['state']=='READY','UPSERT_PREPARE')
            await controller.launch(uid,uuid4(),['target'],True)
            committed=await wait_for(uid,{'SUCCEEDED','FAILED','IN_DOUBT'})
            report['controller_upsert']={k:committed[k] for k in ('state','error_code','cleanup_confirmed','metrics')};save()
            require(committed['state']=='SUCCEEDED' and committed['metrics']['rows_committed']==count,'CONTROL_UPSERT')
            with connect(dbnames[1],state['admin_role'],adminpw) as verify:
                with verify.cursor(name='verify_upsert') as cursor:
                    verify.execute('BEGIN READ ONLY');cursor.execute('SELECT id,amount,label,observed_at FROM etl.data WHERE id>0 ORDER BY id')
                    n=1
                    for row in cursor:
                        require(row==(n,Decimal(n%10000).scaleb(-2),'Строка '+str(n),base+timedelta(seconds=n,microseconds=n%1000)),'UPSERT_ROW_CONTENT');n+=1
                    require(n==count+1,'UPSERT_NO_DUPLICATES');verify.execute('ROLLBACK')
            report['results']['controller_success_upsert_exact_rows']='PASS';save()
        pipelines.run('delete',pid,pipelines.run('get',pid)['revision'],write=True);pid=None
        require(ExecutionStore(factory).run(lambda r:r.get(run_id).state)=='SUCCEEDED','HISTORY_AFTER_PIPELINE_DELETE')
        require('specification' not in store.run(lambda r:__import__('dataflow_manager.execution.repository',fromlist=['run_read']).run_read(r.get(run_id))),'SAFE_READ_DTO')
        report['results']['history_independent_of_pipeline']='PASS';save()
    finally:
        if controller is not None:await controller.shutdown()
        errors=[]
        def cleanup(name,action):
            try:action()
            except Exception:errors.append(name)
        if admin:
            for rid in controlled_runs:cleanup('controlled_execution_rows',lambda rid=rid:admin.execute('DELETE FROM public.execution_runs WHERE id=%s',(rid,)))
            if run_id:cleanup('execution_rows',lambda:admin.execute('DELETE FROM public.execution_runs WHERE id=%s',(run_id,)))
            if pid:cleanup('pipeline_rows',lambda:admin.execute('DELETE FROM public.pipelines WHERE id=%s',(pid,)))
            for sid in source_ids:cleanup('source_rows',lambda sid=sid:admin.execute('DELETE FROM public.data_sources WHERE id=%s',(sid,)))
            for db in created_db:cleanup('database',lambda db=db:admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(db))))
            for role in created_role:cleanup('role',lambda role=role:admin.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role))))
            admin.close()
        engine.dispose();report['cleanup_errors']=errors;report['cleanup']='PASS' if not errors else 'FAILED';save()
        require(not errors,'CLEANUP_FAILED')
    print('PASS first persisted isolated-worker Append with exact row verification and cleanup')


if __name__=='__main__':
    try:asyncio.run(run())
    except Exception as error:
        print('FIRST_APPEND_FAILED '+(str(error) if isinstance(error,RuntimeError) else type(error).__name__),file=sys.stderr)
        sys.exit(1)
