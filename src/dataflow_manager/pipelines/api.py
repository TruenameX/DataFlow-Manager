"""Bounded HTTP boundary for declarative pipeline design; no execution endpoint."""
from email.message import Message
import json
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from dataflow_manager.api.routes import ApiProblem
from dataflow_manager.services.sources import ServiceError
from .definition import MAX_BYTES
from .registry import registry_data
from .service import PipelineService

router=APIRouter(prefix='/api/v1/pipelines',tags=['pipelines'])


class StrictInput(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)


class CreateInput(StrictInput):
    name:str=Field(min_length=1,max_length=255)
    description:str=Field(default='',max_length=4096)
    definition:dict=Field(default_factory=lambda:{'format_version':1,'nodes':[],'edges':[]})
    layout:dict|None=None


class PatchInput(StrictInput):
    expected_revision:int=Field(ge=1,le=2147483647)
    name:str|None=Field(default=None,min_length=1,max_length=255)
    description:str|None=Field(default=None,max_length=4096)
    definition:dict|None=None
    layout:dict|None=None


class RevisionInput(StrictInput):
    expected_revision:int=Field(ge=1,le=2147483647)


class RestoreInput(RevisionInput):
    version:int=Field(ge=1,le=2147483647)


class ValidateInput(StrictInput):
    definition:dict|None=None


class DuplicateInput(StrictInput):
    name:str|None=Field(default=None,min_length=1,max_length=255)


class BindingInput(StrictInput):
    source_id:str
    snapshot_id:str
    object_index:int=Field(ge=0,le=4999)


class BindingRemap(BindingInput):
    node_id:str=Field(min_length=1,max_length=80)


class ImportInput(CreateInput):
    bindings:list[BindingRemap]=Field(default_factory=list,max_length=200)
    # Export marker is informational. Imported identities still require explicit remaps.
    format_version:int=Field(default=1,ge=1,le=1)
    binding_policy:str|None=Field(default=None,max_length=100)


class CompareInput(StrictInput):
    left:int=Field(ge=1,le=2147483647)
    right:int=Field(ge=1,le=2147483647)


def body_docs(schema):
    return {'requestBody':{'required':True,'content':{'application/json':{'schema':schema.model_json_schema()}}}}


def identifier(value):
    try:
        result=UUID(value)
        if result.version!=4 or str(result)!=value:
            raise ValueError
        return result
    except (ValueError,TypeError,AttributeError):
        raise ApiProblem('validation_error',('id',)) from None


def number(value, *, minimum=1, maximum=2147483647):
    try:
        if not isinstance(value,str) or not value.isascii() or not value.isdecimal():
            raise ValueError
        result=int(value)
        if not minimum<=result<=maximum:
            raise ValueError
        return result
    except (ValueError,TypeError):
        raise ApiProblem('validation_error',('request',)) from None


def query(request, allowed=()):
    values=request.query_params
    if set(values)-set(allowed) or any(len(values.getlist(k))!=1 for k in values):
        raise ApiProblem('validation_error',('request',))
    return values


def _pairs(items):
    result={}
    for key,value in items:
        if key in result:
            raise ValueError
        result[key]=value
    return result


def _constant(value):
    raise ValueError


async def inputs(request,schema=None,*,allow_query=()):
    query(request,allow_query)
    data=bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data)>MAX_BYTES:
            raise ApiProblem('payload_too_large')
    if schema is None:
        if data:
            raise ApiProblem('validation_error',('request',))
        return None
    if not data:
        raise ApiProblem('validation_error',('request',))
    mime=Message();mime['content-type']=request.headers.get('content-type','')
    params=mime.get_params() or []
    if (not params or params[0][0].lower()!='application/json' or len(params)>2
            or (len(params)==2 and (params[1][0].lower()!='charset' or str(params[1][1]).lower()!='utf-8'))):
        raise ApiProblem('unsupported_media_type')
    try:
        raw=json.loads(data.decode('utf-8'),object_pairs_hook=_pairs,parse_constant=_constant)
    except (UnicodeError,ValueError,RecursionError):
        raise ApiProblem('malformed_json') from None
    try:
        value=schema.model_validate(raw)
    except ValidationError:
        raise ApiProblem('validation_error',('request',)) from None
    return value


def service(request):
    resources=getattr(request.app.state,'_dfm_db_resources',None)
    if resources is None:
        raise ApiProblem('operation_unavailable')
    return PipelineService(resources[1])


async def execute(request,method,*args,**kwargs):
    try:
        return await run_in_threadpool(service(request).run,method,*args,**kwargs)
    except ServiceError as error:
        raise ApiProblem(error.code,error.fields) from None
    except ApiProblem:
        raise
    except Exception:
        raise ApiProblem('internal_error') from None


@router.get('/registry')
async def registry(request:Request):
    await inputs(request)
    return registry_data()


@router.post('/bindings',openapi_extra=body_docs(BindingInput))
async def binding(request:Request):
    body=await inputs(request,BindingInput)
    return await execute(request,'binding',identifier(body.source_id),identifier(body.snapshot_id),body.object_index)


