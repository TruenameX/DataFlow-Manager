"""Pipeline drafts and immutable validated versions; no external source access."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = '0004_pipelines'
down_revision = '0003_metadata_snapshots'
branch_labels = None
depends_on = None


def upgrade():
    timestamp = pg.TIMESTAMP(timezone=True, precision=6)
    op.create_table('pipelines',
        sa.Column('id', pg.UUID(as_uuid=True), primary_key=True),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('latest_version', sa.Integer(), nullable=False),
        sa.Column('definition', pg.JSONB(), nullable=False),
        sa.Column('layout', pg.JSONB(), nullable=False),
        sa.Column('validation', pg.JSONB(), nullable=False),
        sa.Column('created_at', timestamp, server_default=sa.text('clock_timestamp()'), nullable=False),
        sa.Column('updated_at', timestamp, server_default=sa.text('clock_timestamp()'), nullable=False),
        sa.CheckConstraint('revision > 0 AND latest_version >= 0', name='ck_pipeline_revision'),
        sa.CheckConstraint('char_length(name) BETWEEN 1 AND 255', name='ck_pipeline_name'),
        sa.CheckConstraint('char_length(description) <= 4096', name='ck_pipeline_description'), schema='public')
    op.create_table('pipeline_versions',
        sa.Column('id', pg.UUID(as_uuid=True), primary_key=True),
        sa.Column('pipeline_id', pg.UUID(as_uuid=True), sa.ForeignKey('public.pipelines.id', ondelete='CASCADE'), nullable=False),
        sa.Column('number', sa.Integer(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        *(sa.Column(name, pg.JSONB(), nullable=False) for name in ('definition','layout','validation','logical_plan','sql_preview')),
        sa.Column('created_at', timestamp, server_default=sa.text('clock_timestamp()'), nullable=False),
        sa.UniqueConstraint('pipeline_id','number', name='uq_pipeline_version'),
        sa.CheckConstraint('number > 0', name='ck_pipeline_version_number'), schema='public')
    op.execute("""CREATE FUNCTION public.dfm_pipeline_version_immutable() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog AS $$ BEGIN
    RAISE EXCEPTION 'pipeline_version_immutable' USING ERRCODE='55000'; END $$""")
    op.execute('CREATE TRIGGER pipeline_version_immutable BEFORE UPDATE ON public.pipeline_versions FOR EACH ROW EXECUTE FUNCTION public.dfm_pipeline_version_immutable()')


def downgrade():
    raise NotImplementedError('Pipeline history requires explicit retention approval')
