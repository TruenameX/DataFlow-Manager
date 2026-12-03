"""Explicit collection jobs and saved-repository reads; safe error envelopes."""
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool

from dataflow_manager.api.routes import ApiProblem, _inputs
from dataflow_manager.metadata.runner import CollectionError
from dataflow_manager.metadata.service import MetadataService
from dataflow_manager.metadata.domain import compare_objects, compare_snapshots, export, ddl
from dataflow_manager.services.sources import ServiceError

router = APIRouter(prefix='/api/v1',tags=['metadata'])


class CollectionInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    schemas: list[str] = Field(min_length=1,max_length=100)

    @field_validator('schemas')
    @classmethod
    def valid_schemas(cls, value):
        if len(set(value))!=len(value) or any(not 1<=len(s.encode())<=63 or '\x00' in s for s in value):
            raise ValueError('invalid_scope')
        return value


class ComparisonInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    left: UUID
    right: UUID
    left_object: int | None = Field(default=None,ge=0,le=4999)
    right_object: int | None = Field(default=None,ge=0,le=4999)
    offset: int = Field(default=0,ge=0,le=5000)
    limit: int = Field(default=100,ge=1,le=200)


class ExportInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    format: str = Field(pattern='^(json|csv|markdown)$')
    include_sensitive: bool = False
    object: int | None = Field(default=None,ge=0,le=4999)


def identifier(value):
    try:
        result = UUID(value)
        if result.version!=4 or str(result)!=value:
            raise ValueError
        return result
    except (ValueError,TypeError,AttributeError):
        raise ApiProblem('validation_error',('id',)) from None


def service(request):
    resources = getattr(request.app.state,'_dfm_db_resources',None)
    if resources is None:
        raise ApiProblem('operation_unavailable')
    return MetadataService(resources[1])


async def execute(request, method, *args, **kwargs):
    try:
        return await run_in_threadpool(service(request).run,method,*args,**kwargs)
    except ServiceError as error:
        raise ApiProblem(error.code,error.fields) from None
    except ApiProblem:
        raise
    except Exception:
        raise ApiProblem('internal_error') from None


def jobs(request):
    value = getattr(request.app.state,'_dfm_metadata_jobs',None)
    if value is None:
        raise ApiProblem('operation_unavailable')
    return value


@router.post('/sources/{source_id}/metadata/schemas',status_code=202)
async def discover_schemas(source_id: str, request: Request):
    source_id,_ = await _inputs(request,source_id=source_id)
    try:
        return jobs(request).start(request.app.state,source_id,[],discover=True)
    except (CollectionError,ServiceError) as error:
        raise ApiProblem(error.code) from None


@router.post('/sources/{source_id}/metadata/collections',status_code=202,
             openapi_extra={'requestBody':{'required':True,'content':{'application/json':{'schema':CollectionInput.model_json_schema()}}}})
async def collect_metadata(source_id: str, request: Request):
    source_id,body = await _inputs(request,CollectionInput,source_id)
    try:
        return jobs(request).start(request.app.state,source_id,body.schemas)
    except (CollectionError,ServiceError) as error:
        raise ApiProblem(error.code) from None


@router.get('/metadata/jobs/{job_id}')
async def get_job(job_id: str,request: Request):
    await _inputs(request)
    value = jobs(request).get(identifier(job_id))
    if value is None:
        raise ApiProblem('job_not_found')
    return value


@router.delete('/metadata/jobs/{job_id}')
async def cancel_job(job_id: str,request: Request):
    await _inputs(request)
    value = await jobs(request).cancel(identifier(job_id))
    if value is None:
        raise ApiProblem('job_not_found')
    return value


@router.get('/sources/{source_id}/metadata/snapshots')
async def history(source_id: str,request: Request):
    source_id,_ = await _inputs(request,source_id=source_id)
    return await execute(request,'history',source_id)


@router.get('/sources/{source_id}/metadata/current')
async def current(source_id: str,request: Request):
    source_id,_ = await _inputs(request,source_id=source_id)
    values = await execute(request,'history',source_id)
    return values[0] if values else None


@router.get('/metadata/snapshots/{snapshot_id}')
async def snapshot(snapshot_id: str,request: Request):
    await _inputs(request)
    return await execute(request,'get',identifier(snapshot_id))


