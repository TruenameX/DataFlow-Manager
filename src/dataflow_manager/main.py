from contextlib import asynccontextmanager
import asyncio
import logging
import os

from fastapi import FastAPI, Request
from fastapi.exceptions import ResponseValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.concurrency import run_in_threadpool

from dataflow_manager.db.config import ConfigError, load_database_config
from dataflow_manager.db.session import ClientUnsupportedError, EngineInitError, _create_intermediate_resources
from dataflow_manager.security import owned_workspace
from dataflow_manager.security.crypto import CryptoError, CryptoService, load_fernet_key
from dataflow_manager.api.routes import ApiProblem, problem_response, router
from dataflow_manager.api.access_log import acquire_access_filter, release_access_filter
from dataflow_manager.security.ready_supervisor import ReadyCheckSupervisor
from dataflow_manager.security.network_policy import load_network_policy, PolicyConfigurationError
from dataflow_manager.metadata.service import CollectionJobs
from dataflow_manager.metadata.api import router as metadata_router
from dataflow_manager.pipelines.api import router as pipelines_router
from dataflow_manager.execution.api import router as execution_router


def _diagnose(code: str) -> None:
    try:
        logging.getLogger("dataflow_manager.lifecycle").error(code)
    except Exception:
        pass


def _initialize_database():
    try:
        config = load_database_config(os.environ)
        return _create_intermediate_resources(config)
    except ConfigError as error:
        # Only the closed configuration catalogue reaches ordinary logging.
        _diagnose(error.code.value)
    except ClientUnsupportedError:
        _diagnose("DB_CLIENT_UNSUPPORTED")
    except EngineInitError:
        _diagnose("DB_ENGINE_INIT_FAILED")
    except Exception:
        _diagnose("DB_ENGINE_INIT_FAILED")
    return None


def _initialize_check_policy(path):
    if not isinstance(path, str) or not os.path.isabs(path):
        return None
    try:
        return load_network_policy(path)
    except PolicyConfigurationError:
        return None


async def _recover_metadata(application):
    try:
        return await run_in_threadpool(owned_workspace.recover)
    except Exception:
        from dataflow_manager.connectors.api import ConnectorRunner
        runner = application.state._dfm_connector_runner or ConnectorRunner()
        runner.closing = True
        application.state._dfm_connector_runner = runner
        _diagnose('METADATA_CLEANUP_FAILED')
        return False


async def _retry_metadata_recovery(application):
    # A worker may have survived its parent. Do not steal its inherited lease.
    while True:
        await asyncio.sleep(1)
        if not await _recover_metadata(application):
            return


