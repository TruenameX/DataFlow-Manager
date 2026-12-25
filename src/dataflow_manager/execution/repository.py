"""Short local Service/UoW storage. No source connections or result records."""
from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import select, text, func, or_

from dataflow_manager.db.models import (DataSource,PipelineVersion,ExecutionRun,ExecutionNode,
    ExecutionTargetGrant,ExecutionTargetOutcome,ExecutionEvent)
from dataflow_manager.db.sources import SourceRepository
from dataflow_manager.db.uow import UnitOfWork,UowError,ErrorCode
from dataflow_manager.pipelines.bindings import BindingRepository,timestamp
from .domain import ExecutionError,State,TERMINAL,transition,digest,event_description


def now():return datetime.now(timezone.utc)
def stamp(value):return timestamp(value) if value is not None else None


def grant_identity(binding):
    # Empty internal namespace is not a fabricated SQL schema in a Dataset.
    if binding.get('format_version')==2:return '',binding['dataset_id']
    return binding['schema'],binding['name']


def run_read(row):
    value={k:getattr(row,k) for k in ('pipeline_name','version_number','state','error_code','cleanup_confirmed')}
    value.update(id=str(row.id),pipeline_id=str(row.pipeline_id),pipeline_version_id=str(row.pipeline_version_id),
        specification_digest=row.specification_digest,metrics=deepcopy(row.metrics),readiness=deepcopy(row.readiness),
        created_at=stamp(row.created_at),started_at=stamp(row.started_at),finished_at=stamp(row.finished_at),updated_at=stamp(row.updated_at))
    remote=value['readiness'].get('distributed')
    if remote and remote.get('updated') is not None:
        remote['freshness']='current' if 0<=now().timestamp()-remote['updated']<=15 else 'stale'
    return value


