"""Caller-owned UoW storage, row locks and immutable specification versions."""
from copy import deepcopy
from uuid import uuid4

from sqlalchemy import select, text, func

from dataflow_manager.db.models import Pipeline, PipelineVersion
from dataflow_manager.services.sources import ServiceError
from .bindings import timestamp


def project(item, *, version=False):
    fields = ('name','description','definition','layout','validation')
    result = {k:deepcopy(getattr(item,k)) for k in fields}
    result.update(id=str(item.id),created_at=timestamp(item.created_at))
    if version:
        result.update(pipeline_id=str(item.pipeline_id),number=item.number,
                      logical_plan=deepcopy(item.logical_plan),sql_preview=deepcopy(item.sql_preview))
    else:
        result.update(revision=item.revision,latest_version=item.latest_version,updated_at=timestamp(item.updated_at))
    return result


class PipelineRepository:
    def __init__(self, repo):
        self.repo = repo
        self.repo._run(lambda s:s.execute(text("SET LOCAL statement_timeout = '5s'")))
        self.repo._run(lambda s:s.execute(text("SET LOCAL lock_timeout = '2s'")))

    def list(self, offset=0, limit=100):
        return self.repo._run(lambda s:[project(p) for p in s.scalars(select(Pipeline)
            .order_by(Pipeline.updated_at.desc(),Pipeline.id).offset(offset).limit(limit))])

    def get(self, identifier, *, lock=False):
        statement = select(Pipeline).where(Pipeline.id==identifier)
        if lock:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        item = self.repo._run(lambda s:s.scalar(statement))
        if item is None:
            raise ServiceError('pipeline_not_found')
        return item

    def checked(self, identifier, expected_revision):
        item = self.get(identifier,lock=True)
        if item.revision != expected_revision:
            raise ServiceError('pipeline_conflict')
        return item

    def create(self, name, description, definition, layout, validation):
        item = Pipeline(id=uuid4(),name=name,description=description,revision=1,latest_version=0,
                        definition=definition,layout=layout,validation=validation)
        def save(session):
            session.add(item)
            session.flush()
            session.refresh(item)
            return project(item)
        return self.repo._run(save)

    def update(self, item, values):
        def save(session):
            for k,v in values.items():
                setattr(item,k,deepcopy(v))
            item.revision += 1
            item.updated_at = func.clock_timestamp()
            session.flush()
            session.refresh(item)
            return project(item)
        return self.repo._run(save)

    def delete(self, item):
        def remove(session):
            session.delete(item)
            session.flush()
            return True
        return self.repo._run(remove)

    def versions(self, identifier, offset=0, limit=100):
        self.get(identifier)
        return self.repo._run(lambda s:[{'number':v.number,'name':v.name,'created_at':timestamp(v.created_at),
            'state':v.validation['state']} for v in s.scalars(select(PipelineVersion)
            .where(PipelineVersion.pipeline_id==identifier).order_by(PipelineVersion.number.desc()).offset(offset).limit(limit))])

    def version(self, identifier, number):
        self.get(identifier)
        item = self.repo._run(lambda s:s.scalar(select(PipelineVersion).where(
            PipelineVersion.pipeline_id==identifier,PipelineVersion.number==number)))
        if item is None:
            raise ServiceError('pipeline_version_not_found')
        return project(item,version=True)

    def save_version(self, item, validation, plan, preview):
        version = PipelineVersion(id=uuid4(),pipeline_id=item.id,number=item.latest_version+1,
            name=item.name,description=item.description,definition=deepcopy(item.definition),layout=deepcopy(item.layout),
            validation=validation,logical_plan=plan,sql_preview=preview)
        def save(session):
            session.add(version)
            item.latest_version += 1
            item.revision += 1
            item.updated_at = func.clock_timestamp()
            session.flush()
            session.refresh(version)
            return project(version,version=True)
        return self.repo._run(save)
