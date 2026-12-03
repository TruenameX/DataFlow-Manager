"""Short service DB units of work around an independent external operation."""
import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from time import time
from uuid import uuid4

from starlette.concurrency import run_in_threadpool
from sqlalchemy import text

from dataflow_manager.metadata.repository import MetadataRepository
from dataflow_manager.metadata.runner import MetadataRunner, CollectionError, finish
from dataflow_manager.services.connection_check import _policy_snapshot, _validate_snapshot
from dataflow_manager.services.sources import SourceService, ServiceError


@dataclass(frozen=True, repr=False)
class Saved:
    host: str
    port: int
    database: str
    username: str
    token: str = field(repr=False)
    revision: datetime


def saved(repo, identifier):
    local_limits(repo)
    source = repo.get(identifier)
    if source is None:
        raise ServiceError('source_not_found')
    value = Saved(source.host,source.port,source.database_name,source.username,
                  source.password_encrypted,source.updated_at)
    _validate_snapshot(value)
    return value


def local_limits(repo):
    """Bound local metadata SQL too, including a publication row-lock wait."""
    def configure(session):
        session.execute(text("SET LOCAL statement_timeout = '5s'"))
        session.execute(text("SET LOCAL lock_timeout = '2s'"))
    repo._run(configure)


class MetadataService:
    def __init__(self, factory):
        self.source = SourceService(factory,None)

    def run(self, method, *args, write=False, **kwargs):
        def operation(repo):
            local_limits(repo)
            return getattr(MetadataRepository(repo),method)(*args,**kwargs)
        return self.source._run(operation,write=write)


class CollectionJobs:
    """At most 32 safe job summaries, two active jobs, no payload retention.

    Jobs are session-local and disappear on restart. Once atomic publication
    starts, cancellation may be too late; its final outcome remains observable.
    """
    def __init__(self, runner=None):
        self.runner = runner or MetadataRunner()
        self.jobs = {}
        self.tasks = {}
        self.closing = False

    def start(self, state, source_id, schemas, discover=False):
        if self.closing or len(self.tasks)>=2 or any(j['source_id']==str(source_id) and j['status']=='running' for j in self.jobs.values()):
            raise CollectionError('collection_busy')
        if (state._dfm_db_resources is None or state._dfm_check_key is None
                or state._dfm_check_policy is None or state._dfm_check_ca is None):
            raise ServiceError('operation_unavailable')
        while len(self.jobs)>=32:
            oldest = next((k for k in self.jobs if k not in self.tasks),None)
            if oldest is None:
                raise CollectionError('collection_busy')
            del self.jobs[oldest]
        identifier = str(uuid4())
        job = {'id':identifier,'source_id':str(source_id),'status':'running',
               'operation':'schemas' if discover else 'collect','started_at':time()}
        self.jobs[identifier] = job
        self.tasks[identifier] = asyncio.create_task(self._run(job,state,source_id,schemas,discover))
        return dict(job)

    async def _run(self, job, state, source_id, schemas, discover):
        try:
            factory = state._dfm_db_resources[1]
            service = MetadataService(factory)
            config = await run_in_threadpool(service.source._run,lambda repo: saved(repo,source_id))
            payload = {'host':config.host,'port':config.port,'database':config.database,
                       'username':config.username,'token':config.token,
                       'fernet_key':state._dfm_check_key,'ca_file':state._dfm_check_ca,
                       'policy':_policy_snapshot(state._dfm_check_policy,config.host),
                       'schemas':schemas,'discover':discover}
            result = await self.runner.run(source_id,payload)
            del payload
            if discover:
                # Schema discovery also must belong to the unchanged source.
                current = await run_in_threadpool(service.source._run,lambda repo: saved(repo,source_id))
                if current.revision != config.revision:
                    raise ServiceError('metadata_conflict')
                job['result'] = result
            else:
                await asyncio.sleep(0)  # cancellation checkpoint before publication
                publish = asyncio.create_task(run_in_threadpool(service.run,'publish',source_id,config.revision,result,write=True))
                # A DB commit cannot be undone by cancelling its awaiter. Even
                # repeated DELETE/shutdown cancellation must observe its outcome.
                job['result'], _ = await finish(publish)
            job['status'] = 'succeeded'
        except asyncio.CancelledError:
            job['status'] = 'cancelled'
        except (ServiceError,CollectionError) as error:
            job.update(status='failed',error=error.code)
        except Exception:
            job.update(status='failed',error='internal_error')
        finally:
            job['finished_at'] = time()
            self.tasks.pop(job['id'],None)

    def get(self, identifier):
        return self.jobs.get(str(identifier))

    async def cancel(self, identifier):
        task = self.tasks.get(str(identifier))
        if task is not None:
            task.cancel()
            await task
        return self.get(identifier)

    async def shutdown(self):
        self.closing = True
        tasks = tuple(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        await self.runner.shutdown()
