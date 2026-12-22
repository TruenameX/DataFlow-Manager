"""Safe connector catalog and versioned connection boundary."""
from typing import Annotated
from fastapi import APIRouter,Request,Response
from pydantic import BaseModel,ConfigDict,Field,field_validator
from starlette.concurrency import run_in_threadpool
from dataflow_manager.api.schemas import _name
from dataflow_manager.api.routes import _inputs,ApiProblem
from dataflow_manager.services.sources import ServiceError
from dataflow_manager.pipelines.api import inputs, identifier as snapshot_uuid, body_docs
from .registry import registry
from .service import ConnectionService
from .sdk import ConnectorError
from dataflow_manager.metadata.runner import MetadataRunner,CollectionError
from dataflow_manager.services.connection_check import _policy_snapshot

router=APIRouter(prefix='/api/v1',tags=['connectors'])


class ConnectorRunner(MetadataRunner):
    worker_module='dataflow_manager.connectors.worker'

    rss_limit_mb = 512

    async def read_output(self, process):
        # A run has a dedicated monitor for the entire lifetime. Keep one-shot
        # reads outside a run guarded as well.
        if self.guards:
            return await super().read_output(process)
        import asyncio
        from dataflow_manager.security.resource_limits import RssGuard
        guard = RssGuard(self.rss_limit_mb)
        while True:
            try:
                return await asyncio.wait_for(super().read_output(process), timeout=.25)
            except TimeoutError:
                await guard.sample(process)
                if guard.error:
                    raise CollectionError(guard.error)

    additional_errors=ConnectorError.CODES


