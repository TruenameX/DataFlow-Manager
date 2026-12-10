"""Single-endpoint Oracle Thin/TCPS adapter; no arbitrary SQL or descriptors.

The socket guard is process-global for the connection lifetime. This adapter is
used only in the existing isolated single-worker execution/metadata process;
concurrent connections in that process fail closed. No client libraries, TNS
files, wallet discovery, pooling, failover or transparent retry are enabled.
"""
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime,timezone
from decimal import Decimal
from ipaddress import ip_address
from pathlib import Path
import os
import math
import socket
import ssl
import struct
import threading
from .network import pinned_destination
from .oracle_types import map_oracle_type
from .sdk import ConnectorError,Capability,Operation

_GUARD=threading.Lock()
MAX_CELL=1024**2
MAX_BATCH_BYTES=8*1024**2


def quote_identifier(value):
    if type(value) is not str or not value or len(value.encode('utf-8'))>128 or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ConnectorError('invalid_configuration')
    return '"'+value.replace('"','""')+'"'


@contextmanager
def endpoint_guard(destination):
    """All driver resolution/reconnect/redirect attempts retain a pinned peer."""
    if not _GUARD.acquire(blocking=False):raise ConnectorError('unsupported_operation')
    resolve,create=socket.getaddrinfo,socket.create_connection
    allowed={destination.host,destination.hostaddr}
    def valid(host,port):
        if isinstance(host,bytes):host=host.decode('ascii')
        if host not in allowed or port!=destination.port:raise ConnectorError('network_policy_denied')
    def lookup(host,port,*args,**kwargs):
        valid(host,port)
        return resolve(destination.hostaddr,port,*args,**kwargs)
    def connect(address,*args,**kwargs):
        valid(*address)
        return create((destination.hostaddr,destination.port),*args,**kwargs)
    socket.getaddrinfo=lookup;socket.create_connection=connect
    try:yield
    finally:
        socket.getaddrinfo=resolve;socket.create_connection=create;_GUARD.release()


def strict_context(ca_file,host):
    """Thin changes check_hostname=False: reassert Python verification at TLS."""
    ca=Path(ca_file)
    if not ca.is_absolute() or not ca.is_file():raise ConnectorError('tls_error')
    class Context(ssl.SSLContext):
        def wrap_socket(self,*args,**kwargs):
            self.verify_mode=ssl.CERT_REQUIRED;self.check_hostname=True
            kwargs['server_hostname']=host
            return super().wrap_socket(*args,**kwargs)
    context=Context(ssl.PROTOCOL_TLS_CLIENT);context.load_verify_locations(cafile=str(ca))
    context.minimum_version=ssl.TLSVersion.TLSv1_2
    return context


def classify(error):
    if isinstance(error,ConnectorError):return error
    cause=error
    for _ in range(5):
        if isinstance(cause,ConnectorError):return cause
        if isinstance(cause,ssl.SSLError):return ConnectorError('tls_error')
        cause=getattr(cause,'__cause__',None)
        if cause is None:break
    info=error.args[0] if getattr(error,'args',()) else None
    code=getattr(info,'code',None);full=getattr(info,'full_code','')
    if code in {1,1400,2290,2291,2292,12899,1438}:return ConnectorError('constraint_error')
    if code in {60,54,8177}:return ConnectorError('deadlock')
    if code==1017:return ConnectorError('authentication_error')
    if code==1013:return ConnectorError('cancelled')
    if full in {'DPY-4011','DPY-6005'}:return ConnectorError('connection_error')
    if isinstance(error,ssl.SSLError) or full in {'DPY-6000'}:return ConnectorError('tls_error')
    return ConnectorError('connection_error')


