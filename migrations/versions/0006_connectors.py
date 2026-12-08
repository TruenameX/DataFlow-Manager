"""Universal connection configuration; preserve all legacy UUIDs and ciphertext."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision='0006_connectors'
down_revision='0005_execution'
branch_labels=None
depends_on=None


def upgrade():
    op.add_column('execution_target_outcomes',sa.Column('effects',JSONB(),nullable=False,server_default=sa.text("'{}'::jsonb")),schema='public')
    for column in (
        sa.Column('connector_id',sa.Text(),nullable=False,server_default='postgresql'),
        sa.Column('connector_config_version',sa.Integer(),nullable=False,server_default='1'),
        sa.Column('description',sa.Text(),nullable=False,server_default=''),
        sa.Column('public_config',JSONB(),nullable=False,server_default=sa.text("'{}'::jsonb")),
        sa.Column('authentication_method',sa.Text(),nullable=False,server_default='password'),
        sa.Column('read_enabled',sa.Boolean(),nullable=False,server_default=sa.text('true')),
    ):op.add_column('data_sources',column,schema='public')
    for name in ('host','port','database_name','username'):
        op.alter_column('data_sources',name,nullable=True,schema='public')
    for name,check in (
        ('connector',"connector_id IN ('postgresql','clickhouse','s3')"),
        ('connector_version','connector_config_version = 1'),
        ('public_config',"jsonb_typeof(public_config) = 'object'"),
        ('pg_required',"connector_id <> 'postgresql' OR (host IS NOT NULL AND port IS NOT NULL AND database_name IS NOT NULL AND username IS NOT NULL)"),
    ):op.create_check_constraint('ck_data_sources_'+name,'data_sources',check,schema='public')
    # No UPDATE: legacy revisions, Fernet tokens, snapshots and immutable plans
    # retain exactly their original bytes. PG public config is projected from
    # existing columns, so legacy PATCH remains the single source of truth.


def downgrade():
    raise NotImplementedError('Connector configuration retention requires explicit review')
