"""Explicit preparation/start boundary; no SQL or record datasets in responses."""
from uuid import UUID
from typing import Literal
from fastapi import APIRouter,Request
from fastapi.responses import JSONResponse,Response
from pydantic import Field
from dataflow_manager.pipelines.api import StrictInput,BindingInput,inputs,identifier,number,body_docs
from dataflow_manager.api.routes import ApiProblem
from .domain import ExecutionError,State

router=APIRouter(prefix='/api/v1/execution',tags=['execution'])


class PrepareInput(StrictInput):
    pipeline_id:str
    version:int=Field(ge=1,le=2147483647)
    limits:dict|None=None
    strategy:Literal['auto','local','postgres']='auto'


class ExportDecision(StrictInput):
    operation:str=Field(pattern='^[0-9a-f]{32}$')
    fingerprint:str=Field(pattern='^[0-9a-f]{64}$')
    sources:list[str]=Field(min_length=1,max_length=2)
    cluster:str=Field(pattern='^[a-z][a-z0-9_-]{0,47}$')


class LaunchInput(StrictInput):
    export:ExportDecision|None=None
    idempotency_key:str
    confirmed_targets:list[str]=Field(max_length=4)
    acknowledge_effects:bool


class GrantInput(BindingInput):
    modes:list[Literal['append','upsert','create']]=Field(min_length=1,max_length=2)
    confirm_destination:bool


class ResolutionOutcomeInput(StrictInput):
    node_id:str=Field(min_length=1,max_length=80)
    state:Literal['COMMITTED','ROLLED_BACK','NOT_STARTED','ACKNOWLEDGED','PUBLISHED','NO_EFFECT','PARTIAL_EFFECTS']
    rows_committed:int|None=Field(ge=0,le=9223372036854775807)


class ResolutionInput(StrictInput):
    run_confirmation:str=Field(min_length=36,max_length=36)
    external_effects_verified:bool
    outcomes:list[ResolutionOutcomeInput]=Field(min_length=1,max_length=4)


class ObjectCleanupInput(StrictInput):
    run_confirmation:str=Field(min_length=36,max_length=36)
    confirm_abort_owned_uploads:bool
    confirm_remote_requests_settled:bool=False


def controller(request):
    value=getattr(request.app.state,'_dfm_execution',None)
    if value is None:raise ApiProblem('operation_unavailable')
    return value


async def action(call,*args,**kwargs):
    try:return await call(*args,**kwargs)
    except ExecutionError as error:
        status=404 if error.code=='execution_not_found' else 503 if error.code in ('execution_unavailable','recovery_required') else 409 if error.code in ('execution_busy','execution_conflict','source_changed','preparation_expired') else 422
        return JSONResponse({'error':{'code':error.code,'message':MESSAGES.get(error.code,'Операция исполнения отклонена; проверьте безопасный код ошибки')}},status_code=status)
    except Exception:raise ApiProblem('internal_error') from None


MESSAGES={
    'target_forbidden':'Запись запрещена: сначала явно разрешите таблицу назначения и режим загрузки',
    'target_confirmation_required':'Подтвердите каждое назначение и последствия запуска',
    'unsupported_profile':'Поток выходит за пределы поддерживаемого профиля исполнения',
    'execution_busy':'Очередь исполнения заполнена',
    'execution_conflict':'Состояние запуска изменилось; обновите сведения',
    'recovery_required':'Новые запуски заблокированы до сверки неопределённых результатов или cleanup',
    'preparation_expired':'Подготовка устарела; подготовьте сохранённую версию снова',
    'source_changed':'Конфигурация подключения изменилась; сохранённая версия не перепривязана',
    'invalid_version':'Сохранённая версия недоступна или не прошла проверку',
}


@router.get('/capabilities')
async def capabilities(request:Request):
    await inputs(request)
    value=getattr(request.app.state,'_dfm_execution',None)
    return {'enabled':value is not None,'admission_blocked':value.blocked if value is not None else True,
        'max_active':1,'queue_capacity':4,'runtime':'duckdb-2.0.1/pg14-18-v1','profile_version':1}


@router.get('/permissions')
async def permissions(request:Request):
    await inputs(request)
    return await action(controller(request).db,'grants')


@router.post('/permissions',status_code=201,openapi_extra=body_docs(GrantInput))
async def grant(request:Request):
    body=await inputs(request,GrantInput)
    if not body.confirm_destination:raise ApiProblem('validation_error',('request',))
    reference={'source_id':str(identifier(body.source_id)),'snapshot_id':str(identifier(body.snapshot_id)),'object_index':body.object_index}
    return await action(controller(request).db,'grant',reference,body.modes,write=True)


