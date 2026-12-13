"""Connector contract v1: optional protocols, contextual capabilities, safe errors.

No database, driver or network dependency belongs in this module. Adapters are
explicitly registered by the application, never loaded from imported content.
"""
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, ContextManager, Iterable, Mapping, Protocol
from uuid import UUID


class ConnectorError(RuntimeError):
    CODES = frozenset({"unsupported_operation", "invalid_configuration", "driver_unavailable",
        "network_policy_denied", "dns_error", "tls_error", "authentication_error", "connection_error",
        "timeout", "cancelled", "schema_drift", "conversion_error", "resource_limit",
        "write_forbidden", "object_exists", "unknown_write_result", "cleanup_failed",
        "constraint_error", "deadlock", "rollback_unknown", "duplicate_target_keys"})

    def __init__(self, code: str):
        if code not in self.CODES:
            raise ValueError("invalid connector error")
        self.code = code
        super().__init__(code)


class Capability(StrEnum):
    CONNECTION_CHECK = "connection_check"
    METADATA_DISCOVERY = "metadata_discovery"
    SCHEMA_DISCOVERY = "schema_discovery"
    DATASET_DISCOVERY = "dataset_discovery"
    READ = "read"
    BATCH_READ = "batch_read"
    WRITE = "write"
    APPEND = "append"
    UPSERT = "upsert"
    TRANSACTIONAL_WRITE = "transactional_write"
    ROLLBACK = "rollback"
    OBJECT_PUBLICATION = "object_publication"
    SQL_PREVIEW = "sql_preview"
    FILTER_PUSHDOWN = "filter_pushdown"
    PROJECTION_PUSHDOWN = "projection_pushdown"
    JOIN_PUSHDOWN = "join_pushdown"
    AGGREGATE_PUSHDOWN = "aggregate_pushdown"
    PARTITION_DISCOVERY = "partition_discovery"
    CANCELLATION = "cancellation"
    BULK_READ = "bulk_read"
    BULK_WRITE = "bulk_write"
    DISTRIBUTION_METADATA = "distribution_metadata"
    PARTITION_METADATA = "partition_metadata"
    STORAGE_MODEL_METADATA = "storage_model_metadata"
    ASYNCHRONOUS_LOAD = "asynchronous_load"
    LOAD_STATUS = "load_status"
    TRANSACTION_SUPPORT = "transaction_support"
    PUBLICATION_CONFIRMATION = "publication_confirmation"
    QUERY_CANCELLATION = "query_cancellation"


@dataclass(frozen=True)
class Operation:
    """Facts established by current metadata/preflight, never trusted UI flags."""
    system_version: str | None = None
    dataset_kind: str | None = None
    engine: str | None = None
    mode: str | None = None
    format: str | None = None
    privileges: frozenset[str] = frozenset()
    write_granted: bool = False
    confirmed: bool = False
    conditional_create_verified: bool = False
    storage_model: str | None = None
    load_method: str | None = None
    pushdown_profile: str | None = None


@dataclass(frozen=True)
class CapabilityDecision:
    supported: bool
    reason: str

    def require(self):
        if not self.supported:
            raise ConnectorError("unsupported_operation")


class CapabilityProvider(Protocol):
    def capability(self, capability: Capability, operation: Operation) -> CapabilityDecision: ...


class PublicationStrategy(StrEnum):
    TRANSACTION = "transactional_commit"
    BATCH = "batch_acknowledgement"
    OBJECT = "object_publication"
    MANIFEST = "manifest_publication"
    ASYNCHRONOUS = "asynchronous_load"


@dataclass(frozen=True)
class WriteEffect:
    strategy: PublicationStrategy
    submitted_rows: int = 0
    acknowledged_rows: int | None = 0
    created_objects: tuple[str, ...] = ()
    published_objects: tuple[str, ...] = ()
    partial: bool = False
    unknown: bool = False
    cleanup_confirmed: bool | None = None
    loads: tuple["NativeLoadRecord", ...] = ()


@dataclass(frozen=True)
class NativeLoadRecord:
    """Closed counters/identities only: never response messages or data rows."""
    label: str
    operation_id: str | None
    submitted_rows: int
    accepted_rows: int | None
    rejected_rows: int | None
    load_status: str
    publication_status: str

    def __post_init__(self):
        import re
        if type(self.label) is not str or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',self.label):raise ValueError('invalid label')
        if self.operation_id is not None and (type(self.operation_id) is not str or not re.fullmatch(r'[0-9]{1,32}',self.operation_id)):raise ValueError('invalid operation')
        for v in (self.submitted_rows,self.accepted_rows,self.rejected_rows):
            if v is not None and (type(v) is not int or v<0):raise ValueError('invalid load count')
        if self.submitted_rows is None:raise ValueError('submitted rows required')
        counts=[v for v in (self.accepted_rows,self.rejected_rows) if v is not None]
        if any(v>self.submitted_rows for v in counts) or sum(counts)>self.submitted_rows:raise ValueError('inconsistent counts')
        if self.load_status not in {'SUBMITTED','ACCEPTED','FINISHED','REJECTED','CANCELLED','IN_DOUBT'}:raise ValueError('invalid load state')
        if self.publication_status not in {'PUBLISHED','PENDING','UNKNOWN','NOT_PUBLISHED'}:raise ValueError('invalid publication')


@dataclass(frozen=True)
class ConnectionIdentity:
    source_id: UUID
    connector_id: str
    config_version: int
    revision: str


@dataclass(frozen=True, repr=False)
class Authentication:
    """Worker-memory secret values; never a public DTO, event or plan field."""
    method: str
    values: Mapping[str, str] = field(repr=False)


class AuthenticationProvider(Protocol):
    def resolve(self, reference: ConnectionIdentity) -> Authentication: ...


class ConnectionProvider(Protocol):
    def open(self, config: Mapping[str, Any], auth: Authentication) -> ContextManager[Any]: ...


class ConnectionCheck(Protocol):
    def check(self) -> None: ...


class DatasetDiscovery(Protocol):
    def discover(self, *, cursor: str | None = None, limit: int = 100) -> Mapping: ...


class MetadataProvider(Protocol):
    def metadata(self, dataset) -> Mapping: ...


class TypeMapper(Protocol):
    def map_type(self, native_type: str): ...


class DataReader(Protocol):
    def read_batches(self, dataset, fields: tuple[str, ...], *, batch_rows: int) -> Iterable: ...


class DataWriter(Protocol):
    def write_batches(self, dataset, batches: Iterable, operation: Operation) -> WriteEffect: ...


class TransactionalDataWriter(Protocol):
    """Optional per-Target writer; the caller owns the durable commit fence.

    File/object and batch-ack adapters do not implement this interface.
    A batch result is a native affected count, not a commit acknowledgement.
    """
    def begin_write(self, dataset, fields: tuple[str, ...], operation: Operation,
                    *, conflict_keys: tuple[str, ...] = (), update_columns: tuple[str, ...] = ()) -> None: ...
    def write_batch(self, rows: list[tuple]) -> int | None: ...
    def commit(self) -> None: ...
    def rollback(self) -> bool: ...
    def cancel(self) -> None: ...
    def close(self) -> None: ...


class QueryCompiler(Protocol):
    def compile(self, typed_operation: Mapping) -> tuple[str, Mapping]: ...


class CommitStrategy(Protocol):
    def publish(self) -> WriteEffect: ...


class ErrorMapper(Protocol):
    def classify(self, error: Exception) -> ConnectorError: ...


class ResourceLifecycle(Protocol):
    def cancel(self) -> None: ...
    def close(self) -> None: ...