@asynccontextmanager
async def lifespan(application: FastAPI):
    # None means unavailable, not a database readiness assertion.
    acquire_access_filter()
    application.state._dfm_db_resources = None
    application.state._dfm_crypto = None
    application.state._dfm_check_key = None
    application.state._dfm_check_policy = None
    application.state._dfm_check_ca = None
    application.state._dfm_check_supervisor = None
    application.state._dfm_metadata_jobs = CollectionJobs()
    application.state._dfm_connector_runner = None
    application.state._dfm_execution = None
    resources = None
    supervisor = recovery = None
    try:
        if await _recover_metadata(application):
            recovery = asyncio.create_task(_retry_metadata_recovery(application))
        crypto_environment = dict(os.environ)
        try:
            key = load_fernet_key(crypto_environment)
            application.state._dfm_crypto = CryptoService.from_environment({"DATAFLOW_FERNET_KEY": key})
            application.state._dfm_check_key = key
        except CryptoError:
            pass
        finally:
            crypto_environment.clear()
            del crypto_environment
        resources = await run_in_threadpool(_initialize_database)
        application.state._dfm_db_resources = resources
        policy_path = os.environ.get("DATAFLOW_NETWORK_POLICY")
        ca_file = os.environ.get("DATAFLOW_SOURCE_CA")
        application.state._dfm_check_policy = await run_in_threadpool(_initialize_check_policy, policy_path)
        if isinstance(ca_file, str) and os.path.isabs(ca_file):
            application.state._dfm_check_ca = ca_file
        if (application.state._dfm_check_key is not None
                and application.state._dfm_check_policy is not None
                and application.state._dfm_check_ca is not None):
            supervisor = ReadyCheckSupervisor()
            try:
                await supervisor.start()
            except Exception:
                _diagnose("CHECK_STARTUP_FAILED")
            else:
                application.state._dfm_check_supervisor = supervisor
        # Execution is opt-in. Existing local v01-v04 deployments retain their
        # behavior and never acquire execution ownership implicitly.
        if (os.environ.get('DATAFLOW_EXECUTION_ENABLED')=='true' and resources is not None
                and application.state._dfm_check_key is not None
                and application.state._dfm_check_policy is not None
                and application.state._dfm_check_ca is not None):
            try:
                from dataflow_manager.execution.controller import ExecutionController
                config=load_database_config(os.environ)
                policy=application.state._dfm_check_policy
                execution=ExecutionController(resources[0],resources[1],root=os.environ.get('DATAFLOW_EXECUTION_ROOT','.execution'),
                    key=application.state._dfm_check_key,ca_file=application.state._dfm_check_ca,
                    policy=[{'host':p.host,'ports':sorted(p.ports),'cidrs':[str(n) for n in p.cidrs]} for p in policy.entries],
                    service_guard={'host':config.host,'port':config.port,'database':config.name})
                await execution.start()
                application.state._dfm_execution=execution
            except Exception:_diagnose('EXECUTION_STARTUP_FAILED')
        yield
    finally:
        if recovery is not None:
            recovery.cancel()
            await asyncio.gather(recovery, return_exceptions=True)
        try:
            if application.state._dfm_execution is not None:await application.state._dfm_execution.shutdown()
        except Exception:_diagnose('EXECUTION_SHUTDOWN_FAILED')
        application.state._dfm_execution=None
        if application.state._dfm_connector_runner is not None:
            await application.state._dfm_connector_runner.shutdown()
        try:
            await application.state._dfm_metadata_jobs.shutdown()
        except Exception:
            _diagnose('METADATA_SHUTDOWN_FAILED')
        try:
            if supervisor is not None:
                await supervisor.shutdown()
        except Exception:
            _diagnose("CHECK_SHUTDOWN_FAILED")
        application.state._dfm_check_supervisor = None
        application.state._dfm_check_policy = None
        application.state._dfm_check_ca = None
        application.state._dfm_db_resources = None
        application.state._dfm_crypto = None
        application.state._dfm_check_key = None
        try:
            if resources is not None:
                await run_in_threadpool(resources[0].dispose)
        except Exception:
            _diagnose("DB_DISPOSE_FAILED")
        finally:
            release_access_filter()


app = FastAPI(title="DataFlow Manager", version="0.5.7.dev0", lifespan=lifespan)
app.include_router(router)
app.include_router(metadata_router)
app.include_router(pipelines_router)
app.include_router(execution_router)
from dataflow_manager.connectors.api import router as connectors_router
app.include_router(connectors_router)

from dataflow_manager.api.browser_security import LocalBrowserSecurity
app.add_middleware(LocalBrowserSecurity)


@app.exception_handler(ApiProblem)
async def api_problem_handler(_request: Request, error: ApiProblem):
    return problem_response(error.code, error.fields)


@app.exception_handler(ResponseValidationError)
async def response_validation_handler(_request: Request, _error: ResponseValidationError):
    return problem_response("internal_error")


@app.exception_handler(StarletteHTTPException)
async def http_problem_handler(_request: Request, error: StarletteHTTPException):
    if error.status_code == 404:
        return problem_response("route_not_found")
    if error.status_code == 405:
        headers = {"Allow": error.headers["Allow"]} if error.headers and "Allow" in error.headers else None
        return problem_response("method_not_allowed", headers=headers)
    return problem_response("internal_error")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# Registered last: API, health and OpenAPI keep their own routing semantics.
from dataflow_manager.api.frontend import frontend
app.add_api_route("/{path:path}", frontend, methods=["GET"], include_in_schema=False)
