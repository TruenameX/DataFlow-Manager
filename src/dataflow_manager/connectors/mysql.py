"""Pinned TLS MySQL/MariaDB protocol adapter with explicit transaction outcomes.

Shared wire implementation does not imply server interchangeability: family,
catalog differences and supported version series are independently enforced.
No DDL, LOCAL INFILE, transparent reconnect, driver options or write retry.
"""
from datetime import date, datetime, timezone
from dataclasses import replace
from decimal import Decimal
import math
from pathlib import Path
import re
import socket
import ssl
import struct
import threading
from .datasets import TypeKind as K
from .mysql_types import map_mysql_type
from .network import pinned_destination
from .sdk import Capability, ConnectorError, Operation


def quote_identifier(value):
    if type(value) is not str or not value or len(value.encode('utf8'))>256 or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ConnectorError('invalid_configuration')
    return '`'+value.replace('`','``')+'`'


def projection(database, table, fields):
    if not fields or len(fields)>128 or len(set(fields))!=len(fields):raise ConnectorError('unsupported_operation')
    return 'SELECT '+','.join(map(quote_identifier,fields))+' FROM '+quote_identifier(database)+'.'+quote_identifier(table)


def mapped_error(error):
    if isinstance(error,ConnectorError):return error
    code=error.args[0] if getattr(error,'args',()) and type(error.args[0]) is int else None
    if isinstance(error,ssl.SSLError) or isinstance(getattr(error,'original_exception',None),ssl.SSLError):return ConnectorError('tls_error')
    if code in {1044,1045,1698}:return ConnectorError('authentication_error')
    if code in {1142,1143,1227,1370}:return ConnectorError('write_forbidden')
    if code in {1062,1048,1451,1452,3819,4025,1264,1265,1406,1364}:return ConnectorError('constraint_error')
    if code==1213:return ConnectorError('deadlock')
    if code in {1205,3024,1969}:return ConnectorError('timeout')
    if code==1317:return ConnectorError('cancelled')
    if code in {1054,1146}:return ConnectorError('schema_drift')
    return ConnectorError('connection_error')