class DeclaredField(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    name:str=Field(min_length=1,max_length=255)
    data_type:str=Field(min_length=1,max_length=255)
    nullable:bool=True


class MetadataRequest(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    name:str=Field(min_length=1,max_length=1024)
    format:str|None=None
    columns:list[DeclaredField]|None=Field(default=None,max_length=128)
    sample_data_read:bool=False
    files:list[str]|None=Field(default=None,min_length=1,max_length=250)
    options:dict=Field(default_factory=dict)
    max_rows_per_file:int|None=Field(default=None,ge=1,le=10000)
    partition_columns:list[str]=Field(default_factory=list,max_length=8)
    partition_filters:dict[str,str|None]=Field(default_factory=dict)
    pattern:str|None=Field(default=None,max_length=128)
    manifest_key:str|None=Field(default=None,max_length=1024)
    database:str|None=Field(default=None,min_length=1,max_length=128)
    schema_name:str|None=Field(default=None,min_length=1,max_length=128)


class DiscoveryRequest(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    prefix:str|None=Field(default=None,max_length=1024)
    cursor:str|None=Field(default=None,max_length=4096)
    limit:int=Field(default=100,ge=1,le=500)


class CompareDatasets(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    left_snapshot:str
    right_snapshot:str
    left_index:int=Field(ge=0,lt=5000)
    right_index:int=Field(ge=0,lt=5000)


async def remote(request,identifier,operation,parameters=None):
    state=request.app.state
    if not all(getattr(state,k,None) is not None for k in ('_dfm_check_key','_dfm_check_policy','_dfm_check_ca')):
        raise ApiProblem('operation_unavailable')
    source=await execute(request,'worker_snapshot',identifier)
    if not source['read_enabled']:raise ApiProblem('operation_unavailable')
    if parameters and '_iceberg' in parameters:
        if source['connector_id']!='local_fs':raise ApiProblem('operation_unavailable')
        if parameters.get('revision',source['revision'])!=source['revision']:raise ApiProblem('metadata_conflict')
    if source['connector_id']=='postgresql':raise ApiProblem('validation_error',('request',))
    runner=getattr(state,'_dfm_connector_runner',None)
    if runner is None:state._dfm_connector_runner=runner=ConnectorRunner()
    endpoint_host=source['configuration'].get('host')
    if source['connector_id']=='s3' and source['configuration'].get('addressing')=='virtual':
        endpoint_host=source['configuration']['bucket']+'.'+endpoint_host
    payload={'source':source,'fernet_key':state._dfm_check_key,'ca_file':state._dfm_check_ca,
        'policy':_policy_snapshot(state._dfm_check_policy,endpoint_host) if endpoint_host else [],
        'operation':operation,'parameters':parameters or {}}
    try:result=await runner.run(identifier,payload)
    except CollectionError as error:
        if error.code=='collection_busy':raise ApiProblem('collection_busy') from None
        return {'status':'failed','error_category':error.code}
    current=await execute(request,'worker_snapshot',identifier)
    if current['revision']!=source['revision']:raise ApiProblem('metadata_conflict')
    if operation=='metadata':return await execute(request,'publish_metadata',identifier,source['revision'],result)
    return result


class CreateConnection(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    connector_id:str=Field(max_length=32)
    connector_config_version:int=1
    name:str
    description:str=Field(default='',max_length=2000)
    configuration:dict
    authentication_method:str
    credentials:dict=Field(repr=False,json_schema_extra={'writeOnly':True})
    read_enabled:bool=True

    @field_validator('name')
    @classmethod
    def name_value(cls,value):return _name(value)


class DeleteConnection(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    revision:str=Field(max_length=40)


class UpdateConnection(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    revision:str=Field(max_length=40)
    name:str
    description:str=Field(default='',max_length=2000)
    configuration:dict
    authentication_method:str
    credentials:dict|None=Field(default=None,repr=False,json_schema_extra={'writeOnly':True})
    read_enabled:bool=True

    @field_validator('name')
    @classmethod
    def name_value(cls,value):return _name(value)


async def execute(request,method,*args):
    resources=getattr(request.app.state,'_dfm_db_resources',None)
    if resources is None:raise ApiProblem('operation_unavailable')
    service=ConnectionService(resources[1],getattr(request.app.state,'_dfm_crypto',None))
    try:return await run_in_threadpool(getattr(service,method),*args)
    except ServiceError as error:raise ApiProblem(error.code,error.fields) from None
    except ConnectorError as error:
        raise ApiProblem('operation_unavailable' if error.code=='driver_unavailable' else 'validation_error',('request',)) from None
    except Exception:raise ApiProblem('internal_error') from None


@router.get('/connectors')
async def catalog(request:Request):
    await _inputs(request)
    return [d.public() for d in registry.list()]


@router.get('/connectors/{connector_id}')
async def descriptor(connector_id:str,request:Request):
    await _inputs(request)
    try:return registry.get(connector_id).public()
    except ConnectorError:raise ApiProblem('route_not_found') from None


@router.get('/connections')
async def connections(request:Request):
    await _inputs(request)
    return await execute(request,'list_connections')


@router.post('/connections',status_code=201)
async def create(request:Request):
    _,body=await _inputs(request,CreateConnection)
    return await execute(request,'create_connection',body.model_dump())


@router.get('/connections/{source_id}')
async def connection(source_id:str,request:Request):
    identifier,_=await _inputs(request,source_id=source_id)
    return await execute(request,'get_connection',identifier)


@router.delete('/connections/{source_id}',status_code=204)
async def delete(source_id:str,request:Request):
    identifier,body=await _inputs(request,DeleteConnection,source_id)
    await execute(request,'delete_connection',identifier,body.revision)
    return Response(status_code=204)


@router.patch('/connections/{source_id}')
async def update(source_id:str,request:Request):
    identifier,body=await _inputs(request,UpdateConnection,source_id)
    return await execute(request,'update_connection',identifier,body.model_dump())


@router.post('/connections/{source_id}/check')
async def check(source_id:str,request:Request):
    identifier,_=await _inputs(request,source_id=source_id)
    source=await execute(request,'get_connection',identifier)
    if source['connector_id']=='postgresql':
        from dataflow_manager.api.routes import check_source
        return await check_source(source_id,request)
    return await remote(request,identifier,'check')


@router.post('/connections/{source_id}/discover')
async def discover(source_id:str,request:Request):
    identifier,body=await _inputs(request,DiscoveryRequest if await request.body() else None,source_id)
    return await remote(request,identifier,'discover',body.model_dump(exclude_none=True) if body else {})


@router.post('/connections/{source_id}/metadata')
async def metadata(source_id:str,request:Request):
    identifier,body=await _inputs(request,MetadataRequest,source_id)
    return await remote(request,identifier,'metadata',body.model_dump())


@router.get('/connections/{source_id}/snapshots')
async def snapshots(source_id:str,request:Request):
    identifier,_=await _inputs(request,source_id=source_id)
    return await execute(request,'snapshots',identifier)


@router.get('/connector-snapshots/{source_id}')
async def snapshot(source_id:str,request:Request):
    identifier,_=await _inputs(request,source_id=source_id)
    return await execute(request,'snapshot',identifier)


@router.post('/connector-snapshots/compare')
async def compare(request:Request):
    from dataflow_manager.api.schemas import validate_source_id
    from .metadata import compare_datasets
    _,body=await _inputs(request,CompareDatasets)
    try:left,right=validate_source_id(body.left_snapshot),validate_source_id(body.right_snapshot)
    except ValueError:raise ApiProblem('validation_error',('request',)) from None
    a=await execute(request,'snapshot',left);b=await execute(request,'snapshot',right)
    try:return compare_datasets(a['payload']['objects'][body.left_index],b['payload']['objects'][body.right_index])
    except (IndexError,KeyError):raise ApiProblem('snapshot_not_found') from None


@router.post('/connections/{source_id}/preview')
@router.post('/connections/{source_id}/sheets')
async def preview(source_id:str,request:Request,response:Response):
    identifier,body=await _inputs(request,MetadataRequest,source_id)
    response.headers['Cache-Control']='no-store'
    return await remote(request,identifier,request.url.path.rsplit('/',1)[1],body.model_dump())


class PartitionReference(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    snapshot_id: str
    object_index: int = Field(default=0, ge=0, le=0)  # one HDFS Dataset per snapshot


class PartitionQuery(PartitionReference):
    compare_to: str | None = None


class PartitionSelection(PartitionReference):
    partition_ids: list[Annotated[str, Field(pattern=r'^[0-9a-f]{24}$')]] = Field(min_length=1, max_length=250)


@router.post('/connector-snapshots/partitions', openapi_extra=body_docs(PartitionQuery))
async def partitions(request: Request):
    body = await inputs(request, PartitionQuery)
    previous = snapshot_uuid(body.compare_to) if body.compare_to is not None else None
    return await execute(request, 'partition_catalog', snapshot_uuid(body.snapshot_id),
                         body.object_index, previous)


@router.post('/connector-snapshots/partition-selection', openapi_extra=body_docs(PartitionSelection))
async def partition_selection(request: Request):
    body = await inputs(request, PartitionSelection)
    return await execute(request, 'partition_selection', snapshot_uuid(body.snapshot_id),
                         body.object_index, body.partition_ids)


class LakeRequest(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    action: str = Field(pattern=r'^(register|inspect|save|preview)$')
    metadata: str | None = Field(default=None,min_length=1,max_length=1024)
    name: str | None = Field(default=None,min_length=1,max_length=128)
    namespace: str | None = Field(default=None,min_length=1,max_length=128)
    registration: str | None = Field(default=None,max_length=36)
    snapshot: str | None = Field(default=None,pattern=r'^[1-9][0-9]{0,18}$')
    utc: str | None = Field(default=None,min_length=20,max_length=24)
    plan_hash: str | None = Field(default=None,pattern=r'^[0-9a-f]{64}$')


@router.get('/connections/{source_id}/lakehouse')
async def lake_catalog(source_id:str,request:Request):
    identifier,_=await _inputs(request,source_id=source_id)
    return await execute(request,'lake_catalog',identifier)


@router.post('/connections/{source_id}/lakehouse',openapi_extra=body_docs(LakeRequest))
async def lakehouse(source_id:str,request:Request,response:Response):
    response.headers['Cache-Control']='no-store'
    identifier=snapshot_uuid(source_id)
    body=await inputs(request,LakeRequest)
    params=body.model_dump(exclude_none=True)
    payload={'_iceberg':params}
    invalid=ApiProblem('validation_error',('request',))
    if body.action=='register':
        if set(params)!={'action','metadata','name','namespace'}:raise invalid
        if not all(s.strip() and s.isprintable() for s in (body.name,body.namespace)):raise invalid
    else:
        if not body.registration or body.snapshot and body.utc or {'name','namespace','metadata'} & params.keys():
            raise invalid
        if body.action in ('save','preview') and not body.plan_hash:raise invalid
        saved=await execute(request,'snapshot',snapshot_uuid(body.registration))
        if saved['source_id']!=str(identifier) or saved['payload'].get('connector_id')!='local_fs':raise invalid
        obj=saved['payload']['objects'][0]
        view=obj['native_metadata'].get('iceberg')
        if not view or view['action']!='register':raise invalid
        payload['revision']=saved['source_revision']
        params.update(metadata=view['pin']['metadata'],registered_hash=view['pin']['metadata_hash'],
                      name=obj['name'],namespace=view['namespace'])
    op='metadata' if body.action in ('register','save') else 'preview'
    return await remote(request,identifier,op,payload)
