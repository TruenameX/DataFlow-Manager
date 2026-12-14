"""Offline SQLAlchemy metadata for the agreed TASK-002 schema.

No engine, session, encryption, or API serialization belongs in this module.
CHECK execution and PostgreSQL profile compatibility remain TASK-004 gates (D01–D04).
"""

from datetime import datetime
import uuid

from sqlalchemy import (
    CheckConstraint,
    Computed,
    Integer,
    BigInteger,
    Boolean,
    ForeignKey,
    Index,
    PrimaryKeyConstraint,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative metadata without connection or session configuration."""


_NAME_KEY_EXPRESSION = """normalize(
    casefold(
        normalize(name, NFC)
        COLLATE pg_catalog.pg_unicode_fast
    ),
    NFC
)"""

# Enumerate exactly U+0001–U+001F/U+007F, independent of locale. PostgreSQL
# UTF8 text cannot contain U+0000. Compare byte lengths, not collated strings.
_CONTROL_CHARACTERS = "U&'" + "".join(
    f"\\{codepoint:04X}" for codepoint in (*range(1, 32), 127)
) + "'"


def _without_controls(column: str) -> str:
    """Build metadata from fixed column names, never from user input."""
    return (
        f"octet_length(translate({column}, {_CONTROL_CHARACTERS}, '')) "
        f"= octet_length({column})"
    )


# inet_in supports PostgreSQL soft input errors. CASE (rather than AND
# evaluation order) guards the only cast of the column. host(inet) supplies
# PostgreSQL's canonical IP spelling, including IPv4-mapped IPv6. Hostnames
# use explicit ASCII LDH under C; no DNS lookup is performed. Exact execution
# of this declaration, including numeric LDH names/IP edge cases, is D01.
_HOST_CHECK = r"""octet_length(host) BETWEEN 1 AND 253
AND CASE
    WHEN pg_catalog.pg_input_is_valid(host, 'pg_catalog.inet') THEN
        (host COLLATE "C") =
        (pg_catalog.host(CAST(host AS pg_catalog.inet)) COLLATE "C")
    ELSE
        (host COLLATE "C") !~ '^[0-9]+([.][0-9]+){3}$'
        AND (host COLLATE "C") ~
        '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$'
END"""


class DataSource(Base):
    """Stored configuration; use a separate allowlisted Read DTO.

    The ordinary object repr intentionally exposes no mapped values.
    Generated name_key is server-owned: writers omit it from INSERT/UPDATE;
    PostgreSQL GENERATED ALWAYS rejects explicit non-DEFAULT assignments.
    Repository code will implement locking, no-op detection and explicit
    clock_timestamp() updates; the model has no automatic onupdate hook.
    """

    __tablename__ = "data_sources"
    __table_args__ = (
        CheckConstraint("connector_id IN ('postgresql','clickhouse','s3','local_fs','sftp','hdfs','oracle','mssql','mysql','mariadb','greenplum','teradata','vertica','starrocks')", name="ck_data_sources_connector"),
        CheckConstraint("connector_config_version = 1", name="ck_data_sources_connector_version"),
        CheckConstraint("jsonb_typeof(public_config) = 'object'", name="ck_data_sources_public_config"),
        CheckConstraint("connector_id <> 'postgresql' OR (host IS NOT NULL AND port IS NOT NULL AND database_name IS NOT NULL AND username IS NOT NULL)", name="ck_data_sources_pg_required"),
        PrimaryKeyConstraint("id", name="pk_data_sources"),
        UniqueConstraint(
            "name_key", name="uq_data_sources_name_key", deferrable=False
        ),
        CheckConstraint("char_length(name) > 0", name="ck_data_sources_name_nonempty"),
        CheckConstraint("char_length(name) <= 255", name="ck_data_sources_name_length"),
        CheckConstraint(
            "(left(name, 1) COLLATE \"C\") <> ' ' AND (right(name, 1) COLLATE \"C\") <> ' '",
            name="ck_data_sources_name_edges",
        ),
        CheckConstraint(_without_controls("name"), name="ck_data_sources_name_controls"),
        CheckConstraint(
            "octet_length(name_key) <= 1024", name="ck_data_sources_name_key_bytes"
        ),
        CheckConstraint(_HOST_CHECK, name="ck_data_sources_host"),
        CheckConstraint("port BETWEEN 1 AND 65535", name="ck_data_sources_port"),
        CheckConstraint(
            "octet_length(database_name) BETWEEN 1 AND 63",
            name="ck_data_sources_database_bytes",
        ),
        CheckConstraint(
            _without_controls("database_name")
            + " AND position('=' in database_name) = 0"
            + " AND (database_name COLLATE \"C\") !~ '^(postgres|postgresql)://'",
            name="ck_data_sources_database_literal",
        ),
        CheckConstraint(
            "octet_length(username) BETWEEN 1 AND 63",
            name="ck_data_sources_username_bytes",
        ),
        CheckConstraint(
            _without_controls("username"), name="ck_data_sources_username_controls"
        ),
        CheckConstraint(
            "char_length(password_encrypted) > 0",
            name="ck_data_sources_password_token_nonempty",
        ),
        {"schema": "public"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), default=uuid.uuid4, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    name_key: Mapped[str] = mapped_column(
        Text(collation="C"),
        Computed(_NAME_KEY_EXPRESSION, persisted=True),
        nullable=False,
    )
    connector_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'postgresql'"))
    connector_config_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    public_config: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    authentication_method: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'password'"))
    read_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    host: Mapped[str | None] = mapped_column(Text, nullable=True)
    port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    database_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    username: Mapped[str | None] = mapped_column(Text, nullable=True)
    password_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True, precision=6),
        server_default=text("transaction_timestamp()"),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True, precision=6),
        server_default=text("transaction_timestamp()"),
        nullable=False,
    )


class MetadataSnapshot(Base):
    """Immutable catalog payload. Never serialize the source ORM or credentials."""
    __tablename__ = 'metadata_snapshots'
    __table_args__ = (
        Index('ix_metadata_snapshots_source_time', 'source_id', 'collected_at'),
        CheckConstraint('format_version IN (1,2)', name='ck_metadata_format'),
        {'schema':'public'},
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('public.data_sources.id', ondelete='CASCADE'), nullable=False)
    source_revision: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True, precision=6), nullable=False)
    collected_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True, precision=6), server_default=text('clock_timestamp()'), nullable=False)
    format_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    server_version: Mapped[int] = mapped_column(Integer, nullable=False)
    native_system_version: Mapped[str|None] = mapped_column(Text,nullable=True)
    scope: Mapped[list] = mapped_column(JSONB, nullable=False)
    completeness: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)


class Pipeline(Base):
    """Editable draft; bindings contain only frozen structural metadata."""
    __tablename__ = 'pipelines'
    __table_args__ = (
        CheckConstraint('revision > 0 AND latest_version >= 0', name='ck_pipeline_revision'),
        CheckConstraint('char_length(name) BETWEEN 1 AND 255', name='ck_pipeline_name'),
        CheckConstraint('char_length(description) <= 4096', name='ck_pipeline_description'),
        {'schema': 'public'},
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default='')
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    latest_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    definition: Mapped[dict] = mapped_column(JSONB, nullable=False)
    layout: Mapped[dict] = mapped_column(JSONB, nullable=False)
    validation: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True, precision=6), server_default=text('clock_timestamp()'), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True, precision=6), server_default=text('clock_timestamp()'), nullable=False)


class PipelineVersion(Base):
    """Immutable validated specification, independently reproducible after retention."""
    __tablename__ = 'pipeline_versions'
    __table_args__ = (
        UniqueConstraint('pipeline_id', 'number', name='uq_pipeline_version'),
        CheckConstraint('number > 0', name='ck_pipeline_version_number'),
        {'schema': 'public'},
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    pipeline_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('public.pipelines.id', ondelete='CASCADE'), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    definition: Mapped[dict] = mapped_column(JSONB, nullable=False)
    layout: Mapped[dict] = mapped_column(JSONB, nullable=False)
    validation: Mapped[dict] = mapped_column(JSONB, nullable=False)
    logical_plan: Mapped[dict] = mapped_column(JSONB, nullable=False)
    sql_preview: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True, precision=6), server_default=text('clock_timestamp()'), nullable=False)


class ExecutionTargetGrant(Base):
    __tablename__='execution_target_grants'
    __table_args__=(UniqueConstraint('source_id','schema_name','object_name',name='uq_execution_target_grant'),{'schema':'public'})
    id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid.uuid4)
    source_id: Mapped[uuid.UUID]=mapped_column(ForeignKey('public.data_sources.id',ondelete='CASCADE'),nullable=False)
    source_revision: Mapped[datetime]=mapped_column(TIMESTAMP(timezone=True,precision=6),nullable=False)
    schema_name: Mapped[str]=mapped_column(Text,nullable=False)
    object_name: Mapped[str]=mapped_column(Text,nullable=False)
    modes: Mapped[list]=mapped_column(JSONB,nullable=False)
    created_at: Mapped[datetime]=mapped_column(TIMESTAMP(timezone=True,precision=6),server_default=text('clock_timestamp()'),nullable=False)


class ExecutionRun(Base):
    """Immutable configuration + bounded safe control/metrics, never result rows."""
    __tablename__='execution_runs'
    __table_args__=(UniqueConstraint('idempotency_key',name='uq_execution_idempotency'),
        Index('ix_execution_run_time','created_at','id'),Index('ix_execution_run_state','state'),{'schema':'public'})
    id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid.uuid4)
    pipeline_id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),nullable=False)
    pipeline_version_id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),nullable=False)
    pipeline_name: Mapped[str]=mapped_column(Text,nullable=False)
    version_number: Mapped[int]=mapped_column(Integer,nullable=False)
    specification: Mapped[dict]=mapped_column(JSONB,nullable=False)
    specification_digest: Mapped[str]=mapped_column(Text,nullable=False)
    state: Mapped[str]=mapped_column(Text,nullable=False)
    idempotency_key: Mapped[uuid.UUID|None]=mapped_column(UUID(as_uuid=True),nullable=True)
    owner_id: Mapped[uuid.UUID|None]=mapped_column(UUID(as_uuid=True),nullable=True)
    worker_pid: Mapped[int|None]=mapped_column(Integer,nullable=True)
    worker_nonce: Mapped[uuid.UUID|None]=mapped_column(UUID(as_uuid=True),nullable=True)
    error_code: Mapped[str|None]=mapped_column(Text,nullable=True)
    readiness: Mapped[dict]=mapped_column(JSONB,nullable=False,default=dict)
    metrics: Mapped[dict]=mapped_column(JSONB,nullable=False,default=dict)
    cleanup_confirmed: Mapped[bool]=mapped_column(nullable=False,default=False)
    created_at: Mapped[datetime]=mapped_column(TIMESTAMP(timezone=True,precision=6),server_default=text('clock_timestamp()'),nullable=False)
    started_at: Mapped[datetime|None]=mapped_column(TIMESTAMP(timezone=True,precision=6),nullable=True)
    finished_at: Mapped[datetime|None]=mapped_column(TIMESTAMP(timezone=True,precision=6),nullable=True)
    updated_at: Mapped[datetime]=mapped_column(TIMESTAMP(timezone=True,precision=6),server_default=text('clock_timestamp()'),nullable=False)


class ExecutionNode(Base):
    __tablename__='execution_nodes'
    __table_args__=({'schema':'public'},)
    run_id: Mapped[uuid.UUID]=mapped_column(ForeignKey('public.execution_runs.id',ondelete='CASCADE'),primary_key=True)
    node_id: Mapped[str]=mapped_column(Text,primary_key=True)
    stage_id: Mapped[str]=mapped_column(Text,nullable=False)
    state: Mapped[str]=mapped_column(Text,nullable=False)
    metrics: Mapped[dict]=mapped_column(JSONB,nullable=False,default=dict)


class ExecutionTargetOutcome(Base):
    __tablename__='execution_target_outcomes'
    __table_args__=({'schema':'public'},)
    run_id: Mapped[uuid.UUID]=mapped_column(ForeignKey('public.execution_runs.id',ondelete='CASCADE'),primary_key=True)
    node_id: Mapped[str]=mapped_column(Text,primary_key=True)
    state: Mapped[str]=mapped_column(Text,nullable=False)
    rows_transferred: Mapped[int]=mapped_column(BigInteger,nullable=False,default=0)
    rows_committed: Mapped[int|None]=mapped_column(BigInteger,nullable=True)
    effects: Mapped[dict]=mapped_column(JSONB,nullable=False,server_default=text("'{}'::jsonb"))
    backend_pid: Mapped[int|None]=mapped_column(Integer,nullable=True)
    verification: Mapped[str]=mapped_column(Text,nullable=False,default='engine')
    error_code: Mapped[str|None]=mapped_column(Text,nullable=True)
    updated_at: Mapped[datetime]=mapped_column(TIMESTAMP(timezone=True,precision=6),server_default=text('clock_timestamp()'),nullable=False)


class ExecutionEvent(Base):
    __tablename__='execution_events'
    __table_args__=({'schema':'public'},)
    run_id: Mapped[uuid.UUID]=mapped_column(ForeignKey('public.execution_runs.id',ondelete='CASCADE'),primary_key=True)
    sequence: Mapped[int]=mapped_column(Integer,primary_key=True)
    code: Mapped[str]=mapped_column(Text,nullable=False)
    stage_id: Mapped[str|None]=mapped_column(Text,nullable=True)
    level: Mapped[str]=mapped_column(Text,nullable=False)
    created_at: Mapped[datetime]=mapped_column(TIMESTAMP(timezone=True,precision=6),server_default=text('clock_timestamp()'),nullable=False)