@router.delete('/metadata/snapshots/{snapshot_id}',status_code=204)
async def delete_snapshot(snapshot_id: str,request: Request):
    await _inputs(request)
    await execute(request,'delete',identifier(snapshot_id),write=True)
    return Response(status_code=204)


@router.get('/metadata/snapshots/{snapshot_id}/objects')
async def objects(snapshot_id: str,request: Request):
    query = request.query_params
    if set(query)-{'offset','limit','schema','kind','name','search'} or any(len(query.getlist(k))!=1 for k in query):
        raise ApiProblem('validation_error',('request',))
    try:
        offset,limit = int(query.get('offset','0')),int(query.get('limit','100'))
        if not 0<=offset<=5000 or not 1<=limit<=200 or len(query.get('search',''))>200:
            raise ValueError
        if await request.body():
            raise ValueError
    except ValueError:
        raise ApiProblem('validation_error',('request',)) from None
    return await execute(request,'objects',identifier(snapshot_id),offset=offset,limit=limit,
                         schema=query.get('schema'),kind=query.get('kind'),name=query.get('name'),search=query.get('search',''))


def object_index(value):
    try:
        result = int(value)
        if not 0<=result<=4999:
            raise ValueError
        return result
    except (ValueError,TypeError):
        raise ApiProblem('validation_error',('request',)) from None


@router.get('/metadata/search')
async def search_metadata(request: Request):
    query = request.query_params
    try:
        if (set(query)-{'search','source','kind','offset'} or await request.body()
                or any(len(query.getlist(k))!=1 for k in query)
                or not 1<=len(query.get('search',''))<=200):
            raise ValueError
        offset = int(query.get('offset','0'))
        if not 0<=offset<=10000:
            raise ValueError
    except ValueError:
        raise ApiProblem('validation_error',('request',)) from None
    return await execute(request,'search',query['search'],source_id=identifier(query['source']) if query.get('source') else None,
                         kind=query.get('kind'),offset=offset)


@router.get('/metadata/snapshots/{snapshot_id}/objects/{index}')
async def object_detail(snapshot_id: str,index: str,request: Request):
    await _inputs(request)
    return await execute(request,'object',identifier(snapshot_id),object_index(index))


@router.get('/metadata/snapshots/{snapshot_id}/objects/{index}/ddl')
async def object_ddl(snapshot_id: str,index: str,request: Request):
    await _inputs(request)
    obj = await execute(request,'object',identifier(snapshot_id),object_index(index))
    return {'text':ddl(obj),'provenance':'generated_incomplete','sensitive':True}


@router.post('/metadata/compare',openapi_extra={'requestBody':{'required':True,'content':{'application/json':{'schema':ComparisonInput.model_json_schema()}}}})
async def compare(request: Request):
    _,body = await _inputs(request,ComparisonInput)
    if (body.left_object is None)!=(body.right_object is None):
        raise ApiProblem('validation_error',('request',))
    if body.left_object is not None:
        a = await execute(request,'object',body.left,body.left_object)
        b = await execute(request,'object',body.right,body.right_object)
        return {'mode':'objects','items':[compare_objects(a,b)],'total':1}
    a = await execute(request,'get',body.left,full=True)
    b = await execute(request,'get',body.right,full=True)
    if a['source_id']!=b['source_id']:
        raise ApiProblem('validation_error',('request',))
    items = compare_snapshots(a['payload'],b['payload'])
    return {'mode':'snapshots','items':items[body.offset:body.offset+body.limit],
            'total':len(items),'counts':{s:sum(i['status']==s for i in items) for s in ('added','removed','modified','unchanged','unknown')}}


@router.post('/metadata/snapshots/{snapshot_id}/export',openapi_extra={'requestBody':{'required':True,'content':{'application/json':{'schema':ExportInput.model_json_schema()}}}})
async def export_snapshot(snapshot_id: str,request: Request):
    _,body = await _inputs(request,ExportInput)
    value = await execute(request,'get',identifier(snapshot_id),full=True)
    payload = value['payload']
    if body.object is not None:
        if body.object>=len(payload['objects']):
            raise ApiProblem('snapshot_not_found')
        payload = {**payload,'objects':[payload['objects'][body.object]]}
    data,mime = export(payload,body.format,body.include_sensitive)
    extension = 'md' if body.format=='markdown' else body.format
    return Response(data,media_type=mime,headers={'Content-Disposition':f'attachment; filename="metadata.{extension}"'})
