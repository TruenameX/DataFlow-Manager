"""Allow the four relational adapters without rewriting stored configurations."""
from alembic import op

revision='0008_relational_connectors'
down_revision='0007_dataset_metadata'
branch_labels=None
depends_on=None

def upgrade():
    op.drop_constraint('ck_data_sources_connector','data_sources',type_='check')
    op.create_check_constraint('ck_data_sources_connector','data_sources',
        "connector_id IN ('postgresql','clickhouse','s3','oracle','mssql','mysql','mariadb')")

def downgrade():
    raise RuntimeError('Forward-only migration; preserve registered relational sources')
