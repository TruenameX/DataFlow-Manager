"""Policy-pinned execution connections and fixed current-catalog preflight."""
from ipaddress import ip_network,ip_address
import os

import psycopg
from psycopg.rows import dict_row

from dataflow_manager.security.crypto import CryptoService
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget,resolve_destination,NetworkPolicyDenied,DnsResolutionError
from dataflow_manager.security.source_connector import _validated_parameters
from dataflow_manager.db.session import check_libpq_capability
from dataflow_manager.metadata.catalog import COLUMNS,CONSTRAINTS,INDEXES
from dataflow_manager.pipelines.bindings import excerpt,structural
from dataflow_manager.pipelines.compiler import quote_identifier
from dataflow_manager.execution.domain import ExecutionError


def driver_error(error):
    code=error.sqlstate
    if code=='42501':return 'insufficient_privilege'
    if code in ('57014','55P03'):return 'timeout'
    if code and code.startswith('28'):return 'authentication_error'
    if code and code.startswith('23'):return 'constraint_error'
    if code and code.startswith('22'):return 'conversion_error'
    return 'connection_error' if isinstance(error,psycopg.OperationalError) else 'execution_failed'


def service_destination(source,destination,guard):
    if source['database']!=guard['database'] or source['port']!=guard['port']:return False
    if source['host']==guard['host'] or destination.hostaddr==guard['host']:return True
    # Local aliases must not bypass the service database exclusion. All
    # loopback aliases on this port/database are conservatively one endpoint.
    try:local_guard=guard['host']=='localhost' or ip_address(guard['host']).is_loopback
    except ValueError:local_guard=False
    return local_guard and ip_address(destination.hostaddr).is_loopback


def connect(source,payload,control):
    control.check()
    if any(k.startswith('PG') for k in os.environ):raise ExecutionError('execution_unavailable')
    try:
        entries=[NetworkTarget(p['host'],frozenset(p['ports']),tuple(ip_network(n,strict=True) for n in p['cidrs'])) for p in payload['policy']]
        destination=resolve_destination(NetworkPolicy(tuple(entries)),source['host'],source['port'])
        guard=payload['service_guard']
        if service_destination(source,destination,guard):
            raise ExecutionError('service_database_forbidden')
        password=CryptoService(payload['fernet_key']).decrypt(source['token'])
        ca=_validated_parameters(destination,source['database'],source['username'],password,payload['ca_file'])
        if check_libpq_capability().version<180000:raise ExecutionError('execution_unavailable')
        connection=psycopg.connect(host=destination.host,hostaddr=destination.hostaddr,port=destination.port,
            dbname=source['database'],user=source['username'],password=password,
            sslmode='verify-full',sslrootcert=ca,sslcertmode='disable',require_auth='scram-sha-256',
            gssencmode='disable',passfile=os.devnull,connect_timeout=10,autocommit=True,
            application_name='dfm_execution_'+payload['run_id'],options='-c search_path=pg_catalog -c timezone=UTC')
        del password
        control.register(connection)
        if connection.info.server_version//10000 not in (14,18):raise ExecutionError('unsupported_profile')
        return connection
    except NetworkPolicyDenied:raise ExecutionError('network_policy_denied') from None
    except DnsResolutionError:raise ExecutionError('dns_error') from None
    except psycopg.Error as error:raise ExecutionError(driver_error(error)) from None


def begin(connection,*,read_only=True):
    connection.execute('BEGIN ISOLATION LEVEL REPEATABLE READ '+('READ ONLY' if read_only else 'READ WRITE'))
    connection.execute("SET LOCAL statement_timeout='30s'")
    connection.execute("SET LOCAL lock_timeout='2s'")
    connection.execute("SET LOCAL idle_in_transaction_session_timeout='60s'")


def relation(binding):return quote_identifier(binding['schema'])+'.'+quote_identifier(binding['name'])