@router.post('/import',status_code=201,openapi_extra=body_docs(ImportInput))
async def import_pipeline(request:Request):
    body=await inputs(request,ImportInput)
    values=body.model_dump(exclude={'format_version','binding_policy'})
    if len({r['node_id'] for r in values['bindings']})!=len(values['bindings']):
        raise ApiProblem('validation_error',('request',))
    return await execute(request,'import',values,write=True)


@router.get('')
async def list_pipelines(request:Request):
    await inputs(request,allow_query=('offset','limit'))
    q=request.query_params
    return await execute(request,'list',offset=number(q.get('offset','0'),minimum=0,maximum=100000),
                         limit=number(q.get('limit','100'),maximum=100))


@router.post('',status_code=201,openapi_extra=body_docs(CreateInput))
async def create_pipeline(request:Request):
    body=await inputs(request,CreateInput)
    return await execute(request,'create',body.model_dump(),write=True)


@router.get('/{pipeline_id}')
async def get_pipeline(pipeline_id:str,request:Request):
    await inputs(request)
    return await execute(request,'get',identifier(pipeline_id))


@router.patch('/{pipeline_id}',openapi_extra=body_docs(PatchInput))
async def update_pipeline(pipeline_id:str,request:Request):
    body=await inputs(request,PatchInput)
    values=body.model_dump(exclude_unset=True)
    if any(v is None for v in values.values()):
        raise ApiProblem('validation_error',('request',))
    return await execute(request,'update',identifier(pipeline_id),values,write=True)


@router.delete('/{pipeline_id}',status_code=204)
async def delete_pipeline(pipeline_id:str,request:Request):
    await inputs(request,allow_query=('expected_revision',))
    revision=number(request.query_params.get('expected_revision'))
    await execute(request,'delete',identifier(pipeline_id),revision,write=True)
    return Response(status_code=204)


@router.post('/{pipeline_id}/validate',openapi_extra=body_docs(ValidateInput))
async def validate_pipeline(pipeline_id:str,request:Request):
    body=await inputs(request,ValidateInput)
    return await execute(request,'validate',identifier(pipeline_id),body.definition)


@router.get('/{pipeline_id}/versions')
async def versions(pipeline_id:str,request:Request):
    await inputs(request,allow_query=('offset','limit'))
    q=request.query_params
    return await execute(request,'versions',identifier(pipeline_id),
        offset=number(q.get('offset','0'),minimum=0,maximum=100000),limit=number(q.get('limit','100'),maximum=100))


@router.post('/{pipeline_id}/versions',status_code=201,openapi_extra=body_docs(RevisionInput))
async def save_version(pipeline_id:str,request:Request):
    body=await inputs(request,RevisionInput)
    return await execute(request,'save_version',identifier(pipeline_id),body.expected_revision,write=True)


@router.get('/{pipeline_id}/versions/{version}')
async def version(pipeline_id:str,version:str,request:Request):
    await inputs(request)
    return await execute(request,'version',identifier(pipeline_id),number(version))


@router.get('/{pipeline_id}/versions/{version}/plan')
async def plan(pipeline_id:str,version:str,request:Request):
    await inputs(request)
    return await execute(request,'plan',identifier(pipeline_id),number(version))


@router.get('/{pipeline_id}/versions/{version}/preview')
async def preview(pipeline_id:str,version:str,request:Request):
    await inputs(request)
    return await execute(request,'preview',identifier(pipeline_id),number(version))


@router.post('/{pipeline_id}/restore',openapi_extra=body_docs(RestoreInput))
async def restore(pipeline_id:str,request:Request):
    body=await inputs(request,RestoreInput)
    return await execute(request,'restore',identifier(pipeline_id),body.expected_revision,body.version,write=True)


@router.post('/{pipeline_id}/duplicate',status_code=201,openapi_extra=body_docs(DuplicateInput))
async def duplicate(pipeline_id:str,request:Request):
    body=await inputs(request,DuplicateInput)
    return await execute(request,'duplicate',identifier(pipeline_id),body.name,write=True)


@router.post('/{pipeline_id}/compare',openapi_extra=body_docs(CompareInput))
async def compare(pipeline_id:str,request:Request):
    body=await inputs(request,CompareInput)
    return await execute(request,'compare',identifier(pipeline_id),body.left,body.right)


@router.get('/{pipeline_id}/export')
async def export(pipeline_id:str,request:Request):
    await inputs(request,allow_query=('format','version'))
    q=request.query_params
    format=q.get('format','json')
    if format not in ('json','markdown','svg'):
        raise ApiProblem('validation_error',('request',))
    data,mime,extension=await execute(request,'export',identifier(pipeline_id),format,
                                    number(q['version']) if 'version' in q else None)
    return Response(data,media_type=mime,headers={'Content-Disposition':f'attachment; filename="pipeline.{extension}"',
                                                'X-Content-Type-Options':'nosniff'})
