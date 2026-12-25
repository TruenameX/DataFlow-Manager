"""Durable, one-owner admission and commit protocol. No detached execution tasks."""
import asyncio
from datetime import datetime,timezone
import json
import os
import shutil
import signal
import time
from uuid import UUID,uuid4

from .domain import ExecutionError,State,TERMINAL,ERRORS,terminal_outcome,digest
from .lease import Lease,fence,require_lease
from .planner import public_plan
from .backends import LocalBackend
from .repository import ExecutionStore,run_read,now
from .runner import ExecutionRunner,private_root,owned_worker
from dataflow_manager.metadata.runner import finish


def counter(value,nullable=False):
    if nullable and value is None:return value
    if type(value) is not int or not 0<=value<2**63:raise ExecutionError('worker_failed')
    return value


def metrics(values):
    keys={'files_read','bytes_read','rows_read','rows_transferred','rows_committed','rows_committed_unknown_targets','batches','peak_batch_rows','peak_batch_bytes'}
    if type(values) is not dict or set(values)-keys:raise ExecutionError('worker_failed')
    return {key:counter(value) for key,value in values.items()}


class ExecutionController:
    def __init__(self,engine,factory,*,root,key,policy,ca_file,service_guard,engineering=None):
        self.engineering=engineering
        self.store=ExecutionStore(factory);self.lease=Lease(engine);self.owner=uuid4()
        self.root=private_root(root);self.key=key;self.policy=policy;self.ca_file=ca_file;self.service_guard=service_guard
        self.lock=asyncio.Lock();self.wake=asyncio.Event();self.task=None;self.closing=False
        self.runner=None;self.current=None;self.blocked=False

    async def db(self,method,*args,write=False,**kwargs):
        return await asyncio.to_thread(self.store.run,method,*args,write=write,**kwargs)

    async def start(self):
        await asyncio.to_thread(self.lease.acquire)
        try:await self.recover()
        except BaseException:
            await asyncio.to_thread(self.lease.release);raise
        self.task=asyncio.create_task(self.pump(),name='dfm-execution-owner')
        self.wake.set()

    async def shutdown(self):
        self.closing=True;self.wake.set()
        async def close():
            try:
                if self.runner is not None:await self.runner.cancel()
                if self.task is not None:await self.task
                for record in await self.db('active'):
                    if record['owner_id']==str(self.owner) and record['state'] in ('PREPARING','QUEUED') and record['worker_pid'] is None:
                        def stop(repo):
                            identifier=UUID(record['id']);fence(repo,identifier,self.owner,self.lease.pid);repo.finish_nodes(identifier,cancelled=True)
                            return repo.update(identifier,state='CANCELLED',cleanup_confirmed=True,finished_at=now())
                        await self.db(stop,write=True)
            finally:await asyncio.to_thread(self.lease.release)
        _,cancelled=await finish(asyncio.create_task(close()))
        if cancelled:raise asyncio.CancelledError

    async def admit(self):
        await asyncio.to_thread(self.lease.check)
        if self.closing or self.blocked:raise ExecutionError('recovery_required')
        active=await self.db('active')
        if any(r['state'] in ('IN_DOUBT','RECOVERY_REQUIRED') or (r['state'] in TERMINAL and not r['cleanup_confirmed']) for r in active):
            raise ExecutionError('recovery_required')
        if len(active)>=5:raise ExecutionError('execution_busy')

    async def prepare(self,pipeline_id,version,limits=None,strategy='auto',cluster=None):
        async with self.lock:
            await self.admit()
            frozen=await self.db('version',pipeline_id,version)
            remote=None
            if cluster is not None:
                from .distributed import policy,SparkBackend
                backend=SparkBackend(cluster,policy(self.policy))
                if self.engineering is not None and limits is None:
                    limits=self.engineering.limits
                remote=await asyncio.to_thread(backend.validate,frozen,limits)
                strategy='local'
            plan=await asyncio.to_thread(LocalBackend(self,strategy).validate,frozen,limits=limits)
            specification={'format_version':1,'pipeline_id':str(pipeline_id),'pipeline_version_id':frozen['id'],
                'definition':frozen['definition'],'logical_plan':frozen['logical_plan'],'physical_plan':plan,
                'workspace_root_digest':digest(str(self.root))}
            if remote is not None:specification['distributed']=remote
            def create(repo):
                require_lease(repo,self.lease.pid)
                connections=repo.sources(frozen['definition'],lock=True);repo.check_grants(frozen['definition'],lock=True)
                connections={sid:{k:v for k,v in values.items() if k in ('id','name','revision','host','port','database','connector_id','configuration')} for sid,values in connections.items()}
                reserved={}
                if remote is not None and self.engineering is not None:
                    selected=UUID(self.engineering.key)
                    self.permit(specification,selected)
                    reserved['reserved_id']=selected
                result=repo.create(frozen,{**specification,'connections':connections},**reserved)
                return repo.update(UUID(result['id']),owner_id=self.owner)
            result=await self.db(create,write=True)
            self.wake.set();return result

    async def launch(self,identifier,key,confirmed_targets,acknowledge_effects,export=None):
        async with self.lock:
            await asyncio.to_thread(self.lease.check)
            existing=await self.db('by_key',key)
            if existing:
                if existing['id']!=str(identifier):raise ExecutionError('execution_conflict')
                auth=existing['readiness'].get('distributed')
                if auth or export is not None:
                    spec=await self.db('specification',identifier)
                    expected=sorted(t['node_id'] for t in spec['physical_plan']['targets'])
                    if (not auth or not auth.get('export_authorized') or not acknowledge_effects
                            or sorted(confirmed_targets)!=expected or
                            export!={k:auth[k] for k in ('cluster','operation','fingerprint','sources')}):
                        raise ExecutionError('execution_conflict')
                return existing
            await self.admit()
            def queue(repo):
                require_lease(repo,self.lease.pid)
                row=repo.get(identifier,lock=True)
                spec=repo.specification(identifier);targets=spec['physical_plan']['targets']
                if spec.get('workspace_root_digest')!=digest(str(self.root)):raise ExecutionError('execution_conflict')
                expected=sorted(t['node_id'] for t in targets)
                if not acknowledge_effects or sorted(confirmed_targets)!=expected:raise ExecutionError('target_confirmation_required')
                if row.state!='READY':raise ExecutionError('execution_conflict')
                if time.time()-row.readiness.get('checked_at_unix',0)>300:raise ExecutionError('preparation_expired')
                repo.sources(spec['definition'],lock=True);repo.check_grants(spec['definition'],lock=True)
                if 'distributed' in spec:
                    from .distributed import confirm,client_for
                    client_for(spec['distributed'],self.policy)
                    auth=confirm(spec['distributed'],identifier,export,self.permit(spec,identifier))
                    repo.update(identifier,readiness={**row.readiness,'distributed':auth})
                elif export is not None:raise ExecutionError('invalid_request')
                repo.event(identifier,'START_REQUESTED')
                return repo.update(identifier,state='QUEUED',idempotency_key=key,owner_id=self.owner)
            result=await self.db(queue,write=True)
            self.wake.set();return result

    async def cancel(self,identifier):
        async with self.lock:
            def request(repo):
                require_lease(repo,self.lease.pid)
                row=repo.get(identifier,lock=True)
                if row.state in TERMINAL:return run_read(row)
                if row.state in ('READY','QUEUED'):
                    result=repo.update(identifier,state='CANCELLED',finished_at=now(),cleanup_confirmed=True)
                    repo.finish_nodes(identifier,cancelled=True)
                elif row.state=='CANCEL_REQUESTED':return run_read(row)
                else:result=repo.update(identifier,state='CANCEL_REQUESTED')
                repo.event(identifier,'CANCEL_REQUESTED');return result
            result=await self.db(request,write=True)
            if self.current==identifier and self.runner is not None:await self.runner.cancel()
            if result.get('readiness',{}).get('distributed',{}).get('intent') and result['state']=='CANCEL_REQUESTED':
                from .distributed import client_for
                spec=await self.db('specification',identifier)
                try:
                    remote=client_for(spec['distributed'],self.policy)
                    await asyncio.to_thread(remote.cancel,identifier.hex)
                except ExecutionError:
                    self.blocked=True
            self.wake.set();return result

    async def plan(self,identifier):
        spec=await self.db('specification',identifier)
        result=public_plan(spec['physical_plan'])|{'connections':spec.get('connections',{})}
        if 'distributed' in spec:
            remote=spec['distributed']
            result.update(runtime='spark-4.3.0',strategy='spark',fingerprint=remote['fingerprint'])
            for stage,step in zip(result['stages'],remote['plan']['steps'],strict=True):
                if step['op']!='Source':stage['kind']='spark_'+step['op'].lower()
        return result

    async def resolve(self,identifier,confirmation,outcomes,external_effects_verified):
        """Explicit operator attestation, never an inferred external rollback."""
        async with self.lock:
            await asyncio.to_thread(self.lease.check)
            if confirmation!=str(identifier) or not external_effects_verified:raise ExecutionError('invalid_request')
            records=await self.db('active');record=next((r for r in records if r['id']==str(identifier)),None)
            if self.current==identifier:raise ExecutionError('execution_busy')
            if record is None or not (record['state'] in ('IN_DOUBT','RECOVERY_REQUIRED') or record['state'] in TERMINAL and not record['cleanup_confirmed']):raise ExecutionError('execution_conflict')
            spec=await self.db('specification',identifier)
            if record.get('readiness',{}).get('distributed',{}).get('intent'):
                if not await self.remote_clean(identifier,spec,record):
                    raise ExecutionError('recovery_required')
            if not record['cleanup_confirmed'] and spec.get('workspace_root_digest')!=digest(str(self.root)):
                raise ExecutionError('recovery_required')
            # Never remove data while a process may still own the directory.
            pid=record['worker_pid'];nonce=record['worker_nonce']
            if pid is not None:
                try:os.kill(pid,0)
                except ProcessLookupError:pass
                else:raise ExecutionError('recovery_required')
            directory=self.root/nonce if nonce else None
            if directory is not None and directory.exists():
                if directory.is_symlink() or directory.stat().st_uid!=os.getuid() or directory.stat().st_mode&0o077:raise ExecutionError('cleanup_failed')
                try:
                    owner=json.loads((directory/'owner.json').read_text())
                    if owner['run_id']!=str(identifier) or owner['nonce']!=nonce:raise ValueError
                    if pid is None:
                        try:os.kill(owner['pid'],0)
                        except ProcessLookupError:pass
                        else:raise ExecutionError('recovery_required')
                    await asyncio.to_thread(shutil.rmtree,directory)
                except ExecutionError:raise
                except Exception:raise ExecutionError('cleanup_failed') from None
            def settle(repo):
                require_lease(repo,self.lease.pid)
                row=repo.get(identifier,lock=True)
                known={t['node_id']:t for t in repo.targets(identifier)}
                if any(t.get('effects',{}).get('pending_uploads') for t in known.values()):raise ExecutionError('recovery_required')
                if len(outcomes)!=len(known) or {t['node_id'] for t in outcomes}!=set(known):raise ExecutionError('invalid_request')
                for supplied in outcomes:
                    if set(supplied)!={'node_id','state','rows_committed'}:raise ExecutionError('invalid_request')
                    prior=known[supplied['node_id']];state=supplied['state'];count=counter(supplied['rows_committed'],True)
                    target=next(t for t in spec['physical_plan']['targets'] if t['node_id']==supplied['node_id'])
                    generic=target['binding'].get('connector_id')
                    if generic in ('clickhouse','s3','local_fs','sftp','hdfs','starrocks'):
                        allowed={'ACKNOWLEDGED','NO_EFFECT','PARTIAL_EFFECTS'} if generic=='clickhouse' else {'PUBLISHED','NO_EFFECT','PARTIAL_EFFECTS'}
                        if state not in allowed or count is not None:raise ExecutionError('invalid_request')
                        if prior['state'] in ('ACKNOWLEDGED','PUBLISHED','NO_EFFECT','PARTIAL_EFFECTS'):
                            if state!=prior['state']:raise ExecutionError('execution_conflict')
                        else:
                            if state=='NO_EFFECT' and (prior.get('effects',{}).get('acknowledged_rows') or prior.get('effects',{}).get('created_objects')):
                                raise ExecutionError('execution_conflict')
                            effect={**prior['effects'],'unknown':False,'cleanup_confirmed':True}
                            repo.target_update(identifier,supplied['node_id'],{'state':state,'effects':effect,'verification':'operator_attestation','error_code':None})
                        continue
                    if state not in ('COMMITTED','ROLLED_BACK','NOT_STARTED') or (state!='COMMITTED' and count is not None):raise ExecutionError('invalid_request')
                    if prior['state'] in ('COMMITTED','ROLLED_BACK','NOT_STARTED'):
                        if state!=prior['state'] or count!=prior['rows_committed']:raise ExecutionError('execution_conflict')
                    else:
                        if state=='NOT_STARTED':raise ExecutionError('invalid_request')
                        values={'state':state,'rows_committed':count,'verification':'operator_attestation','error_code':None}
                        if generic in {'oracle','mssql','mysql','mariadb','greenplum','teradata','vertica'}:
                            values['effects']={**prior['effects'],'unknown':False,
                                'acknowledged_rows':count if state=='COMMITTED' else 0,'cleanup_confirmed':True}
                        repo.target_update(identifier,supplied['node_id'],values)
                final=repo.targets(identifier);state=terminal_outcome(final,error=True)
                values={'cleanup_confirmed':True,'worker_pid':None,'worker_nonce':None,'finished_at':now(),
                    'metrics':{**row.metrics,'rows_committed':sum(t['rows_committed'] or 0 for t in final if t['state']=='COMMITTED'),
                        'rows_committed_unknown_targets':sum(t['state']=='COMMITTED' and t['rows_committed'] is None for t in final)}}
                if row.state in ('IN_DOUBT','RECOVERY_REQUIRED'):values['state']=state
                repo.event(identifier,'OPERATOR_ATTESTED',level='WARNING')
                return repo.update(identifier,**values)
            result=await self.db(settle,write=True)
            active=await self.db('active')
            self.blocked=any(r['state'] in ('IN_DOUBT','RECOVERY_REQUIRED') or not r['cleanup_confirmed'] for r in active)
            self.wake.set();return result

    async def pump(self):
        while not self.closing:
            await self.wake.wait();self.wake.clear()
            if self.closing:break
            try:
                await asyncio.to_thread(self.lease.check)
                active=await self.db('active')
                if self.blocked or any(r['state'] in ('IN_DOUBT','RECOVERY_REQUIRED') for r in active):continue
                pending=next((r for r in active if r['state'] in ('PREPARING','QUEUED','CANCEL_REQUESTED')),None)
                if pending is None:continue
                self.current=UUID(pending['id'])
                await self.perform(self.current,pending['state'])
            except Exception:
                # Admission remains closed if durable state cannot be reconciled.
                self.blocked=True
            finally:self.current=None;self.runner=None
            if not self.blocked:self.wake.set()

    def permit(self,spec,identifier):
        if self.engineering is not None:
            return self.engineering.permit(self,spec['distributed'],identifier)

    async def payload(self,identifier,mode,spec,readiness):
        sources=await self.db('sources',spec['definition'],secret=True)
        await self.db('check_grants',spec['definition'])
        extra={}
        if 'distributed' in spec and mode=='execute':
            from .distributed import client_for
            extra['spark_profile']=dict(client_for(spec['distributed'],self.policy).c,engineering=self.permit(spec,identifier))
        return {**extra,'run_id':str(identifier),'mode':mode,'sources':sources,'specification':spec,'readiness':readiness,
            'fernet_key':self.key,'policy':self.policy,'ca_file':self.ca_file,'service_guard':self.service_guard}

    def callback(self,identifier,spec):
        stages={s['id']:s for s in spec['physical_plan']['stages']};targets={t['node_id']:t for t in spec['physical_plan']['targets']}
        def persist(repo,event):
            row=fence(repo,identifier,self.owner,self.lease.pid);kind=event['type']
            if kind=='spawning':
                if row.state=='CANCEL_REQUESTED' or self.closing:raise ExecutionError('cancelled')
                repo.update(identifier,worker_nonce=UUID(event['nonce']),worker_pid=None,cleanup_confirmed=False)
            elif kind=='spawned':repo.update(identifier,worker_pid=counter(event['pid']))
            elif kind=='distributed':
                from .distributed import change
                if 'distributed' not in spec or event['node_id']!=identifier.hex or row.state!='RUNNING' or self.closing:
                    return False
                repo.sources(spec['definition'],lock=True)
                repo.check_grants(spec['definition'],lock=True)
                if event['phase']!='OBSERVE':self.permit(spec,identifier)
                prior=row.readiness['distributed']
                if not prior.get('export_authorized'):return False
                if event['phase']!='AUTHORIZE':
                    repo.update(identifier,readiness={**row.readiness,'distributed':change(prior,event)})
            elif kind=='metrics':repo.update(identifier,metrics=metrics({k:v for k,v in event.items() if k!='type'}))
            elif kind=='stage':
                stage=stages.get(event['stage_id'])
                if stage is None or event['state'] not in ('RUNNING','SUCCEEDED') or type(event['grouped']) is not bool:raise ExecutionError('worker_failed')
                if event['grouped']!=(len(stage['nodes'])>1):raise ExecutionError('worker_failed')
                repo.node_update(identifier,stage['id'],event['state'],{'rows_returned':counter(event['rows'],True),'grouped':event['grouped']})
                repo.event(identifier,'STAGE_'+event['state'],stage['id'])
            elif kind in ('target','commit_intent','outcome','checkpoint'):
                node=event['node_id']
                if node not in targets:raise ExecutionError('worker_failed')
                prior=next(t for t in repo.targets(identifier) if t['node_id']==node)
                if kind=='target':
                    values={k:v for k,v in event.items() if k not in ('type','node_id')}
                    allowed={'NOT_STARTED':{'LOADING'},'LOADING':{'COMMITTING','ROLLED_BACK','IN_DOUBT'},
                        'COMMITTING':{'COMMITTING','COMMITTED','ROLLED_BACK','IN_DOUBT','ACKNOWLEDGED','PUBLISHED','PARTIAL_EFFECTS','NO_EFFECT'}}
                    if values.get('state') not in allowed.get(prior['state'],set()):raise ExecutionError('worker_failed')
                    for key in ('rows_transferred','rows_committed'):
                        if key in values:counter(values[key],key=='rows_committed')
                    if values.get('error_code') is not None and values['error_code'] not in ERRORS:raise ExecutionError('worker_failed')
                    if 'backend_pid' in values:counter(values['backend_pid'])
                    if 'effects' in values:
                        from dataflow_manager.connectors.effects import validate_effect
                        validate_effect(values['effects'],targets[node]['binding'])
                    if values.get('rows_committed') is not None and values['state']!='COMMITTED':raise ExecutionError('worker_failed')
                    repo.target_update(identifier,node,values);repo.event(identifier,'TARGET_'+values['state'],node)
                elif kind=='commit_intent':
                    if row.state=='CANCEL_REQUESTED' or self.closing:return False
                    if 'distributed' in spec:
                        if not self.permit(spec,identifier) or not row.readiness['distributed'].get('claimed') or row.state!='RUNNING':return False
                    if prior['state']!='COMMITTING':raise ExecutionError('worker_failed')
                    try:
                        repo.sources(spec['definition'],lock=True);repo.check_grants(spec['definition'],lock=True)
                    except ExecutionError as error:
                        repo.update(identifier,error_code=error.code);repo.event(identifier,'COMMIT_DENIED',node,level='ERROR')
                        return False
                    repo.update(identifier,state='COMMITTING');repo.event(identifier,'COMMIT_PERMISSION',node)
                elif kind=='checkpoint':
                    if prior['state']!='COMMITTING':raise ExecutionError('worker_failed')
                    if row.state=='CANCEL_REQUESTED' or self.closing:return False
                    try:repo.sources(spec['definition'],lock=True);repo.check_grants(spec['definition'],lock=True)
                    except ExecutionError:return False
                    repo.event(identifier,'PUBLICATION_CHECKPOINT',node)
                else:
                    if prior['state'] not in ('COMMITTED','ACKNOWLEDGED','PUBLISHED'):raise ExecutionError('worker_failed')
                    if row.state=='COMMITTING':repo.update(identifier,state='RUNNING')
                    repo.event(identifier,'COMMIT_ACKNOWLEDGED',node)
            elif kind not in ('boot','validated'):raise ExecutionError('worker_failed')
            return True
        async def receive(event):
            await asyncio.to_thread(self.lease.check)
            decision=await self.db(lambda repo:persist(repo,event),write=True)
            if decision and event['type'] in ('distributed','checkpoint','commit_intent'):
                await asyncio.to_thread(self.lease.check)
            return decision
        return receive

    async def perform(self,identifier,initial):
        spec=await self.db('specification',identifier);result=None
        try:
            def claim(repo):
                row=fence(repo,identifier,self.owner,self.lease.pid)
                if row.state in TERMINAL:return None
                if row.state=='CANCEL_REQUESTED':
                    repo.update(identifier,state='CANCELLED',cleanup_confirmed=True,finished_at=now());repo.finish_nodes(identifier,cancelled=True);return None
                prior=row.state
                if prior=='QUEUED':repo.update(identifier,state='VALIDATING',started_at=now())
                elif prior!='PREPARING':raise ExecutionError('execution_conflict')
                return prior
            initial=await self.db(claim,write=True)
            if initial is None:return
            self.runner=ExecutionRunner(self.root)
            callback=self.callback(identifier,spec)
            payload=await self.payload(identifier,'prepare',spec,{})
            prepared=await self.runner.run(payload,callback)
            if not prepared.get('cleanup_confirmed'):self.blocked=True
            if prepared['state']!='READY':result=prepared
            else:
                ready=prepared['readiness']
                required={n['id'] for n in spec['definition']['nodes'] if n['type'] in ('Source','Target')}
                if set(ready.get('objects',{}))!=required or ready.get('ready') is not True:raise ExecutionError('worker_failed')
                bindings={n['id']:n['config'].get('binding') for n in spec['definition']['nodes']}
                for node_id,value in ready['objects'].items():
                    binding=bindings[node_id]
                    if binding.get('format_version')==2:
                        if value.get('structure_digest')!=binding['structure_digest']:raise ExecutionError('schema_drift')
                    else:counter(value['oid']);counter(value['server_version'])
                current=await self.db('read',identifier)
                if 'distributed' in spec:
                    from .distributed import binding
                    ready['distributed']=binding(spec['distributed'],identifier,self.permit(spec,identifier)) if initial=='PREPARING' else current['readiness']['distributed']
                    if initial!='PREPARING' and current['readiness']['objects']!=ready['objects']:
                        raise ExecutionError('source_changed')
                def prepared_state(repo,**values):
                    row=fence(repo,identifier,self.owner,self.lease.pid)
                    if row.state=='CANCEL_REQUESTED':raise ExecutionError('cancelled')
                    return repo.update(identifier,**values)
                if current['state']=='CANCEL_REQUESTED':
                    result={'state':'CANCELLED','error_code':'cancelled','cleanup_confirmed':True,'metrics':{}}
                elif initial=='PREPARING':
                    await self.db(lambda repo:prepared_state(repo,state='READY',readiness=ready,cleanup_confirmed=True,worker_pid=None,worker_nonce=None),write=True)
                    return
                else:
                    await self.db(lambda repo:prepared_state(repo,state='RUNNING',readiness=ready),write=True)
                    payload=await self.payload(identifier,'execute',spec,ready)
                    result=await self.runner.run(payload,callback)
        except Exception as error:
            result={'state':'FAILED','error_code':error.code if isinstance(error,ExecutionError) else 'execution_failed',
                'cleanup_confirmed':self.runner is None or self.runner.cleanup_confirmed,'metrics':{}}
        remote_ok=False
        if 'distributed' in spec:
            current=await self.db('read',identifier)
            if current['readiness'].get('distributed',{}).get('intent'):
                remote_ok=await self.remote_clean(identifier,spec,current)
        def complete(repo):
            row=fence(repo,identifier,self.owner,self.lease.pid)
            outcomes=repo.targets(identifier)
            if not remote_ok and 'distributed' in spec and row.readiness.get('distributed',{}).get('intent'):
                result['cleanup_confirmed']=False
            code=row.error_code or result.get('error_code')
            if row.state=='CANCEL_REQUESTED' and code in ('execution_conflict',None):code='cancelled'
            state=terminal_outcome(outcomes,cancelled=code=='cancelled',error=result.get('state')!='SUCCEEDED')
            if (not remote_ok and row.readiness.get('distributed',{}).get('intent')
                    and state in ('FAILED','CANCELLED') and row.state!='COMMITTING'):
                state='RECOVERY_REQUIRED'
                code=code or 'recovery_required'
            if any(t.get('effects',{}).get('pending_uploads') for t in outcomes):
                # Local reap is separate from remote multipart cleanup. Keep
                # durable admission/restart barrier until verified abort.
                state='IN_DOUBT';self.blocked=True;code='cleanup_failed'
            if not result.get('cleanup_confirmed'):self.blocked=True
            if state=='IN_DOUBT':self.blocked=True
            for target in outcomes:
                if target['state'] in ('LOADING','COMMITTING'):
                    repo.target_update(identifier,target['node_id'],{'state':'IN_DOUBT','error_code':'recovery_required'})
                    target['state']='IN_DOUBT'
            reported={**row.metrics,**metrics(result.get('metrics',{}))};reported['rows_committed']=sum(t['rows_committed'] or 0 for t in outcomes if t['state']=='COMMITTED')
            reported['rows_transferred']=sum(t['rows_transferred'] for t in outcomes)
            reported['rows_committed_unknown_targets']=sum(t['state']=='IN_DOUBT' or t['state']=='COMMITTED' and t['rows_committed'] is None for t in outcomes)
            if code not in ERRORS:code=None
            repo.finish_nodes(identifier,cancelled=state=='CANCELLED')
            repo.event(identifier,'RUN_'+state,level='INFO' if state=='SUCCEEDED' else 'ERROR')
            cleared={'worker_pid':None,'worker_nonce':None} if result.get('cleanup_confirmed') else {}
            return repo.update(identifier,state=state,error_code=code,metrics=reported,cleanup_confirmed=bool(result.get('cleanup_confirmed')),
                finished_at=now(),**cleared)
        await self.db(complete,write=True)

    async def remote_clean(self,identifier,spec,record):
        from .distributed import client_for
        try:
            await asyncio.to_thread(self.lease.check)
            remote=client_for(spec['distributed'],self.policy)
            observation=await asyncio.to_thread(remote.close_missing,identifier.hex,spec['distributed']['fingerprint'])
            if (observation['state'] in ('REGISTERED','ACCEPTED','RUNNING','UNKNOWN')
                    or observation['state']=='SUCCEEDED' and observation.get('cleanup')!='CONFIRMED'
                    and not record['readiness']['distributed'].get('claimed')):
                # A dead writer can leave a sealed result with no recipient. The
                # registry serializes cancellation against the one delivery claim.
                await asyncio.to_thread(self.lease.check)
                try:await asyncio.to_thread(remote.cancel,identifier.hex)
                except ExecutionError:
                    if observation['state']!='SUCCEEDED':raise
                observation=await asyncio.to_thread(remote.recover,identifier.hex,spec['distributed']['fingerprint'])
            def persist(repo):
                row=fence(repo,identifier,self.owner,self.lease.pid)
                saved=row.readiness['distributed']
                if observation.get('revision',-1)<saved.get('revision',0):return False
                for field in ('application_id','job_id'):
                    if saved.get(field) and saved[field]!=observation.get(field):return False
                repo.update(identifier,readiness={**row.readiness,'distributed':{**saved,**observation}})
                return observation.get('cleanup')=='CONFIRMED'
            return await self.db(persist,write=True)
        except Exception:
            pass
        return False

    async def recover(self):
        """Never retry old work. Unknown external effects require operator review."""
        for record in await self.db('active'):
            identifier=UUID(record['id'])
            spec=await self.db('specification',identifier)
            matching_root=spec.get('workspace_root_digest')==digest(str(self.root))
            def adopt(repo):
                repo.get(identifier,lock=True)
                require_lease(repo,self.lease.pid)
                repo.update(identifier,owner_id=self.owner)
            await self.db(adopt,write=True)
            pid=record['worker_pid'];nonce=record['worker_nonce'];clean=False
            directory=self.root/nonce if nonce and matching_root else None
            if directory is not None and directory.is_dir() and not directory.is_symlink():
                try:
                    owner=json.loads((directory/'owner.json').read_text())
                    if owner['run_id']==str(identifier) and owner['nonce']==nonce:pid=owner['pid']
                except (OSError,ValueError,KeyError):pass
            if pid is not None:
                if await asyncio.to_thread(owned_worker,pid,str(identifier),nonce):
                    try:os.killpg(pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                    for _ in range(30):
                        if not await asyncio.to_thread(owned_worker,pid,str(identifier),nonce):break
                        await asyncio.sleep(.1)
                try:os.kill(pid,0)
                except ProcessLookupError:clean=True
                except PermissionError:clean=False
            elif nonce is None:clean=True
            if not matching_root and not record['cleanup_confirmed']:clean=False
            if clean and directory is not None and directory.exists():
                try:await asyncio.to_thread(shutil.rmtree,directory)
                except OSError:clean=False
            if 'distributed' in spec and record['readiness'].get('distributed',{}).get('intent'):
                clean=await self.remote_clean(identifier,spec,record) and clean
            outcomes=await self.db('targets',identifier)
            uncertain=any(t['state'] in ('LOADING','COMMITTING','IN_DOUBT') or t.get('effects',{}).get('pending_uploads') for t in outcomes)
            def save(repo):
                fence(repo,identifier,self.owner,self.lease.pid)
                for target in outcomes:
                    if target['state'] in ('LOADING','COMMITTING'):repo.target_update(identifier,target['node_id'],{'state':'IN_DOUBT','error_code':'recovery_required'})
                row=repo.get(identifier)
                if row.state in TERMINAL or row.state=='RECOVERY_REQUIRED':
                    # Preserve known terminal outcomes while recovering cleanup.
                    repo.update(identifier,cleanup_confirmed=clean)
                else:
                    state='IN_DOUBT' if uncertain else terminal_outcome(outcomes,error=True) if clean else 'RECOVERY_REQUIRED'
                    values={'cleanup_confirmed':clean,'error_code':'recovery_required','finished_at':now()}
                    repo.update(identifier,**values,**({'state':state} if row.state!=state else {}))
                repo.event(identifier,'RECOVERY_REQUIRED',level='ERROR')
                repo.finish_nodes(identifier)
            await self.db(save,write=True)
            if uncertain or not clean:self.blocked=True