def inspect(connection,binding,*,target=None,local=False,expected_oid=None):
    """Called in the same transaction holding the relation lock through use."""
    lock='ROW EXCLUSIVE' if target is not None else 'ACCESS SHARE'
    connection.execute('LOCK TABLE '+relation(binding)+' IN '+lock+' MODE')
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('''SELECT c.oid::bigint AS oid,c.relkind,c.relrowsecurity,c.relforcerowsecurity,n.nspname AS schema,c.relname AS name
            FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=%s AND c.relname=%s''',(binding['schema'],binding['name']))
        obj=cursor.fetchone()
        if obj is None or expected_oid is not None and obj['oid']!=expected_oid:raise ExecutionError('schema_drift')
        kind={'r':'table','p':'partitioned_table','v':'view','m':'materialized_view'}.get(obj.pop('relkind'))
        if kind is None:raise ExecutionError('unsupported_profile')
        oid=obj['oid'];obj['kind']=kind
        for key,query in [('columns',COLUMNS),('constraints',CONSTRAINTS),('indexes',INDEXES)]:
            cursor.execute(query,([oid],));values=cursor.fetchmany(1601)
            if len(values)>1600:raise ExecutionError('unsupported_profile')
            for value in values:value.pop('owner',None)
            obj[key]=values
        current=excerpt(binding['source_id'],__import__('datetime').datetime.fromisoformat(binding['source_revision'].replace('Z','+00:00')),
            binding['snapshot_id'],binding['object_index'],obj)
        if structural(current)!=structural(binding):raise ExecutionError('schema_drift')
        cursor.execute("SELECT has_schema_privilege(%s,'USAGE'),has_table_privilege(%s::oid,'SELECT')",(binding['schema'],oid))
        if not all(cursor.fetchone().values()):raise ExecutionError('insufficient_privilege')
        if target is not None:
            if kind not in ('table','partitioned_table'):raise ExecutionError('target_forbidden')
            if obj['relrowsecurity'] or obj['relforcerowsecurity']:raise ExecutionError('unsupported_profile')
            columns={c['id']:c for c in binding['columns']}
            for f in target['fields']:
                cursor.execute("SELECT has_column_privilege(%s::oid,%s,'INSERT') AS allowed",(oid,columns[f['target']]['name']))
                if not cursor.fetchone()['allowed']:raise ExecutionError('insufficient_privilege')
            if target['mode']=='upsert':
                keys=target['conflict_keys']
                matches=[k for k in current['unique_keys'] if set(k['columns'])==set(keys) and k['validated'] and not k['deferrable']]
                if not matches or any(columns[k]['nullable'] for k in keys):raise ExecutionError('schema_drift')
                constraint=target.get('conflict_constraint')
                if constraint not in {k['name'] for k in matches}:raise ExecutionError('schema_drift')
                cursor.execute('''SELECT i.indisvalid,i.indisready,i.indislive,i.indimmediate,
                    i.indexprs IS NULL AS simple,i.indpred IS NULL AS nonpartial,am.amname,
                    ARRAY(SELECT oc.opcdefault AND ns.nspname='pg_catalog'
                        FROM unnest(i.indclass::oid[]) WITH ORDINALITY AS x(opclass,position)
                        JOIN pg_catalog.pg_opclass oc ON oc.oid=x.opclass
                        JOIN pg_catalog.pg_namespace ns ON ns.oid=oc.opcnamespace ORDER BY x.position) AS default_ops,
                    ARRAY(SELECT co.collation_oid=a.attcollation FROM unnest(i.indkey::smallint[]) WITH ORDINALITY AS k(number,position)
                        JOIN unnest(i.indcollation::oid[]) WITH ORDINALITY AS co(collation_oid,position) USING(position)
                        JOIN pg_catalog.pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=k.number
                        WHERE k.position<=i.indnkeyatts ORDER BY k.position) AS same_collations
                    FROM pg_catalog.pg_constraint c JOIN pg_catalog.pg_index i ON i.indexrelid=c.conindid
                    JOIN pg_catalog.pg_class ic ON ic.oid=i.indexrelid JOIN pg_catalog.pg_am am ON am.oid=ic.relam
                    WHERE c.conrelid=%s::oid AND c.conname=%s AND c.contype IN ('p','u')''',(oid,constraint))
                index=cursor.fetchone()
                if (index is None or index['amname']!='btree' or not all(index[k] for k in ('indisvalid','indisready','indislive','indimmediate','simple','nonpartial'))
                        or len(index['default_ops'])!=len(keys) or not all(index['default_ops'])
                        or len(index['same_collations'])!=len(keys) or not all(index['same_collations'])):raise ExecutionError('unsupported_profile')
                for ident in target['update_columns']:
                    cursor.execute("SELECT has_column_privilege(%s::oid,%s,'UPDATE') AS allowed",(oid,columns[ident]['name']))
                    if not cursor.fetchone()['allowed']:raise ExecutionError('insufficient_privilege')
        if local:
            cursor.execute('''SELECT a.attcollation,c.collname,c.collprovider,c.collcollate
                FROM pg_catalog.pg_attribute a LEFT JOIN pg_catalog.pg_collation c ON c.oid=a.attcollation
                WHERE a.attrelid=%s::oid AND a.attnum>0 AND NOT a.attisdropped''',(oid,))
            collations=cursor.fetchall()
            query=("SELECT datcollate,datlocprovider,datlocale FROM pg_catalog.pg_database WHERE datname=current_database()"
                if connection.info.server_version>=180000 else "SELECT datcollate,'c' AS datlocprovider,NULL AS datlocale FROM pg_catalog.pg_database WHERE datname=current_database()")
            cursor.execute(query);db=cursor.fetchone()
            allowed={'C','POSIX','C.UTF-8','C.utf8'}
            for col in collations:
                if not col['attcollation']:continue
                locale=(db['datlocale'] or db['datcollate']) if col['collprovider']=='d' else col['collcollate']
                provider=db['datlocprovider'] if col['collprovider']=='d' else col['collprovider']
                if provider not in ('b','c') or locale not in allowed:raise ExecutionError('unsupported_profile')
    return {'oid':oid,'server_version':connection.info.server_version,'permissions_checked':True}
