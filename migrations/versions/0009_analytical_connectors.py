"""Allow four analytical adapters without rewriting historical rows or versions."""
from alembic import op
revision='0009_analytical_connectors'
down_revision='0008_relational_connectors'
branch_labels=None
depends_on=None

def upgrade():
    op.drop_constraint('ck_data_sources_connector','data_sources',type_='check')
    op.create_check_constraint('ck_data_sources_connector','data_sources',
        "connector_id IN ('postgresql','clickhouse','s3','oracle','mssql','mysql','mariadb','greenplum','teradata','vertica','starrocks')")

def downgrade():
    raise RuntimeError('Forward-only migration; preserve registered analytical sources')
