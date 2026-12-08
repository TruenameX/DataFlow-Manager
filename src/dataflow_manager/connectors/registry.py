"""Explicit built-in registry; capabilities are evaluated per operation."""
from dataclasses import dataclass
from importlib.util import find_spec
from .configuration import CONFIGURATIONS, AUTHENTICATION
from .sdk import Capability as C, CapabilityDecision, ConnectorError, Operation


@dataclass(frozen=True)
class Descriptor:
    connector_id: str
    name: str
    category: str
    drivers: tuple[str, ...]
    authentication: tuple[str, ...]
    supported_versions: tuple[str, ...]
    limitations: tuple[str, ...]
    # Changes only after mandatory integration/UI acceptance, independent of install.
    status: str = "development"
    contract_version: int = 1
    config_version: int = 1

    @property
    def driver_available(self):
        return all(find_spec(name) is not None for name in self.drivers)

    def public(self):
        return {"connector_id": self.connector_id, "name": self.name, "category": self.category,
            "contract_version": self.contract_version, "connector_config_version": self.config_version,
            "authentication_methods": self.authentication, "supported_versions": self.supported_versions,
            "driver_available": self.driver_available, "status": self.status,
            "configuration_schema": CONFIGURATIONS[self.connector_id, self.config_version].model_json_schema(),
            "authentication_schema": AUTHENTICATION[self.connector_id].model_json_schema(),
            "capabilities": {c.value: self.capability(c, Operation()).__dict__ for c in C},
            "limitations": self.limitations}

    def capability(self, capability: C, operation: Operation) -> CapabilityDecision:
        if not isinstance(capability, C) or not isinstance(operation, Operation):
            raise ConnectorError("invalid_configuration")
        if not self.driver_available:
            return CapabilityDecision(False, "driver_unavailable")
        c, o, ident = capability, operation, self.connector_id
        if c is C.PARTITION_DISCOVERY:
            return CapabilityDecision(False,'typed_partition_discovery_not_in_v1; native partition keys and prefixes are metadata')
        write = {C.WRITE, C.APPEND, C.UPSERT, C.TRANSACTIONAL_WRITE, C.ROLLBACK, C.OBJECT_PUBLICATION}
        if c in write and not (o.write_granted and o.confirmed):
            return CapabilityDecision(False, "explicit_target_grant_and_confirmation_required")
        common = {C.CONNECTION_CHECK, C.METADATA_DISCOVERY, C.DATASET_DISCOVERY, C.CANCELLATION}
        if c in common:
            return CapabilityDecision(True, "bounded_operation")
        if ident == "postgresql":
            if o.system_version is not None and o.system_version.split(".")[0] not in {"14", "18"}:
                return CapabilityDecision(False, "untested_version")
            if c in {C.SCHEMA_DISCOVERY, C.SQL_PREVIEW}:
                return CapabilityDecision(True, "postgresql_v1_contract")
            if c is C.OBJECT_PUBLICATION:
                return CapabilityDecision(False, "not_object_storage")
            if o.dataset_kind not in {"table", "partitioned_table", "view", "materialized_view"}:
                return CapabilityDecision(False, "dataset_preflight_required")
            if c in write and (o.dataset_kind not in {"table", "partitioned_table"} or "insert" not in o.privileges):
                return CapabilityDecision(False, "target_or_privilege_not_supported")
            if c is C.UPSERT and "validated_unique_key" not in o.privileges:
                return CapabilityDecision(False, "validated_unique_key_required")
            return CapabilityDecision(True, "physical_profile_and_actual_catalog_validation_required")
        if ident == "clickhouse":
            if o.system_version is not None and o.system_version!='25.8.33.6':
                return CapabilityDecision(False,'untested_execution_version')
            if c in {C.SCHEMA_DISCOVERY, C.UPSERT, C.TRANSACTIONAL_WRITE, C.ROLLBACK, C.OBJECT_PUBLICATION,
                    C.JOIN_PUSHDOWN, C.AGGREGATE_PUSHDOWN, C.FILTER_PUSHDOWN}:
                return CapabilityDecision(False, "unsupported_clickhouse_v1_operation")
            if c is C.SQL_PREVIEW:
                return CapabilityDecision(True, "quoted_projection_only")
            if o.dataset_kind not in {"table", "view"}:
                return CapabilityDecision(False, "dataset_preflight_required")
            if c in write:
                if o.engine != "MergeTree" or o.dataset_kind != "table" or o.mode != "append" or "insert" not in o.privileges:
                    return CapabilityDecision(False, "append_to_verified_mergetree_only")
                return CapabilityDecision(True, "synchronous_batch_acknowledgement_no_rollback")
            return CapabilityDecision(c in {C.READ, C.BATCH_READ, C.PROJECTION_PUSHDOWN, C.PARTITION_DISCOVERY}, "clickhouse_profile_validation_required")
        if c in {C.SCHEMA_DISCOVERY, C.SQL_PREVIEW, C.FILTER_PUSHDOWN, C.PROJECTION_PUSHDOWN,
                C.JOIN_PUSHDOWN, C.AGGREGATE_PUSHDOWN, C.UPSERT, C.TRANSACTIONAL_WRITE, C.ROLLBACK}:
            return CapabilityDecision(False, "not_sql_or_transactional_storage")
        if o.format not in {"parquet", "csv", "jsonl"}:
            return CapabilityDecision(False, "explicit_supported_format_required")
        if c in write:
            ok = o.mode == "create" and o.conditional_create_verified and "put_object" in o.privileges
            return CapabilityDecision(ok, "verified_conditional_create_and_prefix_grant_required")
        return CapabilityDecision(c in {C.READ, C.BATCH_READ, C.PARTITION_DISCOVERY}, "explicit_dataset_schema_required")


BUILTINS = (
    Descriptor("postgresql", "PostgreSQL", "relational", ("psycopg",), ("password",), ("14.17", "18.6"),
        ("Existing physical profile v1; one transaction per Target.",), status="available"),
    Descriptor("clickhouse", "ClickHouse", "analytical", ("clickhouse_connect",), ("password",), ('25.8.33.6',),
        ("Append only; MergeTree requires live verification. No rollback or automatic insert retry.",),status='available'),
    Descriptor("s3", "S3-compatible Object Storage", "object_storage", ("boto3", "pyarrow"), ("access_key", "session_token"), ('MinIO RELEASE.2025-09-07T16-13-09Z',),
        ("New objects/prefixes only; conditional creation required. Amazon S3 compatibility untested.",),status='available'),
)


class ConnectorRegistry:
    def __init__(self):
        self._items = {d.connector_id: d for d in BUILTINS}

    def get(self, connector_id: str) -> Descriptor:
        try: return self._items[connector_id]
        except (KeyError, TypeError): raise ConnectorError("unsupported_operation") from None

    def list(self):
        return tuple(self._items.values())


registry = ConnectorRegistry()
