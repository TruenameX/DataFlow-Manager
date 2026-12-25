"""One owner, one immutable source-export decision, no job replay."""
import re
import time
from uuid import UUID
from ipaddress import ip_network
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget
from .domain import ExecutionError,digest
from .spark import SparkBackend,ContractTransport,observe,check,identity
from .backends import resource_block
from .exchange import Exchange


def policy(items):
    return NetworkPolicy(tuple(NetworkTarget(i['host'],frozenset(i['ports']),
        tuple(ip_network(n) for n in i['cidrs'])) for i in items))


def binding(remote,run,permit=None):
    plan=remote['plan']
    check(remote['fingerprint']==digest(plan),'source_changed')
    if permit is not None:
        check(permit['operation']==UUID(str(run)).hex and permit['fingerprint']==remote['fingerprint']
              and time.time()<permit['until'] and plan['limits']['threads']==2
              and plan['engine']['endpoint']=='https://127.0.0.1:8443','resource_limit')
    return dict(cluster=plan['engine']['cluster'],operation=UUID(str(run)).hex,
                fingerprint=remote['fingerprint'],sources=remote['sources'],
                state='PREPARED',export_authorized=False,cleanup='NOT_STARTED',
                blocked=resource_block(plan['limits']) if permit is None else None,
                scope='isolated_engineering' if permit is not None else 'production')


def confirm(remote,run,decision,permit=None):
    fixed=binding(remote,run,permit)
    required={k:fixed[k] for k in ('cluster','operation','fingerprint','sources')}
    check(decision==required,'target_confirmation_required')
    check(not fixed['blocked'],'resource_limit')
    return dict(fixed,export_authorized=True,state='INTENT',authorized_at=int(time.time()))


def change(prior,event):
    kind=event['phase']
    if kind=='OBSERVE':
        item=observe(event['observation'],prior['operation'])
        check(type(item['revision']) is int and item['revision']>=prior.get('revision',0),'execution_conflict')
        for field in ('application_id','job_id'):
            check(not prior.get(field) or prior[field]==item[field],'execution_conflict')
        return {**prior,**item}
    route={'INTENT':(None,'intent'),'SUBMIT_INTENT':('intent','submission'),
           'VERIFIED':('submission','verified'),'DELIVERY_CLAIMED':('verified','claimed')}
    check(kind in route,'invalid_request')
    before,field=route[kind]
    check(prior.get('export_authorized') is True and not prior.get(field) and (not before or prior.get(before)),
          'execution_conflict')
    value=event['digest']
    check(re.fullmatch('[a-f0-9]{64}',value),'invalid_request')
    if kind=='INTENT':check(value==prior['fingerprint'],'source_changed')
    if kind in ('VERIFIED','DELIVERY_CLAIMED'):
        check(prior.get('state')=='SUCCEEDED' and not prior.get('delivery_cancelled'),'execution_conflict')
    if kind=='DELIVERY_CLAIMED':check(value==prior['verified'],'source_changed')
    return {**prior,field:value,'delivery':kind}


def client_for(remote,items):
    engine=remote['plan']['engine']
    client=SparkBackend(engine['cluster'],policy(items))
    check(client.identity()==engine,'source_changed')
    return client


def worker_exchange(payload,control):
    spec=payload['specification']
    remote=spec['distributed']
    permit=payload['spark_profile'].get('engineering')
    fixed=binding(remote,payload['run_id'],permit)
    approved=payload['readiness']['distributed']
    check(all(approved[k]==fixed[k] for k in ('cluster','operation','fingerprint','sources'))
          and approved.get('export_authorized') is True,'target_confirmation_required')
    check(not fixed['blocked'],'resource_limit')
    c=payload['spark_profile']
    client=SparkBackend.from_registered(fixed['cluster'],policy(payload['policy']),c)
    check(client.identity()==remote['plan']['engine'],'source_changed')
    client.capabilities()
    check(client.call('capabilities').get('engineering')==permit and permit is not None,'resource_limit')
    transport=ContractTransport(client)
    def authorize(key,fp):
        control.check()
        check(time.time()<permit['until'] and key==fixed['operation'] and fp==fixed['fingerprint'],'source_changed')
        control.permission('distributed',key,phase='AUTHORIZE')
    def record(key,value,phase):
        control.permission('distributed',key,phase=phase,digest=value)
    def wait(key,worker):
        duration=remote['plan']['limits']['deadline_seconds']
        end=min(permit['until'],time.time()+duration)
        stop=time.monotonic()+duration
        failures=0
        while True:
            worker.check()
            check(time.time()<end and time.monotonic()<stop,'timeout')
            try:
                row=transport.status(key)
                failures=0
            except ExecutionError as error:
                # A dropped observation is not a terminal state or permission to resubmit.
                if error.code!='execution_unavailable' or failures>=2:raise
                failures+=1
                time.sleep(1)
                continue
            safe=observe(row,key)
            worker.permission('distributed',key,phase='OBSERVE',observation={k:row[k] for k in safe if k in row})
            if row['state']=='SUCCEEDED':return
            check(row['state'] in ('ACCEPTED','RUNNING'),'recovery_required')
            time.sleep(1)
    return Exchange(transport,client.identity(),authorize,record,wait)


class EngineeringAdmission:
    """Single synthetic run commissioned by the isolated launcher, never by HTTP."""

    def __init__(self, *, engine, fingerprint, service, workspace, deadline, verify, operation, limits):
        from pathlib import Path
        import os
        check(engine['endpoint']=='https://127.0.0.1:8443' and engine['cluster']=='demo'
              and service==dict(host='127.0.0.1',port=55432,database='dfm_service')
              and re.fullmatch('[a-f0-9]{64}',fingerprint)
              and 0<deadline-time.time()<=240,'resource_limit')
        self.engine=dict(engine)
        self.fp=fingerprint
        self.service=dict(service)
        self.root=Path(workspace).resolve(strict=True)
        self.device=os.stat(self.root).st_dev
        self.deadline=deadline
        self.end=time.monotonic()+deadline-time.time()
        self.verify=verify
        check(UUID(operation).version==4 and UUID(operation).hex==operation,'invalid_request')
        self.key=operation
        self.limits=dict(limits)

    def permit(self, controller, remote, run):
        import os
        key=UUID(str(run)).hex
        plan=remote['plan']
        check(self.service==controller.service_guard and controller.root.resolve()==self.root
              and os.stat(self.root).st_dev==self.device
              and self.fp==remote['fingerprint']==digest(plan) and plan['engine']==self.engine
              and plan['limits']['threads']==2 and time.time()<self.deadline and time.monotonic()<self.end,
              'resource_limit')
        check(self.key==key and self.verify(key,self.fp) is True,'resource_limit')
        return dict(operation=key,fingerprint=self.fp,until=self.deadline)
