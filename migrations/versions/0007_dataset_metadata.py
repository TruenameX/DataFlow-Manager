"""Versioned universal metadata alongside immutable PostgreSQL snapshots."""
from alembic import op
import sqlalchemy as sa
revision='0007_dataset_metadata'
down_revision='0006_connectors'
branch_labels=None
depends_on=None

def upgrade():
    op.add_column('metadata_snapshots',sa.Column('native_system_version',sa.Text(),nullable=True),schema='public')
    op.drop_constraint('ck_metadata_format','metadata_snapshots',schema='public',type_='check')
    op.create_check_constraint('ck_metadata_format','metadata_snapshots','format_version IN (1,2)',schema='public')

def downgrade():
    raise NotImplementedError('Universal metadata retention requires explicit review')
