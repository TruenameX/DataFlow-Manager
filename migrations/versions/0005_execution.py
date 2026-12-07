"""Durable bounded execution history and explicit default-deny Target grants."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision='0005_execution'
down_revision='0004_pipelines'
branch_labels=None
depends_on=None


def upgrade():
    uid=pg.UUID(as_uuid=True);ts=pg.TIMESTAMP(timezone=True,precision=6)
    def time(name,nullable=False):return sa.Column(name,ts,nullable=nullable,**({} if nullable else {'server_default':sa.text('clock_timestamp()')}))
    def obj(name):return sa.Column(name,pg.JSONB(),nullable=False)
    op.create_table('execution_target_grants',sa.Column('id',uid,primary_key=True),
        sa.Column('source_id',uid,sa.ForeignKey('public.data_sources.id',ondelete='CASCADE'),nullable=False),
        sa.Column('source_revision',ts,nullable=False),sa.Column('schema_name',sa.Text(),nullable=False),
        sa.Column('object_name',sa.Text(),nullable=False),obj('modes'),time('created_at'),
        sa.UniqueConstraint('source_id','schema_name','object_name',name='uq_execution_target_grant'),schema='public')
    op.create_table('execution_runs',sa.Column('id',uid,primary_key=True),
        sa.Column('pipeline_id',uid,nullable=False),sa.Column('pipeline_version_id',uid,nullable=False),
        sa.Column('pipeline_name',sa.Text(),nullable=False),sa.Column('version_number',sa.Integer(),nullable=False),
        obj('specification'),sa.Column('specification_digest',sa.Text(),nullable=False),sa.Column('state',sa.Text(),nullable=False),
        sa.Column('idempotency_key',uid),sa.Column('owner_id',uid),sa.Column('worker_pid',sa.Integer()),sa.Column('worker_nonce',uid),
        sa.Column('error_code',sa.Text()),obj('readiness'),obj('metrics'),sa.Column('cleanup_confirmed',sa.Boolean(),nullable=False),
        time('created_at'),time('started_at',True),time('finished_at',True),time('updated_at'),
        sa.UniqueConstraint('idempotency_key',name='uq_execution_idempotency'),
        sa.CheckConstraint("state IN ('PREPARING','READY','QUEUED','VALIDATING','RUNNING','CANCEL_REQUESTED','COMMITTING','SUCCEEDED','FAILED','CANCELLED','PARTIAL','IN_DOUBT','RECOVERY_REQUIRED')",name='ck_execution_state'),schema='public')
    op.create_index('ix_execution_run_time','execution_runs',['created_at','id'],schema='public')
    op.create_index('ix_execution_run_state','execution_runs',['state'],schema='public')
    def run():return sa.Column('run_id',uid,sa.ForeignKey('public.execution_runs.id',ondelete='CASCADE'),primary_key=True)
    op.create_table('execution_nodes',run(),sa.Column('node_id',sa.Text(),primary_key=True),
        sa.Column('stage_id',sa.Text(),nullable=False),sa.Column('state',sa.Text(),nullable=False),obj('metrics'),schema='public')
    op.create_table('execution_target_outcomes',run(),sa.Column('node_id',sa.Text(),primary_key=True),
        sa.Column('state',sa.Text(),nullable=False),sa.Column('rows_transferred',sa.BigInteger(),nullable=False),
        sa.Column('rows_committed',sa.BigInteger()),sa.Column('backend_pid',sa.Integer()),sa.Column('verification',sa.Text(),nullable=False),
        sa.Column('error_code',sa.Text()),time('updated_at'),schema='public')
    op.create_table('execution_events',run(),sa.Column('sequence',sa.Integer(),primary_key=True),
        sa.Column('code',sa.Text(),nullable=False),sa.Column('stage_id',sa.Text()),sa.Column('level',sa.Text(),nullable=False),time('created_at'),schema='public')
    op.execute("""CREATE FUNCTION public.dfm_execution_spec_immutable() RETURNS trigger
    LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN
    IF NEW.specification IS DISTINCT FROM OLD.specification OR NEW.specification_digest IS DISTINCT FROM OLD.specification_digest
    OR NEW.pipeline_id IS DISTINCT FROM OLD.pipeline_id OR NEW.pipeline_version_id IS DISTINCT FROM OLD.pipeline_version_id
    OR NEW.version_number IS DISTINCT FROM OLD.version_number OR NEW.pipeline_name IS DISTINCT FROM OLD.pipeline_name THEN
    RAISE EXCEPTION 'execution_spec_immutable' USING ERRCODE='55000'; END IF; RETURN NEW; END $$""")
    op.execute('CREATE TRIGGER execution_spec_immutable BEFORE UPDATE ON public.execution_runs FOR EACH ROW EXECUTE FUNCTION public.dfm_execution_spec_immutable()')


def downgrade():
    raise NotImplementedError('Execution history and target outcomes require explicit retention/recovery approval')