class OracleConnector:
    connector_id='oracle'
    quote_identifier=staticmethod(quote_identifier)

    def __init__(self,config,auth,*,policy,ca_file):
        self.config=config;self.connection=None;self._guard=None;self._cursor=None;self._write=None
        self._commit_attempted=False;self._cancelled=False
        # No packet logging or environment-driven debug/config mechanisms.
        for key in ('PYO_DEBUG_PACKETS','ORA_DEBUG_JDWP','TNS_ADMIN','ORACLE_HOME','ORA_EDITION'):
            os.environ.pop(key,None)
        try:
            import oracledb
            import certifi  # Required only to suppress driver's macOS keychain fallback.
            if not oracledb.is_thin_mode() or oracledb.__version__!='26.2.0':raise ConnectorError('unsupported_operation')
            if getattr(config,'tls',True) is not True:raise ConnectorError('tls_error')
            username=auth.username.get_secret_value()
            if any(c in username for c in '[]/') or any(ord(c)<32 for c in username):raise ConnectorError('invalid_configuration')
            self.driver=oracledb
            destination=pinned_destination(policy,config.host,config.port)
            self._guard=endpoint_guard(destination);self._guard.__enter__()
            params=oracledb.ConnectParams(host=config.host,port=config.port,service_name=config.service_name,
                protocol='tcps',server_type='dedicated',retry_count=0,retry_delay=0,tcp_connect_timeout=3,
                ssl_server_dn_match=True,ssl_context=strict_context(ca_file,config.host),disable_oob=True,
                use_tcp_fast_open=False,use_sni=False,use_eztls=False,stmtcachesize=0,
                config_dir='',externalauth=False,events=False,program='DataFlowManager',machine='trusted-local',osuser='dataflow')
            self.connection=oracledb.connect(user=username,password=auth.password.get_secret_value(),params=params)
            self.connection.autocommit=False;self.connection.call_timeout=30000
            self.server_version=self.connection.version
            self.user=self._query("SELECT SYS_CONTEXT('USERENV','SESSION_USER') AS name FROM DUAL",limit=1)[0]['name']
            self.schema=config.schema_name or self.user
            # SQL statement text is constant; neither names nor secrets are SQL.
            self._query("ALTER SESSION SET TIME_ZONE='+00:00'",limit=0)
        except BaseException as error:
            self.close()
            if isinstance(error,(KeyboardInterrupt,SystemExit)):raise
            raise classify(error) from None

    def _check(self):
        if self._cancelled:raise ConnectorError('cancelled')

    def _query(self,sql,params=None,*,limit=20000):
        self._check()
        try:
            with self.connection.cursor() as cursor:
                cursor.arraysize=100;cursor.prefetchrows=100
                cursor.execute(sql,params or {},fetch_decimals=True,fetch_lobs=True)
                if limit==0:return []
                names=[c.name.lower() for c in cursor.description]
                rows=cursor.fetchmany(limit+1)
                if len(rows)>limit:raise ConnectorError('resource_limit')
                # Catalog numeric values here are integers. Preserve exactness
                # without leaking Decimal objects into the JSON metadata DTO.
                return [dict(zip(names,(int(v) if isinstance(v,Decimal) and v==v.to_integral_value() else str(v) if isinstance(v,Decimal) else v for v in row))) for row in rows]
        except Exception as error:raise classify(error) from None

    def check(self):
        if self._query('SELECT 1 AS ok FROM DUAL',limit=1)!=[{'ok':1}]:raise ConnectorError('connection_error')

    def schemas(self):
        return self._query("SELECT DISTINCT owner AS name FROM all_objects WHERE object_type IN ('TABLE','VIEW','MATERIALIZED VIEW') ORDER BY owner FETCH FIRST 20001 ROWS ONLY")

    def discover(self,*,prefix='',cursor=None,limit=100):
        if type(limit) is not int or not 1<=limit<=500 or type(prefix) is not str or cursor is not None and type(cursor) is not str:
            raise ConnectorError('invalid_configuration')
        # ALL_OBJECTS exposes both TABLE storage and MATERIALIZED VIEW entries
        # for one MV. Resolve the native identity before cursor pagination.
        predicate=' AND SUBSTR(object_name,1,:prefix_len)=:prefix' if prefix else ''
        params={'owner':self.schema,'after':cursor or chr(1),'count':limit+1}
        if prefix:params.update(prefix_len=len(prefix),prefix=prefix)
        rows=self._query("""SELECT owner AS schema_name,object_name AS name,
            CASE WHEN MAX(CASE WHEN object_type='MATERIALIZED VIEW' THEN 1 ELSE 0 END)=1
                 THEN 'MATERIALIZED VIEW' ELSE MAX(object_type) END AS native_kind
            FROM all_objects WHERE owner=:owner AND object_type IN ('TABLE','VIEW','MATERIALIZED VIEW')
            AND object_name>:after"""+predicate+" GROUP BY owner,object_name ORDER BY object_name FETCH FIRST :count ROWS ONLY",params)
        for row in rows:row.update(schema=row.pop('schema_name'),kind={'TABLE':'table','VIEW':'view','MATERIALIZED VIEW':'materialized_view'}[row['native_kind']])
        return {'items':rows[:limit],'cursor':rows[limit-1]['name'] if len(rows)>limit else None}

    def _dataset(self,dataset):
        if not isinstance(dataset,dict):raise ConnectorError('invalid_configuration')
        schema=dataset.get('schema') or self.schema;name=dataset.get('name')
        quote_identifier(schema);quote_identifier(name)
        if dataset.get('database') not in {None,self.config.service_name}:raise ConnectorError('invalid_configuration')
        return schema,name

    def metadata(self,dataset):
        schema,name=self._dataset(dataset);params={'owner':schema,'name':name}
        objects=self._query("""SELECT object_type FROM all_objects WHERE owner=:owner AND object_name=:name
            AND object_type IN ('TABLE','VIEW','MATERIALIZED VIEW') ORDER BY object_type""",params,limit=2)
        if not objects:raise ConnectorError('schema_drift')
        native_kind='MATERIALIZED VIEW' if any(r['object_type']=='MATERIALIZED VIEW' for r in objects) else objects[0]['object_type']
        columns=self._query("""SELECT column_name AS name,column_id AS position,data_type AS native_type,data_length,char_length,char_used,
            data_precision,data_scale,nullable,default_length,identity_column,virtual_column
            FROM all_tab_cols WHERE owner=:owner AND table_name=:name AND hidden_column='NO' ORDER BY column_id""",params)
        if not columns or len(columns)>128:raise ConnectorError('unsupported_operation')
        identities=self._query('SELECT column_name,generation_type FROM all_tab_identity_cols WHERE owner=:owner AND table_name=:name',params)
        identity={c['column_name']:c['generation_type'] for c in identities}
        for c in columns:
            c['nullable']=c['nullable']=='Y';c['position']=int(c['position'])
            c['universal_type']=map_oracle_type(c['native_type'],c['nullable'],data_precision=c['data_precision'],data_scale=c['data_scale'],char_length=c['char_length'],data_length=c['data_length'])
            c['has_default']=bool(c['default_length']);c['identity']='always' if identity.get(c['name'])=='ALWAYS' else 'by_default' if c['name'] in identity else ''
            c['generated']='virtual' if c['virtual_column']=='YES' else ''
        constraints=self._query("""SELECT c.constraint_name AS name,c.constraint_type,c.status,c.validated,c.deferrable,c.deferred,
            c.r_owner,c.r_constraint_name,c.delete_rule,c.search_condition_vc
            FROM all_constraints c WHERE c.owner=:owner AND c.table_name=:name ORDER BY c.constraint_name""",params)
        keycolumns=self._query("""SELECT constraint_name,column_name,position FROM all_cons_columns
            WHERE owner=:owner AND table_name=:name ORDER BY constraint_name,position""",params)
        members={}
        for c in keycolumns:members.setdefault(c['constraint_name'],[]).append(c['column_name'])
        unique=[];foreign=[];checks=[]
        for c in constraints:
            c['columns']=members.get(c['name'],[])
            if c['constraint_type'] in {'P','U'}:
                unique.append({'name':c['name'],'columns':c['columns'],'validated':c['validated']=='VALIDATED' and c['status']=='ENABLED',
                    'deferrable':c['deferrable']=='DEFERRABLE','primary':c['constraint_type']=='P'})
            elif c['constraint_type']=='R':
                reference=self._query('SELECT owner,table_name FROM all_constraints WHERE owner=:owner AND constraint_name=:name',{'owner':c['r_owner'],'name':c['r_constraint_name']},limit=1)
                reference_columns=self._query('SELECT column_name FROM all_cons_columns WHERE owner=:owner AND constraint_name=:name ORDER BY position',{'owner':c['r_owner'],'name':c['r_constraint_name']}) if reference else []
                c['references']={'schema':reference[0]['owner'],'table':reference[0]['table_name'],'columns':[r['column_name'] for r in reference_columns]} if reference else None
                c['reference_completeness']='visible' if reference else 'unknown_or_inaccessible'
                foreign.append(c)
            elif c['constraint_type']=='C':checks.append(c)
        indexes=self._query('SELECT index_name AS name,index_type,uniqueness,status FROM all_indexes WHERE owner=:owner AND table_name=:name ORDER BY index_name',params)
        index_columns=self._query('SELECT index_name,column_name,column_position,descend FROM all_ind_columns WHERE index_owner=:owner AND table_name=:name ORDER BY index_name,column_position',params)
        for index in indexes:index['columns']=[c for c in index_columns if c['index_name']==index['name']]
        comments=self._query('SELECT comments FROM all_tab_comments WHERE owner=:owner AND table_name=:name',params,limit=1)
        column_comments=self._query('SELECT column_name,comments FROM all_col_comments WHERE owner=:owner AND table_name=:name',params)
        definitions=[]
        if native_kind=='VIEW':definitions=self._query('SELECT text_length,text FROM all_views WHERE owner=:owner AND view_name=:name AND text_length<=65536',params,limit=1)
        if native_kind=='MATERIALIZED VIEW':definitions=self._query('SELECT query_len,query FROM all_mviews WHERE owner=:owner AND mview_name=:name AND query_len<=65536',params,limit=1)
        sequences=self._query('SELECT sequence_name,min_value,max_value,increment_by,cycle_flag,order_flag,cache_size FROM all_sequences WHERE sequence_owner=:owner ORDER BY sequence_name',{'owner':schema})
        # Visibility is not INSERT/UPDATE authority. Actual DML is still checked by
        # Oracle, and ownership grants are facts only for the current own schema.
        privileges=['select','insert','update'] if schema==self.user else []
        if schema!=self.user:
            grants=self._query("""SELECT privilege FROM all_tab_privs WHERE table_schema=:owner AND table_name=:name
                AND grantee IN (SYS_CONTEXT('USERENV','SESSION_USER'),'PUBLIC')""",params)
            privileges=[r['privilege'].lower() for r in grants if r['privilege'] in {'SELECT','INSERT','UPDATE'}]
        return {'connector_id':'oracle','server_version':self.server_version,'database':self.config.service_name,'schema':schema,'name':name,
            'kind':{'TABLE':'table','VIEW':'view','MATERIALIZED VIEW':'materialized_view'}[native_kind],
            'columns':columns,'unique_keys':unique,'foreign_keys':foreign,'indexes':indexes,'checks':checks,'privileges':privileges,
            'native_metadata':{'comments':comments,'column_comments':column_comments,'sequences':sequences,'definition_metadata':definitions,
                'definition_completeness':'bounded_visible' if definitions else 'not_available_or_over_64KiB','completeness':'visible_only','empty_string_semantics':'NULL','oracle_date_semantics':'timestamp_seconds'}}

    def _project(self,metadata,fields):
        columns={c['name']:c for c in metadata['columns']}
        if not fields or len(fields)!=len(set(fields)) or not set(fields)<=columns.keys():raise ConnectorError('schema_drift')
        output=[]
        for name in fields:
            c=columns[name];t=c['universal_type']
            if t.kind.value in {'unsupported','json'} or c['native_type'].upper() in {'LONG','LONG RAW'} or t.precision is not None and t.kind.value.startswith('timestamp') and t.precision>6:
                raise ConnectorError('unsupported_operation')
            q=quote_identifier(name)
            output.append('SYS_EXTRACT_UTC('+q+') AS '+q if 'TIME ZONE' in c['native_type'].upper() else q)
        return ', '.join(output)

    def read_batches(self,dataset,fields,*,batch_rows=10000):
        if type(batch_rows) is not int or not 1<=batch_rows<=10000:raise ConnectorError('resource_limit')
        actual=self.metadata(dataset);sql='SELECT '+self._project(actual,fields)+' FROM '+quote_identifier(actual['schema'])+'.'+quote_identifier(actual['name'])
        from .registry import registry
        registry.get('oracle').capability(Capability.BATCH_READ,Operation(system_version=self.server_version,dataset_kind=actual['kind'],privileges=frozenset(actual['privileges']))).require()
        columns={c['name']:c for c in actual['columns']}
        # Bound driver prefetch using declared widths/LOB caps before asking the
        # server for rows, then bound materialized Python payloads independently.
        estimate=sum(MAX_CELL if columns[n]['native_type'].upper() in {'CLOB','NCLOB','BLOB'} else max(256,4*int(columns[n].get('data_length') or 0)) for n in fields)
        if estimate>MAX_BATCH_BYTES:raise ConnectorError('resource_limit')
        fetch_rows=min(batch_rows,128,max(1,MAX_BATCH_BYTES//max(1,estimate)))
        try:
            with self.connection.cursor() as cursor:
                cursor.arraysize=fetch_rows;cursor.prefetchrows=0
                cursor.execute(sql,fetch_decimals=True,fetch_lobs=True)
                while True:
                    self._check();rows=cursor.fetchmany(fetch_rows)
                    if not rows:break
                    output=[];materialized=0
                    for row in rows:
                        converted=[]
                        for name,value in zip(fields,row):
                            if isinstance(value,self.driver.LOB):
                                if value.size()>MAX_CELL:raise ConnectorError('resource_limit')
                                value=value.read()
                            if isinstance(value,(str,bytes)) and len(value.encode('utf8') if isinstance(value,str) else value)>MAX_CELL:raise ConnectorError('resource_limit')
                            materialized+=len(value.encode('utf8'))*4 if isinstance(value,str) else len(value) if isinstance(value,bytes) else 256
                            if materialized>MAX_BATCH_BYTES:raise ConnectorError('resource_limit')
                            if isinstance(value,datetime) and 'TIME ZONE' in columns[name]['native_type'].upper():value=value.replace(tzinfo=timezone.utc)
                            converted.append(value)
                        output.append(tuple(converted))
                    yield output
        except Exception as error:raise classify(error) from None

    def begin_write(self,dataset,fields,operation:Operation,conflict_keys=(),update_columns=()):
        if self._write is not None:raise ConnectorError('unsupported_operation')
        actual=self.metadata(dataset);columns={c['name']:c for c in actual['columns']}
        if actual['kind']!='table' or operation.mode not in {'append','upsert'}:raise ConnectorError('unsupported_operation')
        if not operation.write_granted or not operation.confirmed:raise ConnectorError('write_forbidden')
        self._project(actual,fields)
        if any(columns[n]['identity']=='always' or columns[n]['generated'] for n in fields):raise ConnectorError('unsupported_operation')
        if operation.mode=='upsert':
            valid=any(k['validated'] and not k['deferrable'] and list(conflict_keys)==k['columns'] for k in actual['unique_keys'])
            if not valid or not set(conflict_keys)<=set(fields) or any(columns[k]['nullable'] for k in conflict_keys):raise ConnectorError('unsupported_operation')
            if not set(update_columns)<=set(fields)-set(conflict_keys):raise ConnectorError('unsupported_operation')
        from .registry import registry
        privileges=frozenset(actual['privileges'])|({'validated_unique_key'} if operation.mode=='upsert' else set())
        op=replace(operation,system_version=self.server_version,dataset_kind=actual['kind'],privileges=privileges)
        registry.get('oracle').capability(Capability.UPSERT if operation.mode=='upsert' else Capability.APPEND,op).require()
        self.connection.rollback();self._cursor=self.connection.cursor();self._cursor.arraysize=128
        self._commit_attempted=False;self._failed=False
        qualified=quote_identifier(actual['schema'])+'.'+quote_identifier(actual['name'])
        try:
            self._cursor.execute('LOCK TABLE '+qualified+(' IN SHARE ROW EXCLUSIVE MODE NOWAIT' if operation.mode=='upsert' else ' IN ROW EXCLUSIVE MODE NOWAIT'))
            locked=self.metadata(dataset)
            if locked['columns']!=actual['columns'] or locked['unique_keys']!=actual['unique_keys']:
                raise ConnectorError('schema_drift')
            inputs=[];values=[]
            for i,name in enumerate(fields):
                native=columns[name]['native_type'].upper();bind=':'+str(i+1)
                if 'TIME ZONE' in native:values.append("FROM_TZ(CAST("+bind+" AS TIMESTAMP), '+00:00')");inputs.append(self.driver.DB_TYPE_TIMESTAMP)
                else:
                    values.append(bind)
                    inputs.append(self.driver.DB_TYPE_NUMBER if native.startswith(('NUMBER','FLOAT')) else self.driver.DB_TYPE_TIMESTAMP if native=='DATE' or native.startswith('TIMESTAMP') else self.driver.DB_TYPE_BINARY_FLOAT if native=='BINARY_FLOAT' else self.driver.DB_TYPE_BINARY_DOUBLE if native=='BINARY_DOUBLE' else self.driver.DB_TYPE_BOOLEAN if native=='BOOLEAN' else self.driver.DB_TYPE_BLOB if native=='BLOB' else self.driver.DB_TYPE_RAW if native=='RAW' else self.driver.DB_TYPE_CLOB if native=='CLOB' else self.driver.DB_TYPE_NCLOB if native=='NCLOB' else self.driver.DB_TYPE_NVARCHAR if native in {'NVARCHAR2','NCHAR'} else self.driver.DB_TYPE_VARCHAR)
            self._cursor.setinputsizes(*inputs)
            if operation.mode=='append':
                sql='INSERT INTO '+qualified+' ('+', '.join(map(quote_identifier,fields))+') VALUES ('+', '.join(values)+')'
            else:
                source='SELECT '+', '.join(v+' AS '+quote_identifier(n) for n,v in zip(fields,values))+' FROM DUAL'
                sql='MERGE INTO '+qualified+' t USING ('+source+') s ON ('+' AND '.join('t.'+quote_identifier(k)+'=s.'+quote_identifier(k) for k in conflict_keys)+')'
                if update_columns:sql+=' WHEN MATCHED THEN UPDATE SET '+', '.join('t.'+quote_identifier(n)+'=s.'+quote_identifier(n) for n in update_columns)
                sql+=' WHEN NOT MATCHED THEN INSERT ('+', '.join(map(quote_identifier,fields))+') VALUES ('+', '.join('s.'+quote_identifier(n) for n in fields)+')'
            self._write={'sql':sql,'fields':tuple(fields),'columns':columns,'keys':tuple(conflict_keys),'seen':set(),'mode':operation.mode}
        except Exception as error:
            self.rollback();raise classify(error) from None

    def write_batch(self,rows):
        try:return self._write_batch(rows)
        except BaseException:
            self._failed=True
            raise

    def _write_batch(self,rows):
        self._check()
        if not self._write or len(rows)>10000:raise ConnectorError('resource_limit')
        state=self._write;converted=[];key_indexes=[state['fields'].index(k) for k in state['keys']];materialized=0
        for row in rows:
            if len(row)!=len(state['fields']):raise ConnectorError('conversion_error')
            out=[]
            for name,value in zip(state['fields'],row):
                c=state['columns'][name];native=c['native_type'].upper()
                t=c['universal_type']
                if value is None and not c['nullable']:raise ConnectorError('conversion_error')
                if value=='' and c['universal_type'].kind.value=='string':raise ConnectorError('conversion_error')
                if isinstance(value,(str,bytes)) and len(value.encode('utf8') if isinstance(value,str) else value)>MAX_CELL:raise ConnectorError('resource_limit')
                materialized+=len(value.encode('utf8'))*4 if isinstance(value,str) else len(value) if isinstance(value,bytes) else 256
                if materialized>MAX_BATCH_BYTES:raise ConnectorError('resource_limit')
                if value is not None and native in {'CHAR','NCHAR'}:
                    if not isinstance(value,str) or len(value)!=int(c['char_length']):raise ConnectorError('conversion_error')
                if value is not None and native=='DATE' and (not isinstance(value,datetime) or value.microsecond!=0):raise ConnectorError('conversion_error')
                if value is not None and t.kind.value=='decimal':
                    if not isinstance(value,(Decimal,int)) or isinstance(value,bool):raise ConnectorError('conversion_error')
                    decimal=Decimal(value)
                    if not decimal.is_finite():raise ConnectorError('conversion_error')
                    # Check using tuple arithmetic; no quantize/context rounding.
                    sign,digits,exponent=decimal.as_tuple()
                    if any(digits) and (exponent < -t.scale or decimal.adjusted()>=t.precision-t.scale):raise ConnectorError('conversion_error')
                if value is not None and t.kind.value=='string':
                    if not isinstance(value,str):raise ConnectorError('conversion_error')
                    if t.length and len(value)>t.length:raise ConnectorError('conversion_error')
                    if c.get('char_used')=='B' and len(value.encode('utf8'))>c['data_length']:raise ConnectorError('conversion_error')
                if value is not None and t.kind.value=='binary':
                    if not isinstance(value,bytes) or t.length and len(value)>t.length:raise ConnectorError('conversion_error')
                if value is not None and t.kind.value=='floating_point':
                    if type(value) is not float or not math.isfinite(value):raise ConnectorError('conversion_error')
                    if t.bits==32:
                        try:exact=struct.unpack('!f',struct.pack('!f',value))[0]
                        except (OverflowError,struct.error):raise ConnectorError('conversion_error') from None
                        if exact!=value:raise ConnectorError('conversion_error')
                if value is not None and t.kind.value=='boolean' and type(value) is not bool:raise ConnectorError('conversion_error')
                if value is not None and t.kind.value.startswith('timestamp'):
                    if not isinstance(value,datetime):raise ConnectorError('conversion_error')
                    if t.precision is not None and t.precision<6 and value.microsecond%(10**(6-t.precision)):raise ConnectorError('conversion_error')
                    if 'TIME ZONE' not in native and value.tzinfo is not None:raise ConnectorError('conversion_error')
                if value is not None and 'TIME ZONE' in native:
                    if not isinstance(value,datetime) or value.tzinfo is None:raise ConnectorError('conversion_error')
                    value=value.astimezone(timezone.utc).replace(tzinfo=None)
                out.append(value)
            if key_indexes:
                key=tuple(out[i] for i in key_indexes)
                if None in key or key in state['seen']:raise ConnectorError('duplicate_target_keys')
                if len(state['seen'])>=100000:raise ConnectorError('resource_limit')
                state['seen'].add(key)
            converted.append(tuple(out))
        try:self._cursor.executemany(state['sql'],converted,batcherrors=False)
        except Exception as error:raise classify(error) from None
        return self._cursor.rowcount if self._cursor.rowcount>=0 else None

    def commit(self):
        if not self._write or self._failed:raise ConnectorError('unsupported_operation')
        self._check();self._commit_attempted=True
        try:self.connection.commit()
        except Exception:raise ConnectorError('unknown_write_result') from None
        self._write=None
        # Cursor cleanup after a positive commit ACK cannot change the native
        # transaction outcome. Connection/process cleanup still follows.
        try:self._cursor.close()
        except Exception:pass
        self._cursor=None

    def rollback(self):
        # A failed commit may already have committed; rollback cannot settle it.
        if self._commit_attempted:return False
        try:
            try:self.connection.rollback()
            except Exception as error:
                # A break sent just after a completed batch can be consumed by
                # the first rollback call. Only this acknowledged ORA-01013 is
                # safe to clear with one more idempotent rollback; no DML or
                # commit is repeated and success still requires a server ACK.
                info=error.args[0] if getattr(error,'args',()) else None
                if not self._cancelled or getattr(info,'code',None)!=1013:raise
                self.connection.rollback()
            if self._cursor:
                try:self._cursor.close()
                except Exception:pass
                self._cursor=None
            self._write=None;return True
        except Exception:return False

    def cancel(self):
        self._cancelled=True
        if self.connection:
            try:self.connection.cancel()
            except Exception:pass

    def cancel_safe(self,timeout=1):
        # Control watcher passes timeout uniformly; native cancel sends a break
        # on the existing TCPS session and does not open a new endpoint.
        self.cancel()

    def close(self):
        try:
            if self.connection:
                try:self.connection.close()
                except Exception:pass
                self.connection=None
        finally:
            if self._guard:
                self._guard.__exit__(None,None,None);self._guard=None

    def __enter__(self):return self
    def __exit__(self,*_):self.close()
