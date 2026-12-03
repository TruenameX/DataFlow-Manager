"""Immutable metadata snapshots; isolated migrations only until deployment approval."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = '0003_metadata_snapshots'
down_revision = '0002_host_policy'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('metadata_snapshots',
        sa.Column('id',pg.UUID(as_uuid=True),primary_key=True),
        sa.Column('source_id',pg.UUID(as_uuid=True),sa.ForeignKey('public.data_sources.id',ondelete='CASCADE'),nullable=False),
        sa.Column('source_revision',pg.TIMESTAMP(timezone=True,precision=6),nullable=False),
        sa.Column('collected_at',pg.TIMESTAMP(timezone=True,precision=6),server_default=sa.text('clock_timestamp()'),nullable=False),
        sa.Column('format_version',sa.Integer(),nullable=False),
        sa.Column('server_version',sa.Integer(),nullable=False),
        sa.Column('scope',pg.JSONB(),nullable=False),
        sa.Column('completeness',sa.Text(),nullable=False),
        sa.Column('payload',pg.JSONB(),nullable=False),
        sa.CheckConstraint('format_version = 1',name='ck_metadata_format'),schema='public')
    op.create_index('ix_metadata_snapshots_source_time','metadata_snapshots',['source_id','collected_at'],schema='public')
    op.execute("""CREATE FUNCTION public.dfm_metadata_immutable() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog AS $$ BEGIN
    RAISE EXCEPTION 'metadata_snapshot_immutable' USING ERRCODE='55000'; END $$""")
    op.execute('CREATE TRIGGER metadata_snapshot_immutable BEFORE UPDATE ON public.metadata_snapshots FOR EACH ROW EXECUTE FUNCTION public.dfm_metadata_immutable()')


def downgrade():
    raise NotImplementedError('Snapshot deletion requires explicit retention policy approval')
