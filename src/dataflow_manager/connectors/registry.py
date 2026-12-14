"""Explicit built-in registry; capabilities are evaluated per operation."""
from dataclasses import dataclass
from importlib.util import find_spec
from .configuration import CONFIGURATIONS, AUTHENTICATION,RELATIONAL_IDS,ANALYTICAL_IDS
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
        from .storage import STORES,capabilities
        files={}
        if self.connector_id in STORES:
            from .formats import REGISTRY
            enabled=self.driver_available and self.status=='available'
            files['storage_capabilities']=vars(capabilities(self.connector_id,readable=enabled))
            files['available_formats']=[name for name,spec in REGISTRY.items()
                if enabled and all(find_spec(dep) is not None for dep in spec.dependencies)]
        return {**files,
            "connector_id": self.connector_id, "name": self.name, "category": self.category,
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
        if ident in ('local_fs','sftp','hdfs','s3') and o.format:
            from .formats import validate_options
            try:validate_options(o.format)
            except ConnectorError as error:return CapabilityDecision(False,error.code)
        if ident in ('local_fs','sftp','hdfs'):
            from .storage import FORMATS,capabilities
            if self.status!='available':return CapabilityDecision(False,'unverified_storage')
            profile=capabilities(ident,readable=True,granted=o.write_granted,confirmed=o.confirmed)
            if c in {C.CONNECTION_CHECK,C.METADATA_DISCOVERY,C.DATASET_DISCOVERY,C.CANCELLATION,C.PARTITION_DISCOVERY}:
                return CapabilityDecision(True,'registered_root_only')
            if c in {C.READ,C.BATCH_READ}:return CapabilityDecision(o.format in FORMATS and o.dataset_kind in ('object','partitioned_dataset'),'fixed_file_set')
            if c in {C.WRITE,C.OBJECT_PUBLICATION,C.PUBLICATION_CONFIRMATION}:
                return CapabilityDecision(profile.write_file and o.mode=='create' and o.format in FORMATS and o.dataset_kind=='files','create_manifest_only')
            return CapabilityDecision(False,'unsupported_operation')
        if ident in ANALYTICAL_IDS:
            return self._analytical_capability(c,o)
        # New contract fields must not fall through the historical PG catch-all.
        if c is C.QUERY_CANCELLATION:return self.capability(C.CANCELLATION,o)
        if c is C.TRANSACTION_SUPPORT:return self.capability(C.TRANSACTIONAL_WRITE,o)
        if c is C.BULK_WRITE:
            return CapabilityDecision(ident=='postgresql' and o.mode=='append' and self.capability(C.APPEND,o).supported,'native_copy_append_only')
        if c is C.PUBLICATION_CONFIRMATION:
            return self.capability(C.WRITE,o)
        if c is C.STORAGE_MODEL_METADATA:
            return CapabilityDecision(ident in {'clickhouse','mysql','mariadb','mssql'} and o.dataset_kind=='table','visible_native_catalog_only')
        if c in {C.BULK_READ,C.DISTRIBUTION_METADATA,C.PARTITION_METADATA,C.ASYNCHRONOUS_LOAD,C.LOAD_STATUS}:
            return CapabilityDecision(False,'not_in_verified_legacy_profile')
        if c is C.PARTITION_DISCOVERY and ident=='s3':return CapabilityDecision(True,'bounded_hive_path_only')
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
        if ident in RELATIONAL_IDS:
            if o.system_version is not None and o.system_version not in self.supported_versions:
                return CapabilityDecision(False,'execution_version_not_verified')
            if c in {C.OBJECT_PUBLICATION,C.JOIN_PUSHDOWN,C.AGGREGATE_PUSHDOWN,C.FILTER_PUSHDOWN}:
                return CapabilityDecision(False,'not_proven_equivalent_in_relational_v1')
            if c in {C.SQL_PREVIEW,C.SCHEMA_DISCOVERY}:
                return CapabilityDecision(c is C.SQL_PREVIEW or ident in {'oracle','mssql'},'native_hierarchy_projection_only')
            if o.dataset_kind not in {'table','view','materialized_view'}:
                return CapabilityDecision(False,'dataset_preflight_required')
            if c in write:
                if o.dataset_kind!='table' or 'insert' not in o.privileges:
                    return CapabilityDecision(False,'writable_table_and_insert_privilege_required')
                if ident in {'mysql','mariadb'} and o.engine!='InnoDB':
                    return CapabilityDecision(False,'innodb_required')
                if o.mode not in {'append','upsert'}:
                    return CapabilityDecision(False,'explicit_append_or_upsert_required')
                if c is C.UPSERT and 'validated_unique_key' not in o.privileges:
                    return CapabilityDecision(False,'validated_nonnullable_unique_key_required')
                return CapabilityDecision(True,'per_target_transaction_actual_catalog_and_native_preflight_required')
            return CapabilityDecision(c in {C.READ,C.BATCH_READ,C.PROJECTION_PUSHDOWN},'bounded_native_reader')
        if c in {C.SCHEMA_DISCOVERY, C.SQL_PREVIEW, C.FILTER_PUSHDOWN, C.PROJECTION_PUSHDOWN,
                C.JOIN_PUSHDOWN, C.AGGREGATE_PUSHDOWN, C.UPSERT, C.TRANSACTIONAL_WRITE, C.ROLLBACK}:
            return CapabilityDecision(False, "not_sql_or_transactional_storage")
        if o.format not in {"parquet", "csv", "jsonl","json","avro","orc","xlsx"}:
            return CapabilityDecision(False, "explicit_supported_format_required")
        if c in write:
            ok = o.mode == "create" and o.conditional_create_verified and "put_object" in o.privileges
            return CapabilityDecision(ok, "verified_conditional_create_and_prefix_grant_required")
        return CapabilityDecision(c in {C.READ, C.BATCH_READ, C.PARTITION_DISCOVERY}, "explicit_dataset_schema_required")


    def _analytical_capability(self,c,o):
        if self.status!='available' or not self.supported_versions:
            return CapabilityDecision(False,'native_profile_not_verified')
        if o.system_version is not None and o.system_version not in self.supported_versions:
            return CapabilityDecision(False,'execution_version_not_verified')
        if c in {C.CONNECTION_CHECK,C.METADATA_DISCOVERY,C.DATASET_DISCOVERY,C.CANCELLATION,C.QUERY_CANCELLATION}:
            return CapabilityDecision(True,'bounded_verified_native_profile')
        if c is C.SCHEMA_DISCOVERY:return CapabilityDecision(self.connector_id in {'greenplum','vertica'},'native_hierarchy')
        if c is C.SQL_PREVIEW:return CapabilityDecision(True,'native_projection_only')
        if o.dataset_kind not in {'table','view','materialized_view','partitioned_table'}:
            return CapabilityDecision(False,'dataset_preflight_required')
        if c in {C.DISTRIBUTION_METADATA,C.PARTITION_METADATA,C.STORAGE_MODEL_METADATA}:
            return CapabilityDecision(o.dataset_kind in {'table','partitioned_table'},'visible_native_catalog_with_unknown_markers')
        if c in {C.READ,C.BATCH_READ,C.PROJECTION_PUSHDOWN}:return CapabilityDecision(True,'bounded_native_reader')
        if c in {C.FILTER_PUSHDOWN,C.JOIN_PUSHDOWN,C.AGGREGATE_PUSHDOWN}:
            return CapabilityDecision(self.connector_id=='greenplum' and o.pushdown_profile=='gp7_exact_scalar_C_collation_v1','trusted_typed_AST_equivalence_proof_required')
        if c is C.BULK_READ:return CapabilityDecision(False,'native_bulk_extract_not_verified; bounded batch reader available')
        writes={C.WRITE,C.APPEND,C.UPSERT,C.BULK_WRITE,C.TRANSACTIONAL_WRITE,C.ROLLBACK,C.TRANSACTION_SUPPORT,C.PUBLICATION_CONFIRMATION,C.ASYNCHRONOUS_LOAD,C.LOAD_STATUS}
        if c not in writes:return CapabilityDecision(False,'unsupported_operation')
        if not(o.write_granted and o.confirmed and 'insert' in o.privileges and o.dataset_kind in {'table','partitioned_table'}):
            return CapabilityDecision(False,'explicit_target_grant_confirmation_and_native_privilege_required')
        if self.connector_id=='starrocks':
            if o.engine!='OLAP' or o.storage_model not in {'DUP_KEYS','PRIMARY_KEYS'} or o.load_method not in {None,'stream_load'}:
                return CapabilityDecision(False,'verified_olap_model_and_stream_load_required')
            if c in {C.TRANSACTIONAL_WRITE,C.ROLLBACK,C.TRANSACTION_SUPPORT}:return CapabilityDecision(False,'stream_load_publication_not_pg_transaction')
            if c is C.UPSERT:return CapabilityDecision(o.mode=='upsert' and o.storage_model=='PRIMARY_KEYS' and 'validated_unique_key' in o.privileges,'primary_key_table_only')
            return CapabilityDecision(o.mode=='append' and o.storage_model=='DUP_KEYS' or o.mode=='upsert' and o.storage_model=='PRIMARY_KEYS','per_load_publication_independent_effects')
        if c in {C.ASYNCHRONOUS_LOAD,C.LOAD_STATUS}:return CapabilityDecision(False,'synchronous_native_transaction')
        if o.mode not in {'append','upsert'}:return CapabilityDecision(False,'explicit_mode_required')
        if self.connector_id=='greenplum' and o.engine not in {'heap','ao_row','ao_column'}:return CapabilityDecision(False,'storage_not_verified')
        if c is C.UPSERT:
            return CapabilityDecision('validated_unique_key' in o.privileges and (self.connector_id!='greenplum' or o.engine=='heap'),'validated_nonnullable_native_unique_key_required')
        if c is C.BULK_WRITE:return CapabilityDecision(self.connector_id in {'greenplum','vertica'} and o.mode=='append' and o.load_method in {None,'copy'},'native_copy_append_only; upsert_uses_parameter_batches')
        return CapabilityDecision(True,'native_transaction_and_catalog_revalidation_required')


BUILTINS = (
    Descriptor('local_fs','Local File System','file_storage',('pyarrow',),('none',),('private POSIX root',),
        ('Server-registered private directory, create only, no symlinks.',),status='available'),
    Descriptor('sftp','SFTP','file_storage',('paramiko','pyarrow'),('password','private_key'),('OpenSSH 10.6p2 internal-sftp',),
        ('Requires verified confined server and pinned SSH host key.',),status='available'),
    Descriptor('hdfs','Hadoop HDFS','file_storage',('urllib3','pyarrow'),('password',),('Hadoop 3.4.1 WebHDFS via HTTPS gateway',),
        ('Requires verified TLS gateway. Kerberos unavailable.',),status='available'),
    Descriptor('greenplum','Greenplum','mpp',('psycopg',),('password',),('7.1.0',),('Verified native Greenplum 7.1.0: COPY Append; heap-only validated-key Upsert. No PostgreSQL substitution.',),status='available'),
    Descriptor('teradata','Teradata','mpp',('teradatasql',),('password',),(),('Native profile NOT VERIFIED; official Express distribution requires authenticated download. No FastLoad or implicit retry.',),status='not_verified'),
    Descriptor('vertica','Vertica','analytical',('vertica_python',),('password',),('25.4.0-0',),('Verified Vertica 25.4.0-0: COPY NO COMMIT; bounded native MERGE. Projections are physical metadata.',),status='available'),
    Descriptor('starrocks','StarRocks','analytical',('pymysql',),('password',),('4.0.18-bebaa45',),('Verified native SQL TLS / bounded HTTPS Stream Load; DUP_KEYS Append, integer PRIMARY_KEYS full-row Upsert; CSV control characters and literal NULL marker rejected. No rollback or automatic redirect.',),status='available'),
    Descriptor("postgresql", "PostgreSQL", "relational", ("psycopg",), ("password",), ("14.17", "18.6"),
        ("Existing physical profile v1; one transaction per Target.",), status="available"),
    Descriptor("clickhouse", "ClickHouse", "analytical", ("clickhouse_connect",), ("password",), ('25.8.33.6',),
        ("Append only; MergeTree requires live verification. No rollback or automatic insert retry.",),status='available'),
    Descriptor("s3", "S3-compatible Object Storage", "object_storage", ("boto3", "pyarrow"), ("access_key", "session_token"), ('MinIO RELEASE.2025-09-07T16-13-09Z',),
        ("New objects/prefixes only; conditional creation required. Amazon S3 compatibility untested.",),status='available'),
    Descriptor('oracle','Oracle','relational',('oracledb','certifi'),('password',),('23.26.0.0.0',),
        ('Verified Free TCPS Thin native profile; No arbitrary TNS/SID/failover; bounded scalar/LOB profile.',), status='available'),
    Descriptor('mssql','Microsoft SQL Server','relational',('pytds','OpenSSL'),('password',),('16.0.4335.5',),
        ('Verified SQLServer2022 TLS rowstore native profile; No integrated/Entra authentication; numeric/date Upsert keys.',), status='available'),
    Descriptor('mysql','MySQL','relational',('pymysql',),('password',),('8.4.13',),
        ('Verified TLS/InnoDB native profile; Upsert requires one nonnullable integral unique key.',), status='available'),
    Descriptor('mariadb','MariaDB','relational',('pymysql',),('password',),('11.4.14-MariaDB-ubu2404',),
        ('Independent verified MariaDB TLS/InnoDB native profile; Integral nonnullable Upsert key only.',), status='available'),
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