class MySQLConnector:
    connector_id='mysql'
    version_prefix='8.4.'
    quote_identifier=staticmethod(quote_identifier)

    def __init__(self,config,auth,*,policy,ca_file):
        self.config=config;self.auth=auth;self.client=None;self._tx=False;self._commit_started=False
        self._closed=False;self._cancel_lock=threading.Lock();self._cancelled=threading.Event();self._fields=();self._seen=set()
        from dataflow_manager.security.network_policy import NetworkPolicyDenied
        try:self.destination=pinned_destination(policy,config.host,config.port)
        except NetworkPolicyDenied:raise ConnectorError('network_policy_denied') from None
        ca=Path(ca_file)
        if not ca.is_absolute() or not ca.is_file():raise ConnectorError('tls_error')
        self._tls=ssl.create_default_context(cafile=str(ca));self._tls.minimum_version=ssl.TLSVersion.TLSv1_2
        try:
            self.client=self._connect()
            row=self._query('SELECT VERSION() AS version, @@version_comment AS comment')[0]
            self.server_version=row['version'];is_maria='mariadb' in (row['version']+' '+row['comment']).lower()
            if is_maria!=(self.connector_id=='mariadb') or not self.server_version.startswith(self.version_prefix):
                raise ConnectorError('unsupported_operation')
            # Only this connection's session is changed. Invalid dates and
            # truncation must fail instead of silently becoming strings/zero.
            self._query("SET SESSION time_zone='+00:00'")
            self._query("SET SESSION sql_mode='STRICT_ALL_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION'")
            self._query('SET SESSION innodb_lock_wait_timeout=5')
            self.client.rollback()
        except Exception as error:
            self.close();raise mapped_error(error) from None

    def _connect(self):
        import pymysql
        allowed={b'mysql_native_password',b'caching_sha2_password',b'sha256_password'}
        class RestrictedConnection(pymysql.connections.Connection):
            def _request_authentication(conn):
                # PyMySQL otherwise treats SSL as preferred when the server
                # omits CLIENT_SSL. Reject before any authentication packet.
                if not conn.ssl or not conn.server_capabilities & pymysql.constants.CLIENT.SSL:
                    raise ConnectorError('tls_error')
                if conn._auth_plugin_name.encode() not in allowed:raise ConnectorError('authentication_error')
                return super()._request_authentication()
            def _process_auth(conn,plugin_name,auth_packet):
                if plugin_name not in allowed:raise ConnectorError('authentication_error')
                return super()._process_auth(plugin_name,auth_packet)
        connection=RestrictedConnection(host=self.config.host,port=self.config.port,database=self.config.database,
            user=self.auth.username.get_secret_value(),password=self.auth.password.get_secret_value(),
            ssl=self._tls,charset='utf8mb4',autocommit=False,local_infile=False,binary_prefix=True,
            connect_timeout=3,read_timeout=30,write_timeout=30,defer_connect=True)
        raw=None
        try:
            # Socket endpoint uses only the checked numeric address. Driver
            # retains configured host for SNI/certificate hostname verification.
            raw=socket.create_connection((self.destination.hostaddr,self.destination.port),timeout=3)
            connection.connect(sock=raw)
            if not isinstance(connection._sock,ssl.SSLSocket):raise ConnectorError('tls_error')
            return connection
        except BaseException:
            if raw is not None:raw.close()
            try:connection.close()
            except Exception:pass
            raise

    def _query(self,sql,parameters=None):
        import pymysql
        try:
            with self.client.cursor(pymysql.cursors.DictCursor) as cursor:
                if self._cancelled.is_set():raise ConnectorError('cancelled')
                cursor.execute(sql,parameters);rows=cursor.fetchmany(20001)
                if self._cancelled.is_set():raise ConnectorError('cancelled')
                if len(rows)>20000:raise ConnectorError('resource_limit')
                return list(rows)
        except Exception as error:raise mapped_error(error) from None

    def _dataset(self,dataset):
        if not isinstance(dataset,dict) or dataset.get('database',self.config.database)!=self.config.database:
            raise ConnectorError('invalid_configuration')
        name=dataset.get('name');quote_identifier(name);return self.config.database,name

    def check(self):
        try:self.client.ping(reconnect=False)
        except Exception as error:raise mapped_error(error) from None

    def databases(self):
        if not self._tx:self.client.rollback()
        return self._query('SELECT SCHEMA_NAME AS name, DEFAULT_CHARACTER_SET_NAME AS character_set, DEFAULT_COLLATION_NAME AS collation FROM information_schema.SCHEMATA ORDER BY SCHEMA_NAME LIMIT 20001')

    def discover(self,*,prefix='',cursor=None,limit=100):
        if type(limit) is not int or not 1<=limit<=500 or type(prefix) is not str or cursor is not None and type(cursor) is not str:
            raise ConnectorError('invalid_configuration')
        if not self._tx:self.client.rollback()
        escaped=prefix.replace('=','==').replace('%','=%').replace('_','=_')+'%'
        rows=self._query("""SELECT TABLE_SCHEMA AS database_name,TABLE_NAME AS name,TABLE_TYPE AS object_type,
            ENGINE AS engine,TABLE_COMMENT AS comment FROM information_schema.TABLES
            WHERE TABLE_SCHEMA=%s AND TABLE_NAME>%s AND TABLE_NAME LIKE %s ESCAPE '='
            ORDER BY TABLE_NAME LIMIT %s""",(self.config.database,cursor or '',escaped,limit+1))
        return {'items':rows[:limit],'cursor':rows[limit-1]['name'] if len(rows)>limit else None}

    def metadata(self,dataset):
        if not self._tx:self.client.rollback()
        database,name=self._dataset(dataset)
        tables=self._query('SELECT TABLE_TYPE AS object_type,ENGINE AS engine,TABLE_COLLATION AS collation,TABLE_COMMENT AS comment FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s LIMIT 2',(database,name))
        if len(tables)!=1:raise ConnectorError('schema_drift')
        table=tables[0]
        if table['object_type'] not in {'BASE TABLE','VIEW','SYSTEM VERSIONED'}:raise ConnectorError('unsupported_operation')
        raw=self._query('''SELECT COLUMN_NAME AS name,ORDINAL_POSITION AS position,COLUMN_TYPE AS native_type,
            IS_NULLABLE AS is_nullable,COLUMN_DEFAULT AS default_value,EXTRA AS extra,
            NUMERIC_PRECISION AS numeric_precision,NUMERIC_SCALE AS numeric_scale,
            CHARACTER_MAXIMUM_LENGTH AS character_length,DATETIME_PRECISION AS datetime_precision,
            CHARACTER_SET_NAME AS character_set,COLLATION_NAME AS collation,COLUMN_COMMENT AS comment,
            GENERATION_EXPRESSION AS generation_expression FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION LIMIT 20001''',(database,name))
        columns=[]
        for column in raw:
            nullable=column['is_nullable']=='YES';extra=column['extra'] or ''
            t=map_mysql_type(column['native_type'],nullable,precision=column['numeric_precision'],
                scale=column['numeric_scale'],length=column['character_length'],datetime_precision=column['datetime_precision'])
            columns.append({**column,'nullable':nullable,'has_default':column['default_value'] is not None,
                'identity':'by_default' if 'auto_increment' in extra.lower() else '',
                'generated':'stored' if column.get('generation_expression') or any(v in extra.lower() for v in ('virtual generated','stored generated')) else '', 'universal_type':t})
        indexes=self._query('''SELECT INDEX_NAME AS name,NON_UNIQUE AS non_unique,SEQ_IN_INDEX AS position,
            COLUMN_NAME AS column_name,SUB_PART AS prefix_length,INDEX_TYPE AS index_type,COLLATION AS ordering
            FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s
            ORDER BY INDEX_NAME,SEQ_IN_INDEX LIMIT 20001''',(database,name))
        groups={}
        for item in indexes:groups.setdefault(item['name'],[]).append(item)
        unique=[{'name':key,'columns':[c['column_name'] for c in values],
            'validated':all(c['column_name'] is not None and c['prefix_length'] is None for c in values),
            'deferrable':False} for key,values in groups.items() if not values[0]['non_unique']]
        foreign=self._query('''SELECT CONSTRAINT_NAME AS name,COLUMN_NAME AS column_name,ORDINAL_POSITION AS position,
            REFERENCED_TABLE_SCHEMA AS referenced_database,REFERENCED_TABLE_NAME AS referenced_table,
            REFERENCED_COLUMN_NAME AS referenced_column FROM information_schema.KEY_COLUMN_USAGE
            WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s AND REFERENCED_TABLE_NAME IS NOT NULL
            ORDER BY CONSTRAINT_NAME,ORDINAL_POSITION LIMIT 20001''',(database,name))
        checks=self._query('''SELECT tc.CONSTRAINT_NAME AS name,cc.CHECK_CLAUSE AS expression
            FROM information_schema.TABLE_CONSTRAINTS tc JOIN information_schema.CHECK_CONSTRAINTS cc
            ON cc.CONSTRAINT_SCHEMA=tc.CONSTRAINT_SCHEMA AND cc.CONSTRAINT_NAME=tc.CONSTRAINT_NAME
            WHERE tc.TABLE_SCHEMA=%s AND tc.TABLE_NAME=%s AND tc.CONSTRAINT_TYPE='CHECK' LIMIT 20001''',(database,name))
        # MariaDB constrains names per table; include TABLE_NAME on its check
        # catalog join to avoid attributing another table's same-named check.
        if self.connector_id=='mariadb':
            checks=self._query('SELECT CONSTRAINT_NAME AS name,CHECK_CLAUSE AS expression FROM information_schema.CHECK_CONSTRAINTS WHERE CONSTRAINT_SCHEMA=%s AND TABLE_NAME=%s LIMIT 20001',(database,name))
        native={'engine':table['engine'],'collation':table['collation'],'comment':table['comment'],
            'server_family':self.connector_id,'completeness':'visible_only',
            'json_semantics':'LONGTEXT alias plus JSON_VALID check' if self.connector_id=='mariadb' else 'native JSON',
            'timezone':'session UTC; DATETIME remains naive','sql_mode':'session strict; zero dates rejected'}
        if table['object_type']=='VIEW':
            views=self._query('SELECT VIEW_DEFINITION AS definition,CHECK_OPTION AS check_option,IS_UPDATABLE AS is_updatable FROM information_schema.VIEWS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s LIMIT 2',(database,name))
            native['view']=views[0] if views else {'definition':None,'visibility':'unknown'}
        return {'connector_id':self.connector_id,'server_version':self.server_version,'database':database,'name':name,
            'kind':'view' if table['object_type']=='VIEW' else 'table','engine':table['engine'],
            'columns':columns,'unique_keys':unique,'foreign_keys':foreign,'indexes':indexes,'checks':checks,
            'native_metadata':native,'privileges':[]}

    def _read_value(self,value,column):
        if value is None:return None
        if isinstance(value,(str,bytes)) and len(value.encode('utf8') if isinstance(value,str) else value)>1048576:
            raise ConnectorError('resource_limit')
        t=column['universal_type'];base=column['native_type'].lower().split('(',1)[0].split()[0]
        if base=='timestamp':
            if not isinstance(value,datetime):raise ConnectorError('conversion_error')
            value=value.replace(tzinfo=timezone.utc)
        elif base=='datetime' and not isinstance(value,datetime) or base=='date' and type(value) is not date:
            raise ConnectorError('conversion_error')
        return value

    def read_batches(self,dataset,fields,*,batch_rows=10000):
        import pymysql
        if type(batch_rows) is not int or not 1<=batch_rows<=10000:raise ConnectorError('resource_limit')
        database,name=self._dataset(dataset);metadata=self.metadata(dataset);columns={c['name']:c for c in metadata['columns']}
        from .registry import registry
        registry.get(self.connector_id).capability(Capability.BATCH_READ,Operation(system_version=self.server_version,dataset_kind=metadata['kind'],engine=metadata['engine'])).require()
        if not fields or len(fields)>128 or len(set(fields))!=len(fields) or not set(fields)<=columns.keys():raise ConnectorError('schema_drift')
        cursor=self.client.cursor(pymysql.cursors.SSCursor);complete=False
        try:
            cursor.execute(projection(database,name,fields))
            while True:
                rows=cursor.fetchmany(batch_rows)
                if self._cancelled.is_set():raise ConnectorError('cancelled')
                if not rows:complete=True;break
                yield [tuple(self._read_value(v,columns[f]) for f,v in zip(fields,row)) for row in rows]
        except Exception as error:raise mapped_error(error) from None
        finally:
            if not complete:self.cancel()
            try:cursor.close()
            except Exception:pass
            try:self.client.rollback()
            except Exception:pass

    def begin_write(self,dataset,fields,operation:Operation,*,conflict_keys=(),update_columns=()):
        if self._tx or not operation.write_granted or not operation.confirmed:raise ConnectorError('write_forbidden')
        if operation.mode not in {'append','upsert'}:raise ConnectorError('unsupported_operation')
        database,name=self._dataset(dataset);actual=self.metadata(dataset);columns={c['name']:c for c in actual['columns']}
        if actual['kind']!='table' or actual['engine']!='InnoDB':raise ConnectorError('unsupported_operation')
        if not fields or len(fields)>128 or len(set(fields))!=len(fields) or not set(fields)<=columns.keys():raise ConnectorError('schema_drift')
        if any(columns[f]['generated'] or columns[f]['identity'] for f in fields):raise ConnectorError('unsupported_operation')
        key=tuple(conflict_keys);updates=tuple(update_columns)
        if operation.mode=='upsert':
            unique=actual['unique_keys']
            if len(unique)!=1 or not unique[0]['validated'] or tuple(unique[0]['columns'])!=key or not key or not set(key)<=set(fields):
                raise ConnectorError('unsupported_operation')
            if any(columns[f]['nullable'] or columns[f]['universal_type'].kind not in {K.INT,K.UINT} for f in key):raise ConnectorError('unsupported_operation')
            if not updates:updates=tuple(f for f in fields if f not in key)
            if not updates or len(set(updates))!=len(updates) or not set(updates)<=set(fields)-set(key):raise ConnectorError('unsupported_operation')
        from .registry import registry
        privileges=operation.privileges|({'validated_unique_key'} if operation.mode=='upsert' else set())
        op=replace(operation,system_version=self.server_version,dataset_kind=actual['kind'],engine=actual['engine'],privileges=frozenset(privileges))
        registry.get(self.connector_id).capability(Capability.UPSERT if operation.mode=='upsert' else Capability.APPEND,op).require()
        registry.get(self.connector_id).capability(Capability.TRANSACTIONAL_WRITE,op).require()
        try:
            self.client.rollback();self._query('SET TRANSACTION ISOLATION LEVEL SERIALIZABLE');self.client.begin();self._tx=True
            # An open statement acquires a metadata lock until this transaction
            # settles. No auto-reprepare against a changed target definition.
            self._query(projection(database,name,fields)+' LIMIT 0')
            if self.metadata(dataset)!=actual:raise ConnectorError('schema_drift')
            self._fields=tuple(fields);self._columns=columns;self._key=key;self._seen=set();self._mode=operation.mode
            self._submitted=0;self._commit_started=False
            # PyMySQL's binding interpolation also scans quoted identifiers.
            # Preserve literal percent signs independently of SQL quoting.
            param_ident=lambda value:quote_identifier(value).replace('%','%%')
            self._sql='INSERT INTO '+param_ident(database)+'.'+param_ident(name)+' ('+','.join(map(param_ident,fields))+') VALUES ('+','.join(['%s']*len(fields))+')'
            if operation.mode=='upsert':
                self._sql+=' ON DUPLICATE KEY UPDATE '+','.join(param_ident(f)+'=VALUES('+param_ident(f)+')' for f in updates)
        except Exception as error:
            self.rollback();raise mapped_error(error) from None

    def _write_value(self,value,column):
        if value is None:
            if not column['nullable']:raise ConnectorError('conversion_error')
            return None
        t=column['universal_type'];base=column['native_type'].lower().split('(',1)[0].split()[0]
        if t.kind in {K.INT,K.UINT}:
            if isinstance(value,Decimal) and value.is_finite() and value==value.to_integral_value():value=int(value)
            bits=24 if base=='mediumint' else t.bits
            if type(value) is not int or not (0 if t.kind is K.UINT else -2**(bits-1))<=value<(2**bits if t.kind is K.UINT else 2**(bits-1)):
                raise ConnectorError('conversion_error')
            if base=='year' and value!=0 and not 1901<=value<=2155:raise ConnectorError('conversion_error')
        elif t.kind is K.DECIMAL:
            if not isinstance(value,Decimal) or not value.is_finite():raise ConnectorError('conversion_error')
            with __import__('decimal').localcontext() as context:
                context.prec=100
                if value.quantize(Decimal(1).scaleb(-t.scale))!=value or abs(value)>=Decimal(10)**(t.precision-t.scale):raise ConnectorError('conversion_error')
        elif t.kind is K.FLOAT:
            if type(value) is not float or not math.isfinite(value):raise ConnectorError('conversion_error')
            if t.bits==32:
                try:exact=struct.unpack('!f',struct.pack('!f',value))[0]
                except (OverflowError,struct.error):raise ConnectorError('conversion_error') from None
                if exact!=value:raise ConnectorError('conversion_error')
        elif t.kind is K.STRING:
            if type(value) is not str or t.length is not None and len(value)>t.length:raise ConnectorError('conversion_error')
            if base=='char' and value.endswith(' '):raise ConnectorError('conversion_error')
        elif t.kind is K.BINARY:
            if type(value) is not bytes or t.length is not None and len(value)>t.length:raise ConnectorError('conversion_error')
            if base=='binary' and len(value)!=t.length:raise ConnectorError('conversion_error')
            if base=='bit':
                bits=int(re.search(r'\((\d+)\)',column['native_type'])[1])
                if len(value)!=(bits+7)//8 or int.from_bytes(value,'big')>=2**bits:raise ConnectorError('conversion_error')
        elif t.kind is K.DATE:
            if type(value) is not date or value.year<1000:raise ConnectorError('conversion_error')
        elif t.kind in {K.TIMESTAMP,K.TIMESTAMPTZ}:
            if not isinstance(value,datetime) or value.year<1000 or value.microsecond%(10**(6-(t.precision or 0))):raise ConnectorError('conversion_error')
            if t.kind is K.TIMESTAMPTZ:
                if value.tzinfo is None:raise ConnectorError('conversion_error')
                value=value.astimezone(timezone.utc).replace(tzinfo=None)
            elif value.tzinfo is not None:raise ConnectorError('conversion_error')
        elif t.kind is K.JSON:
            import json
            if type(value) is not str:raise ConnectorError('conversion_error')
            try:json.loads(value)
            except (TypeError,ValueError):raise ConnectorError('conversion_error') from None
        else:raise ConnectorError('unsupported_operation')
        if isinstance(value,(str,bytes)) and len(value.encode('utf8') if isinstance(value,str) else value)>1048576:raise ConnectorError('resource_limit')
        return value

    def write_batch(self,rows):
        if not self._tx:raise ConnectorError('write_forbidden')
        if self._cancelled.is_set():raise ConnectorError('cancelled')
        if not rows:return 0
        if len(rows)>10000:raise ConnectorError('resource_limit')
        checked=[];size=0
        for row in rows:
            if len(row)!=len(self._fields):raise ConnectorError('conversion_error')
            try:values=tuple(self._write_value(v,self._columns[f]) for f,v in zip(self._fields,row))
            except (ValueError,TypeError,ArithmeticError):raise ConnectorError('conversion_error') from None
            size+=sum(len(v.encode('utf8')) if isinstance(v,str) else len(v) if isinstance(v,bytes) else 32 for v in values)
            if size>16*1024**2:raise ConnectorError('resource_limit')
            if self._mode=='upsert':
                key=tuple(values[self._fields.index(f)] for f in self._key)
                if key in self._seen:raise ConnectorError('duplicate_target_keys')
                if len(self._seen)>=100000:raise ConnectorError('resource_limit')
                self._seen.add(key)
            checked.append(values)
        try:
            with self.client.cursor() as cursor:
                # executemany may rewrite INSERT into multi-values but does not
                # commit. The whole target transaction settles independently.
                cursor.executemany(self._sql,checked)
                affected=cursor.rowcount
            if self._cancelled.is_set():raise ConnectorError('cancelled')
            self._submitted+=len(checked)
            # Native ODKU affected-count semantics: update=2, insert=1,
            # unchanged=0. This is not a count of distinct destination rows.
            return affected if type(affected) is int and affected>=0 else None
        except Exception as error:raise mapped_error(error) from None

    def commit(self):
        if not self._tx:raise ConnectorError('write_forbidden')
        self._commit_started=True
        try:self.client.commit();self._tx=False;self._commit_started=False
        except Exception:raise ConnectorError('unknown_write_result') from None

    def rollback(self):
        if self._commit_started:return False
        try:
            if self.client is not None:self.client.rollback()
            self._tx=False;return True
        except Exception:return False

    def cancel(self):
        if self._closed or self.client is None or self._commit_started:return
        self._cancelled.set()
        with self._cancel_lock:
            auxiliary=None
            try:
                ident=self.client.thread_id()
                if type(ident) is not int or not 0<ident<2**32:raise ConnectorError('connection_error')
                auxiliary=self._connect()
                with auxiliary.cursor() as cursor:cursor.execute('KILL QUERY '+str(ident))
            except Exception:pass
            finally:
                if auxiliary is not None:auxiliary.close()

    def cancel_safe(self,timeout=1):self.cancel()

    def close(self):
        self._closed=True
        if self.client is not None:
            try:self.client.close()
            except Exception:pass
            self.client=None

    def __enter__(self):return self
    def __exit__(self,*_):self.close()


class MariaDBConnector(MySQLConnector):
    connector_id='mariadb'
    version_prefix='11.4.'