@router.delete('/permissions/{permission_id}',status_code=204)
async def revoke(permission_id:str,request:Request):
    await inputs(request)
    result=await action(controller(request).db,'revoke',identifier(permission_id),write=True)
    return result if isinstance(result,Response) else Response(status_code=204)


@router.post('/preparations',status_code=202,openapi_extra=body_docs(PrepareInput))
async def prepare(request:Request):
    body=await inputs(request,PrepareInput)
    return await action(controller(request).prepare,identifier(body.pipeline_id),body.version,body.limits,body.strategy)


@router.get('/runs')
async def runs(request:Request):
    await inputs(request,allow_query=('offset','limit','state','search','sort'))
    q=request.query_params;state=q.get('state');sort=q.get('sort','created_at');search=q.get('search','')
    if state is not None and state not in {s.value for s in State} or sort not in ('created_at','pipeline','state') or len(search)>255:
        raise ApiProblem('validation_error',('request',))
    return await action(controller(request).db,'list',offset=number(q.get('offset','0'),minimum=0,maximum=100000),
        limit=number(q.get('limit','50'),maximum=100),state=state,sort=sort,search=search)


@router.get('/runs/{run_id}')
async def get_run(run_id:str,request:Request):
    await inputs(request)
    return await action(controller(request).db,'read',identifier(run_id))


@router.get('/runs/{run_id}/plan')
async def get_plan(run_id:str,request:Request):
    await inputs(request)
    return await action(controller(request).plan,identifier(run_id))


@router.get('/runs/{run_id}/nodes')
async def nodes(run_id:str,request:Request):
    await inputs(request)
    return await action(controller(request).db,'nodes',identifier(run_id))


@router.get('/runs/{run_id}/targets')
async def targets(run_id:str,request:Request):
    await inputs(request)
    return await action(controller(request).db,'targets',identifier(run_id))


@router.get('/runs/{run_id}/metrics')
async def run_metrics(run_id:str,request:Request):
    await inputs(request)
    result=await action(controller(request).db,'read',identifier(run_id))
    return result if isinstance(result,Response) else result['metrics']


@router.get('/runs/{run_id}/events')
async def events(run_id:str,request:Request):
    await inputs(request,allow_query=('after','limit'))
    q=request.query_params
    return await action(controller(request).db,'events',identifier(run_id),after=number(q.get('after','0'),minimum=0,maximum=2000),
        limit=number(q.get('limit','100'),maximum=100))


@router.post('/runs/{run_id}/start',openapi_extra=body_docs(LaunchInput))
async def launch(run_id:str,request:Request):
    body=await inputs(request,LaunchInput)
    return await action(controller(request).launch,identifier(run_id),identifier(body.idempotency_key),body.confirmed_targets,body.acknowledge_effects,**({"export":body.export.model_dump()} if body.export else {}))


@router.post('/runs/{run_id}/cancel')
async def cancel(run_id:str,request:Request):
    await inputs(request)
    return await action(controller(request).cancel,identifier(run_id))


@router.post('/runs/{run_id}/resolve',openapi_extra=body_docs(ResolutionInput))
async def resolve(run_id:str,request:Request):
    body=await inputs(request,ResolutionInput)
    return await action(controller(request).resolve,identifier(run_id),body.run_confirmation,[o.model_dump() for o in body.outcomes],body.external_effects_verified)