class ExecutionRepository:
    def __init__(self, source):
        self.source=source
        self.db(lambda s:s.execute(text("SET LOCAL statement_timeout='5s'")))
        self.db(lambda s:s.execute(text("SET LOCAL lock_timeout='2s'")))

    def db(self, operation):return self.source._run(operation)

    def get(self, identifier, *, lock=False):
        q=select(ExecutionRun).where(ExecutionRun.id==identifier)
        if lock:q=q.with_for_update().execution_options(populate_existing=True)
        row=self.db(lambda s:s.scalar(q))
        if row is None:raise ExecutionError('execution_not_found')
        return row

    def read(self,identifier):return run_read(self.get(identifier))

    def by_key(self,key):
        row=self.db(lambda s:s.scalar(select(ExecutionRun).where(ExecutionRun.idempotency_key==key)))
        return run_read(row) if row is not None else None

    def version(self,pipeline_id,number):
        row=self.db(lambda s:s.scalar(select(PipelineVersion).where(PipelineVersion.pipeline_id==pipeline_id,PipelineVersion.number==number)))
        if row is None:raise ExecutionError('invalid_version')
        return {'id':str(row.id),'pipeline_id':str(row.pipeline_id),'number':row.number,'name':row.name,
            'definition':deepcopy(row.definition),'logical_plan':deepcopy(row.logical_plan)}

    def sources(self,definition,*,secret=False,lock=False):
        from dataflow_manager.connectors.registry import registry
        bindings=[n['config']['binding'] for n in definition['nodes'] if n['config'].get('binding')]
        ids=sorted({UUID(b['source_id']) for b in bindings},key=str)
        q=select(DataSource).where(DataSource.id.in_(ids)).order_by(DataSource.id)
        if lock:q=q.with_for_update(read=True).execution_options(populate_existing=True)
        rows=self.db(lambda s:list(s.scalars(q)))
        by_id={str(row.id):row for row in rows}
        for binding in bindings:
            row=by_id.get(binding['source_id'])
            if row is None:raise ExecutionError('source_missing')
            if row.connector_id != binding.get('connector_id', 'postgresql'):
                raise ExecutionError('source_changed')
            if registry.get(row.connector_id).status != 'available':
                raise ExecutionError('unsupported_profile')
            if timestamp(row.updated_at)!=binding['source_revision']:raise ExecutionError('source_changed')
        results={}
        read_ids={n['config']['binding']['source_id'] for n in definition['nodes'] if n.get('type')=='Source'}
        for sid,row in by_id.items():
            if sid in read_ids and not row.read_enabled:raise ExecutionError('source_unavailable')
            results[sid]={'id':sid,'name':row.name,'revision':timestamp(row.updated_at),'host':row.host,
                'port':row.port,'database':row.database_name,'username':row.username,'read_enabled':row.read_enabled}
            if secret:results[sid]['token']=row.password_encrypted
            if row.connector_id!='postgresql':
                results[sid]={'id':sid,'name':row.name,'revision':timestamp(row.updated_at),'connector_id':row.connector_id,
                    'connector_config_version':row.connector_config_version,'configuration':deepcopy(row.public_config),'read_enabled':row.read_enabled,
                    **({'token':row.password_encrypted} if secret else {})}
        return results

    def check_grants(self,definition,*,lock=False):
        for node in definition['nodes']:
            if node['type']!='Target':continue
            b=node['config']['binding']
            namespace,name=grant_identity(b)
            q=select(ExecutionTargetGrant).where(ExecutionTargetGrant.source_id==UUID(b['source_id']),
                ExecutionTargetGrant.schema_name==namespace,ExecutionTargetGrant.object_name==name)
            if lock:q=q.with_for_update(read=True)
            row=self.db(lambda s:s.scalar(q))
            if row is None or timestamp(row.source_revision)!=b['source_revision'] or node['config']['mode'] not in row.modes:
                raise ExecutionError('target_forbidden')

    def grant(self,reference,modes):
        if type(modes) is not list or not modes or set(modes)-{'append','upsert','create'}:raise ExecutionError('invalid_request')
        b=BindingRepository(self.source).resolve(UUID(reference['source_id']),UUID(reference['snapshot_id']),reference['object_index'])
        if 'file_spec' in b and b['kind']!='files':raise ExecutionError('target_forbidden')
        allowed={'create'} if b.get('connector_id') in ('s3','local_fs','sftp','hdfs') else {'append'} if b.get('connector_id')=='clickhouse' else {'append','upsert'}
        if set(modes)-allowed or b['kind'] not in ('table','partitioned_table','files','partitioned_dataset'):raise ExecutionError('target_forbidden')
        rows=self.sources({'nodes':[{'config':{'binding':b}}]},lock=True)
        namespace,name=grant_identity(b)
        q=select(ExecutionTargetGrant).where(ExecutionTargetGrant.source_id==UUID(b['source_id']),
            ExecutionTargetGrant.schema_name==namespace,ExecutionTargetGrant.object_name==name).with_for_update()
        row=self.db(lambda s:s.scalar(q))
        if row is None:
            row=ExecutionTargetGrant(id=uuid4(),source_id=UUID(b['source_id']),schema_name=namespace,object_name=name)
            self.db(lambda s:s.add(row))
        row.source_revision=datetime.fromisoformat(b['source_revision'].replace('Z','+00:00'))
        row.modes=sorted(set(modes));self.db(lambda s:s.flush())
        return self.grant_read(row)

    @staticmethod
    def grant_read(row):
        return {'id':str(row.id),'source_id':str(row.source_id),'source_revision':timestamp(row.source_revision),
            'schema':row.schema_name,'name':row.object_name,'modes':deepcopy(row.modes),'created_at':stamp(row.created_at)}

    def grants(self):return self.db(lambda s:[self.grant_read(r) for r in s.scalars(select(ExecutionTargetGrant).order_by(ExecutionTargetGrant.created_at))])

    def revoke(self,identifier):
        row=self.db(lambda s:s.scalar(select(ExecutionTargetGrant).where(ExecutionTargetGrant.id==identifier).with_for_update()))
        if row is not None:self.db(lambda s:s.delete(row))
        return True

    def create(self,version,specification,*,reserved_id=None):
        row=ExecutionRun(id=reserved_id or uuid4(),pipeline_id=UUID(version['pipeline_id']),pipeline_version_id=UUID(version['id']),
            pipeline_name=version['name'],version_number=version['number'],specification=deepcopy(specification),
            specification_digest=digest(specification),state=State.PREPARING.value,readiness={},metrics={},cleanup_confirmed=False)
        self.db(lambda s:s.add(row));self.db(lambda s:s.flush());self.db(lambda s:s.refresh(row))
        for stage in specification['physical_plan']['stages']:
            for node_id in stage['nodes']:
                self.db(lambda s:s.add(ExecutionNode(run_id=row.id,node_id=node_id,stage_id=stage['id'],state='PENDING',metrics={})))
        for target in specification['physical_plan']['targets']:
            self.db(lambda s:s.add(ExecutionTargetOutcome(run_id=row.id,node_id=target['node_id'],state='NOT_STARTED',rows_transferred=0,verification='engine')))
        self.event(row.id,'PREPARE_REQUESTED');self.db(lambda s:s.flush())
        return run_read(row)

    def event(self,identifier,code,stage_id=None,level='INFO'):
        # The run row lock serializes bounded sequence assignment across requests.
        self.get(identifier,lock=True)
        number=self.db(lambda s:s.scalar(select(func.max(ExecutionEvent.sequence)).where(ExecutionEvent.run_id==identifier))) or 0
        if number>=2000:return
        self.db(lambda s:s.add(ExecutionEvent(run_id=identifier,sequence=number+1,code=code,stage_id=stage_id,level=level)))
        self.db(lambda s:s.flush())

    def update(self,identifier,*,state=None,**values):
        row=self.get(identifier,lock=True)
        if state is not None:row.state=transition(row.state,state)
        if set(values)-{'idempotency_key','owner_id','worker_pid','worker_nonce','error_code','readiness','metrics','cleanup_confirmed','started_at','finished_at'}:
            raise ExecutionError('invalid_request')
        for key,value in values.items():setattr(row,key,deepcopy(value))
        row.updated_at=now();self.db(lambda s:s.flush())
        return run_read(row)

    def list(self,*,offset=0,limit=50,state=None,search='',sort='created_at'):
        q=select(ExecutionRun)
        if state:q=q.where(ExecutionRun.state==state)
        if search:q=q.where(ExecutionRun.pipeline_name.contains(search,autoescape=True))
        order={'created_at':ExecutionRun.created_at.desc(),'pipeline':ExecutionRun.pipeline_name,'state':ExecutionRun.state}[sort]
        q=q.order_by(order,ExecutionRun.id).offset(offset).limit(limit)
        rows=self.db(lambda s:list(s.scalars(q)))
        ids=[r.id for r in rows]
        targets=self.db(lambda s:list(s.scalars(select(ExecutionTargetOutcome).where(ExecutionTargetOutcome.run_id.in_(ids))))) if ids else []
        return [run_read(r)|{'target_outcomes':[{'node_id':t.node_id,'state':t.state,'rows_committed':t.rows_committed} for t in targets if t.run_id==r.id]} for r in rows]

    def active(self):
        remote_pending=select(ExecutionTargetOutcome.run_id).where(ExecutionTargetOutcome.effects['pending_uploads'].astext!='[]')
        return self.db(lambda s:[run_read(r)|{'worker_pid':r.worker_pid,'worker_nonce':str(r.worker_nonce) if r.worker_nonce else None,
            'owner_id':str(r.owner_id) if r.owner_id else None} for r in s.scalars(select(ExecutionRun).where(
                or_(ExecutionRun.id.in_(remote_pending),ExecutionRun.cleanup_confirmed.is_(False),ExecutionRun.state.in_(['PREPARING','QUEUED','VALIDATING','RUNNING','CANCEL_REQUESTED','COMMITTING','RECOVERY_REQUIRED','IN_DOUBT']))).order_by(ExecutionRun.created_at))])

    def specification(self,identifier):
        row=self.get(identifier)
        if digest(row.specification)!=row.specification_digest:raise ExecutionError('invalid_version')
        return deepcopy(row.specification)

    def nodes(self,identifier):
        self.get(identifier)
        return self.db(lambda s:[{'node_id':r.node_id,'stage_id':r.stage_id,'state':r.state,'metrics':deepcopy(r.metrics)} for r in s.scalars(select(ExecutionNode).where(ExecutionNode.run_id==identifier).order_by(ExecutionNode.node_id))])

    def targets(self,identifier):
        self.get(identifier)
        return self.db(lambda s:[{'node_id':r.node_id,'state':r.state,'rows_transferred':r.rows_transferred,'rows_committed':r.rows_committed,
            'effects':deepcopy(r.effects),'backend_pid':r.backend_pid,'verification':r.verification,'error_code':r.error_code,'updated_at':stamp(r.updated_at)} for r in s.scalars(select(ExecutionTargetOutcome).where(ExecutionTargetOutcome.run_id==identifier).order_by(ExecutionTargetOutcome.node_id))])

    def events(self,identifier,*,after=0,limit=100):
        self.get(identifier)
        return self.db(lambda s:[{'run_id':str(identifier),'sequence':r.sequence,'code':r.code,'description':event_description(r.code),'stage_id':r.stage_id,'level':r.level,'created_at':stamp(r.created_at)} for r in s.scalars(select(ExecutionEvent).where(ExecutionEvent.run_id==identifier,ExecutionEvent.sequence>after).order_by(ExecutionEvent.sequence).limit(limit))])

    def node_update(self,identifier,stage_id,state,metrics):
        rows=self.db(lambda s:list(s.scalars(select(ExecutionNode).where(ExecutionNode.run_id==identifier,ExecutionNode.stage_id==stage_id))))
        for row in rows:row.state=state;row.metrics=deepcopy(metrics)
        self.db(lambda s:s.flush());return True

    def target_update(self,identifier,node_id,values):
        row=self.db(lambda s:s.scalar(select(ExecutionTargetOutcome).where(ExecutionTargetOutcome.run_id==identifier,ExecutionTargetOutcome.node_id==node_id).with_for_update()))
        if row is None:raise ExecutionError('invalid_request')
        if set(values)-{'state','rows_transferred','rows_committed','backend_pid','verification','error_code','effects'}:raise ExecutionError('invalid_request')
        for key,value in values.items():setattr(row,key,value)
        row.updated_at=now();self.db(lambda s:s.flush());return True

    def finish_nodes(self,identifier,*,cancelled=False):
        rows=self.db(lambda s:list(s.scalars(select(ExecutionNode).where(ExecutionNode.run_id==identifier))))
        for row in rows:
            if row.state=='RUNNING':row.state='CANCELLED' if cancelled else 'INTERRUPTED'
            elif row.state=='PENDING':row.state='SKIPPED'
        self.db(lambda s:s.flush())


class ExecutionStore:
    def __init__(self,factory):self.factory=factory

    def run(self,method,*args,write=False,**kwargs):
        business=None;result=None
        try:
            with UnitOfWork(self.factory) as work:
                repo=ExecutionRepository(SourceRepository(work))
                try:result=getattr(repo,method)(*args,**kwargs) if isinstance(method,str) else method(repo)
                except ExecutionError as error:
                    business=error.code;work.mark_failed(ErrorCode.UOW_BUSINESS_ERROR)
                else:
                    if write:work.commit()
        except UowError:
            raise ExecutionError(business or 'execution_unavailable') from None
        if business:raise ExecutionError(business)
        return result
