"""Bounded ClickHouse adapter: catalog/projection reads and synchronous Append.

No DDL, mutation, distributed writes, upsert or transparent write retry.
Only MergeTree is eligible for the first live-tested target profile.
"""
from dataclasses import replace
from .configuration import ClickHouseConfig, PasswordAuth
from .network import pinned_destination, pinned_pool
from .registry import registry
from .sdk import Capability, ConnectorError, Operation, PublicationStrategy, WriteEffect
from .type_mapping import clickhouse_type


def quote(value):
    if type(value) is not str or not value or len(value.encode())>1024 or any(ord(c)<32 for c in value):
        raise ConnectorError("invalid_configuration")
    return "`"+value.replace("\\", "\\\\").replace("`", "\\`")+"`"


def projection(database, table, columns):
    if not 1<=len(columns)<=128 or len(set(columns))!=len(columns):
        raise ConnectorError("unsupported_operation")
    return "SELECT "+", ".join(map(quote,columns))+" FROM "+quote(database)+"."+quote(table)


class ClickHouseConnector:
    def __init__(self, config: ClickHouseConfig, auth: PasswordAuth, *, policy, ca_file):
        import clickhouse_connect
        self.config=config;self.client=None
        destination=pinned_destination(policy,config.host,config.port)
        self.pool=pinned_pool(destination,ca_file)
        try:
            self.client=clickhouse_connect.get_client(host=config.host,port=config.port,secure=True,
                username=auth.username.get_secret_value(),password=auth.password.get_secret_value(),database=config.database,
                verify=True,ca_cert=ca_file,server_host_name=config.host,pool_mgr=self.pool,
                connect_timeout=3,send_receive_timeout=30,query_retries=0,query_limit=20001,
                autogenerate_session_id=False,show_clickhouse_errors=False,
                tz_mode='aware',tz_source='server',
                settings={"max_execution_time":30,"max_result_rows":20001,"result_overflow_mode":"throw",
                          "max_memory_usage":268435456})
        except Exception:
            self.pool.clear()
            raise ConnectorError("connection_error") from None

    def check(self):
        try:
            # Bounded read-only server operation; not PostgreSQL's no-SQL check.
            if self.client.command("SELECT 1") != 1: raise ConnectorError("connection_error")
        except Exception: raise ConnectorError("connection_error") from None

    def _catalog(self, query, parameters=None):
        try:
            rows=list(self.client.query(query,parameters=parameters).named_results())
            if len(rows)>20000:raise ConnectorError("resource_limit")
            return rows
        except ConnectorError:raise
        except Exception:raise ConnectorError("connection_error") from None

    def databases(self):
        return self._catalog("SELECT name, engine FROM system.databases ORDER BY name LIMIT 20001")

    def discover(self, *, cursor=None, limit=100):
        if type(limit) is not int or not 1<=limit<=500 or cursor is not None and not isinstance(cursor,str):
            raise ConnectorError("invalid_configuration")
        rows=self._catalog("""SELECT database, name, engine, sorting_key, partition_key, primary_key
            FROM system.tables WHERE database={db:String} AND name>{after:String}
            ORDER BY name LIMIT {count:UInt32}""",{"db":self.config.database,"after":cursor or "","count":limit+1})
        return {"items":rows[:limit],"cursor":rows[limit-1]['name'] if len(rows)>limit else None}

    def metadata(self, table):
        rows=self._catalog("""SELECT database,name,engine,sorting_key,partition_key,primary_key
            FROM system.tables WHERE database={db:String} AND name={table:String} LIMIT 2""",
            {"db":self.config.database,"table":table})
        if len(rows)!=1:raise ConnectorError("schema_drift")
        columns=self._catalog("""SELECT name,type,position,default_kind,is_in_partition_key,is_in_sorting_key,is_in_primary_key
            FROM system.columns WHERE database={db:String} AND table={table:String} ORDER BY position LIMIT 20001""",
            {"db":self.config.database,"table":table})
        return {**rows[0],"kind":"view" if rows[0]['engine'] in {"View","MaterializedView"} else "table",
            "columns":[{**c,"universal_type":clickhouse_type(c['type'])} for c in columns],
            "unique_keys":[],"primary_key_semantics":"sparse_sorting_index_not_unique_constraint",
            "completeness":"visible_only"}

    def read_batches(self, table, fields, *, batch_rows=10000):
        if type(batch_rows) is not int or not 1<=batch_rows<=10000:raise ConnectorError("resource_limit")
        actual=self.metadata(table);names={c['name'] for c in actual['columns']}
        registry.get('clickhouse').capability(Capability.BATCH_READ,Operation(system_version=self.client.server_version,dataset_kind=actual['kind'])).require()
        if not set(fields)<=names:raise ConnectorError("schema_drift")
        def exact_python_type(t):
            from .datasets import TypeKind
            if t.kind is TypeKind.TIMESTAMPTZ and (t.precision or 0)>6:
                raise ConnectorError('unsupported_operation')
            for _,child in t.children:exact_python_type(child)
        for c in actual['columns']:
            if c['name'] in fields:exact_python_type(c['universal_type'])
        query=projection(self.config.database,table,fields)
        try:
            with self.client.query_row_block_stream(query,settings={"max_block_size":batch_rows},query_formats={'String':'bytes'}) as stream:
                for block in stream:
                    for start in range(0,len(block),batch_rows):yield block[start:start+batch_rows]
        except ConnectorError:raise
        except Exception:raise ConnectorError("connection_error") from None

    def write_batches(self, table, fields, batches, operation: Operation, *, on_ack=None):
        actual=self.metadata(table)
        op=replace(operation,system_version=self.client.server_version,engine=actual['engine'],dataset_kind=actual['kind'])
        registry.get('clickhouse').capability(Capability.APPEND,op).require()
        names={c['name'] for c in actual['columns'] if not c['default_kind']}
        if not fields or not set(fields)<=names or len(set(fields))!=len(fields):raise ConnectorError("schema_drift")
        acknowledged=0;submitted=0
        for batch in batches:
            if not batch:continue
            if len(batch)>10000:raise ConnectorError("resource_limit")
            submitted+=len(batch)
            try:
                self.client.insert(table,batch,column_names=list(fields),database=self.config.database,
                    settings={"async_insert":0,"wait_for_async_insert":1,"insert_distributed_sync":1})
            except Exception:
                # The remote insert may have completed. Caller records this effect;
                # no retry, rollback claim or raw exception crosses the boundary.
                return WriteEffect(PublicationStrategy.BATCH,submitted,acknowledged,partial=acknowledged>0,unknown=True)
            acknowledged+=len(batch)
            if on_ack:on_ack(acknowledged,submitted)
        return WriteEffect(PublicationStrategy.BATCH,submitted,acknowledged)

    def close(self):
        try:
            if self.client is not None:self.client.close()
        finally:self.pool.clear()

    def __enter__(self):return self
    def __exit__(self,*_):self.close()