@router.post('/runs/{run_id}/object-cleanup',openapi_extra=body_docs(ObjectCleanupInput))
async def object_cleanup(run_id:str,request:Request):
    body=await inputs(request,ObjectCleanupInput);identifier_value=identifier(run_id)
    if body.run_confirmation!=run_id or not body.confirm_abort_owned_uploads:raise ApiProblem('validation_error',('request',))
    owner=controller(request)
    async with owner.lock:
        import asyncio
        await asyncio.to_thread(owner.lease.check)
        if owner.current==identifier_value:raise ApiProblem('collection_busy')
        row=await owner.db('read',identifier_value)
        if not row['cleanup_confirmed']:raise ApiProblem('operation_unavailable')
        if row['state'] not in ('IN_DOUBT','RECOVERY_REQUIRED','PARTIAL','FAILED','CANCELLED'):raise ApiProblem('validation_error',('request',))
        spec=await owner.db('specification',identifier_value);outcomes=await owner.db('targets',identifier_value)
        from dataflow_manager.connectors.api import ConnectorRunner
        from dataflow_manager.connectors.service import ConnectionService
        from dataflow_manager.services.connection_check import _policy_snapshot
        from starlette.concurrency import run_in_threadpool
        service=ConnectionService(request.app.state._dfm_db_resources[1],None)
        total=0
        runner=ConnectorRunner()
        try:
            for target in spec['physical_plan']['targets']:
                binding=target['binding'];outcome=next(o for o in outcomes if o['node_id']==target['node_id'])
                pending=outcome.get('effects',{}).get('pending_uploads',[])
                if binding.get('connector_id')!='s3' or not pending:continue
                # With a lost Create response, a zero-result listing cannot
                # prove that an in-flight remote request has finished. Require
                # explicit external settlement attestation before clearing it.
                if any(u['upload_id'] is None for u in pending) and not body.confirm_remote_requests_settled:
                    raise ApiProblem('validation_error',('request',))
                prefix=dict(binding['path'])['prefix']+run_id+'/'+target['node_id']+'/'
                keys=[u['key'] for u in pending]
                if any(not k.startswith(prefix) for k in keys):raise ApiProblem('validation_error',('request',))
                source=await run_in_threadpool(service.worker_snapshot,UUID(binding['source_id']))
                if source['revision']!=binding['source_revision']:raise ApiProblem('metadata_conflict')
                result=await runner.run(identifier_value,{'source':source,'fernet_key':owner.key,'ca_file':owner.ca_file,
                    'policy':owner.policy,'operation':'cleanup','parameters':{'keys':keys,'upload_id':pending[0]['upload_id']}})
                if result.get('cleanup_confirmed') is not True:raise ApiProblem('operation_unavailable')
                effect={**outcome['effects'],'pending_uploads':[],'cleanup_confirmed':True}
                await owner.db('target_update',identifier_value,target['node_id'],{'effects':effect},write=True)
                total+=result['aborted_uploads']
        finally:await runner.shutdown()
        active=await owner.db('active')
        owner.blocked=any(r['state'] in ('IN_DOUBT','RECOVERY_REQUIRED') or not r['cleanup_confirmed'] for r in active)
        owner.wake.set()
        # This verifies multipart cleanup only; data publication/unknown rows
        # remain unresolved until the existing explicit operator attestation.
        return {'aborted_uploads':total,'cleanup_confirmed':True,'external_effects_resolution_required':True}


class SparkProfileInput(StrictInput):
    cluster:str=Field(pattern='^[a-z][a-z0-9_-]{0,47}$')


class SparkPreviewInput(SparkProfileInput):
    pipeline_id:str
    version:int=Field(ge=1,le=2147483647)
    limits:dict|None=None


@router.get('/backends')
async def backends(request:Request):
    await inputs(request)
    async def get():
        from .spark import profiles,identity,OPS
        from .backends import resource_block,DISTRIBUTED_PROFILE
        isolated=getattr(getattr(request.app.state,'_dfm_execution',None),'engineering',None)
        return dict(default='local',engineering=isolated.engine['cluster'] if isolated else None,profile=DISTRIBUTED_PROFILE,operations=OPS,blocked=resource_block(),
                    clusters=[identity(k,v) for k,v in profiles().items()])
    return await action(get)


@router.post('/backends/check',openapi_extra=body_docs(SparkProfileInput))
async def check_backend(request:Request):
    body=await inputs(request,SparkProfileInput)
    async def probe():
        import asyncio
        from .spark import SparkBackend
        backend=SparkBackend(body.cluster,request.app.state._dfm_check_policy)
        return await asyncio.to_thread(backend.capabilities)
    return await action(probe)


@router.post('/backends/preview',openapi_extra=body_docs(SparkPreviewInput))
async def preview_backend(request:Request):
    body=await inputs(request,SparkPreviewInput)
    pipeline=identifier(body.pipeline_id)
    async def preview():
        import asyncio
        from .spark import SparkBackend
        from .backends import resource_block
        backend=SparkBackend(body.cluster,request.app.state._dfm_check_policy)
        frozen=await controller(request).db('version',pipeline,body.version)
        from .backends import IncompatibleNode
        try:
            isolated=getattr(controller(request),'engineering',None)
            limits=isolated.limits if isolated and body.limits is None else body.limits
            summary=await asyncio.to_thread(backend.validate,frozen,limits)
        except IncompatibleNode as error:
            return dict(incompatible_node=error.node,blocked=error.code)
        plan=summary.pop('plan')
        return dict(**summary,identity=backend.identity(),operations=[s['op'] for s in plan['steps']],
                    blocked=resource_block(plan['limits']),version=body.version)
    return await action(preview)


@router.post('/backends/preparations',status_code=202,openapi_extra=body_docs(SparkPreviewInput))
async def prepare_spark(request:Request):
    body=await inputs(request,SparkPreviewInput)
    return await action(controller(request).prepare,identifier(body.pipeline_id),body.version,
                        body.limits,'local',cluster=body.cluster)
