import asyncio
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock

import httpx
from fastapi import FastAPI,Request
from dataflow_manager.api.routes import ApiProblem,problem_response
from dataflow_manager.api.browser_security import LocalBrowserSecurity
from dataflow_manager.execution.api import router
from dataflow_manager.execution.domain import ExecutionError


def application():
    app=FastAPI();app.add_middleware(LocalBrowserSecurity);app.include_router(router)
    @app.exception_handler(ApiProblem)
    async def error(request:Request,error:ApiProblem):return problem_response(error.code,error.fields)
    controller=SimpleNamespace(prepare=AsyncMock(return_value={'id':str(uuid4()),'state':'PREPARING'}),blocked=False)
    app.state._dfm_execution=controller
    return app,controller


def test_cross_origin_and_non_json_cannot_prepare_or_write():
    async def scenario():
        app,controller=application()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as client:
            body={'pipeline_id':str(uuid4()),'version':1}
            response=await client.post('/api/v1/execution/preparations',json=body,headers={'Origin':'https://evil.example'})
            assert response.status_code==403
            response=await client.post('/api/v1/execution/preparations',data={'version':'1'})
            assert response.status_code==415
            response=await client.post('/api/v1/execution/preparations',json=body,headers={'Host':'evil.example'})
            assert response.status_code==403
        controller.prepare.assert_not_awaited()
    asyncio.run(scenario())


def test_untrusted_fields_duplicates_and_version_identity_are_rejected_without_echo():
    async def scenario():
        app,controller=application()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as client:
            for body in ({'pipeline_id':str(uuid4()),'version':True},{'pipeline_id':'not-a-uuid','version':1},
                {'pipeline_id':str(uuid4()),'version':1,'password':'sensitive-fixture'}):
                response=await client.post('/api/v1/execution/preparations',json=body)
                assert response.status_code==422 and 'sensitive-fixture' not in response.text
            response=await client.post('/api/v1/execution/preparations',content='{"version":1,"version":2}',headers={'Content-Type':'application/json'})
            assert response.status_code==400
        controller.prepare.assert_not_awaited()
    asyncio.run(scenario())


def test_preparation_does_not_invoke_launch_and_failure_has_closed_error_projection():
    async def scenario():
        app,controller=application()
        controller.launch=AsyncMock()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as client:
            response=await client.post('/api/v1/execution/preparations',json={'pipeline_id':str(uuid4()),'version':1})
            assert response.status_code==202 and response.json()['state']=='PREPARING'
            controller.prepare.side_effect=ExecutionError('target_forbidden')
            response=await client.post('/api/v1/execution/preparations',json={'pipeline_id':str(uuid4()),'version':1})
            assert response.status_code==422 and response.json()['error']['code']=='target_forbidden'
        controller.launch.assert_not_awaited()
    asyncio.run(scenario())
