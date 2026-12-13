"""Vertica: pinned TLS, bounded catalogs/batches and COPY without implicit commit.

Only trusted built-in queries and ordinary logical tables are accepted. No
load balancing, reconnect, COPY LOCAL, external sources or arbitrary options.
"""
from dataclasses import replace
from datetime import date,datetime,time,timezone
from decimal import Decimal,localcontext
from ipaddress import ip_address
from io import BytesIO
import math
from pathlib import Path
import socket,ssl,threading
from uuid import UUID,uuid4
from .datasets import TypeKind as K
from .network import pinned_destination
from .sdk import Capability,ConnectorError,Operation
from .vertica_types import map_vertica_type

MAX_CELL=1048576
MAX_BATCH_BYTES=8388608
MAX_CATALOG_BYTES=4194304
MAX_WIRE_BYTES=8388608
VERIFIED_VERSION='25.4.0-0'


def quote_identifier(value):
    if type(value) is not str or not value or len(value.encode('utf8'))>128 or any(ord(c)<32 or ord(c)==127 for c in value):raise ConnectorError('invalid_configuration')
    return '"'+value.replace('"','""')+'"'


def projection(schema,table,fields):
    if not fields or len(fields)>128 or len(fields)!=len(set(fields)):raise ConnectorError('unsupported_operation')
    return 'SELECT '+','.join(map(quote_identifier,fields))+' FROM '+quote_identifier(schema)+'.'+quote_identifier(table)


def mapped_error(error):
    if isinstance(error,ConnectorError):return error
    code=getattr(error,'sqlstate','') or '';message=str(error).lower()
    if isinstance(error,(ssl.SSLError,ssl.CertificateError)) or 'certificate verify' in message or 'ssl requested' in message:return ConnectorError('tls_error')
    if code.startswith('28') or 'invalid username or password' in message or 'authentication failed' in message:return ConnectorError('authentication_error')
    if code=='42501' or 'permission denied' in message:return ConnectorError('write_forbidden')
    if code.startswith('53'):return ConnectorError('resource_limit')
    if code.startswith('23'):return ConnectorError('constraint_error')
    if code.startswith('22'):return ConnectorError('conversion_error')
    if code.startswith('55'):return ConnectorError('timeout')
    if code in {'40P01','40001'}:return ConnectorError('deadlock')
    if code=='57014' or 'cancel' in message or 'interrupt' in message:return ConnectorError('cancelled')
    if 'runtimecap' in message or 'timed out' in message or isinstance(error,(TimeoutError,socket.timeout)):return ConnectorError('timeout')
    if code in {'42V01','42703','42P01'}:return ConnectorError('schema_drift')
    return ConnectorError('connection_error')


def _connection_class():
    import vertica_python
    from vertica_python.vertica.connection import Connection
    from vertica_python.vertica import messages
    if vertica_python.__version__!='1.4.0':raise ConnectorError('unsupported_operation')
    class PinnedConnection(Connection):
        def __init__(self,options,destination,identity,tls):
            self._dfm_destination=destination;self._dfm_identity=identity;self._dfm_tls=tls
            super().__init__(options)
        def _raw(self,timeout=3):
            dest=self._dfm_destination;family=socket.AF_INET6 if ip_address(dest.hostaddr).version==6 else socket.AF_INET
            raw=socket.socket(family,socket.SOCK_STREAM);raw.settimeout(timeout)
            try:raw.connect((dest.hostaddr,dest.port));return raw
            except BaseException:raw.close();raise
        def establish_socket_connection(self,address_list):return self._raw()
        def enable_ssl(self,raw_socket,ssl_context,force):
            raw_socket.sendall(messages.SslRequest().get_message())
            if raw_socket.recv(1)!=b'S':raise ConnectorError('tls_error')
            return self._dfm_tls.wrap_socket(raw_socket,server_hostname=self._dfm_identity)
        def balance_load(self,raw_socket):raise ConnectorError('network_policy_denied')
        def reset_connection(self):raise ConnectorError('unsupported_operation')
        def make_GSS_authentication(self,*args):raise ConnectorError('authentication_error')
        def read_bytes(self,n):
            if type(n) is not int or n<0 or n>MAX_WIRE_BYTES:
                self.close_socket();raise ConnectorError('resource_limit')
            return super().read_bytes(n)
        def cancel(self):
            # Native cancellation token is sensitive too: original TLS identity
            # is verified before sending it on the separately pinned socket.
            raw=self._raw(timeout=1);protected=None
            try:
                protected=self.enable_ssl(raw,self._dfm_tls,True)
                protected.sendall(messages.CancelRequest(self.backend_pid,self.backend_key).get_message())
            finally:
                if protected is not None:protected.close()
                else:raw.close()
        def __str__(self):return '<PinnedVerticaConnection redacted>'
        __repr__=__str__
    return PinnedConnection


class VerticaConnector:
    connector_id='vertica'
    quote_identifier=staticmethod(quote_identifier)
    def __init__(self,config,auth,*,policy,ca_file):
        self.config=config;self.auth=auth;self.connection=None;self._write=None;self._cancelled=threading.Event();self._commit_started=False;self._failed=False
        self.last_load=None
        self.destination=pinned_destination(policy,config.host,config.port)
        ca=Path(ca_file)
        if not ca.is_absolute() or not ca.is_file():raise ConnectorError('tls_error')
        tls=ssl.create_default_context(cafile=str(ca));tls.minimum_version=ssl.TLSVersion.TLSv1_2
        try:
            cls=_connection_class()
            self.connection=cls({'host':config.host,'port':config.port,'database':config.database,
                'user':auth.username.get_secret_value(),'password':auth.password.get_secret_value(),
                'ssl':tls,'connection_timeout':30,'connection_load_balance':False,'backup_server_node':[],
                'autocommit':False,'unicode_error':'strict','disable_copy_local':True,
                'use_prepared_statements':False,'request_complex_types':False,'session_label':'dfm_'+uuid4().hex},self.destination,config.host,tls)
            version=self._query('SELECT version() AS version')[0]['version']
            if not version.startswith('Vertica Analytic Database v'):raise ConnectorError('unsupported_operation')
            self.server_version=version.removeprefix('Vertica Analytic Database v').strip()
            if self.server_version!=VERIFIED_VERSION:raise ConnectorError('unsupported_operation')
            self._query("SET TIME ZONE TO 'UTC'");self._query("SET SESSION RUNTIMECAP '120 seconds'")
            self._query("SET SESSION MEMORYCAP '2G'");self.connection.rollback()
        except BaseException as error:self.close();raise mapped_error(error) from None
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
    def _check(self):
        if self._cancelled.is_set():raise ConnectorError('cancelled')
    def _query(self,sql,params=None):
        try:
            cur=self.connection.cursor('dict');cur.execute(sql,params,use_prepared_statements=False);rows=[];size=0
            while True:
                row=cur.fetchone()
                if row is None:break
                size+=sum(len(v.encode('utf8'))*4 if isinstance(v,str) else len(v) if isinstance(v,bytes) else 128 for v in row.values())
                if len(rows)>=20000 or size>MAX_CATALOG_BYTES:raise ConnectorError('resource_limit')
                rows.append(dict(row))
            return rows
        except BaseException as error:raise mapped_error(error) from None
    def check(self):
        if self._query('SELECT 1 AS ok')!=[{'ok':1}]:raise ConnectorError('connection_error')
    def schemas(self):return self._query("SELECT schema_name AS name FROM v_catalog.schemata WHERE schema_name NOT LIKE 'v_%' ORDER BY schema_name LIMIT 20001")
    def databases(self):return [{'name':self.config.database}]
    def _dataset(self,dataset):
        if type(dataset) is not dict or dataset.get('database',self.config.database)!=self.config.database:raise ConnectorError('invalid_configuration')
        schema=dataset.get('schema') or self.config.schema_name;name=dataset.get('name');quote_identifier(schema);quote_identifier(name);return schema,name
    def discover(self,*,prefix='',cursor=None,limit=100):
        if type(prefix) is not str or cursor is not None and type(cursor) is not str or type(limit) is not int or not 1<=limit<=500:raise ConnectorError('invalid_configuration')
        escaped=prefix.replace('=','==').replace('%','=%').replace('_','=_')+'%'
        rows=self._query("""SELECT table_schema AS schema,name,kind FROM (
            SELECT table_schema,table_name AS name,'table' AS kind FROM v_catalog.tables
            UNION ALL SELECT table_schema,table_name AS name,'view' AS kind FROM v_catalog.views) t
            WHERE table_schema=%s AND name>%s AND name LIKE %s ESCAPE '=' ORDER BY name LIMIT %s""",(self.config.schema_name,cursor or '',escaped,limit+1))
        return {'items':rows[:limit],'cursor':rows[limit-1]['name'] if len(rows)>limit else None}
    def metadata(self,dataset):
        schema,name=self._dataset(dataset);params=(schema,name)
        tables=self._query('SELECT * FROM v_catalog.tables WHERE table_schema=%s AND table_name=%s',params)
        views=[] if tables else self._query('SELECT * FROM v_catalog.views WHERE table_schema=%s AND table_name=%s',params)
        if not tables and not views:raise ConnectorError('schema_drift')
        native=(tables or views)[0];kind='table' if tables else 'view'
        cols=self._query('SELECT * FROM '+('v_catalog.columns' if kind=='table' else 'v_catalog.view_columns')+' WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position',params)
        columns=[]
        for c in cols:
            t=map_vertica_type(c['data_type'],bool(c['is_nullable']) if kind=='table' else True,precision=c.get('numeric_precision') if c['data_type'].lower().startswith(('numeric','decimal','number')) else c.get('datetime_precision'),scale=c.get('numeric_scale'),length=c.get('character_maximum_length'))
            columns.append({'name':c['column_name'],'position':int(c['ordinal_position']),'native_type':c['data_type'],
                'nullable':bool(c['is_nullable']) if kind=='table' else True,'nullability_known':kind=='table','universal_type':t,'has_default':c.get('column_default') is not None,
                'default':c.get('column_default'),'identity':'always' if c.get('is_identity') else '',
                'generated':'stored' if c.get('column_set_using') else ''})
        constraints=self._query('SELECT * FROM v_catalog.table_constraints WHERE table_id=%s',(native['table_id'],)) if kind=='table' else []
        constraint_cols=self._query('SELECT * FROM v_catalog.constraint_columns WHERE table_schema=%s AND table_name=%s ORDER BY constraint_name,column_name',params) if kind=='table' else []
        ordered_keys=self._query('SELECT constraint_name,column_name,ordinal_position FROM v_catalog.primary_keys WHERE table_schema=%s AND table_name=%s ORDER BY constraint_name,ordinal_position',params) if kind=='table' else []
        keys=[]
        for c in constraints:
            if c['constraint_type'] in {'p','u'}:
                names=[v['column_name'] for v in ordered_keys if v['constraint_name']==c['constraint_name']] or [column['name'] for column in columns if any(v['constraint_name']==c['constraint_name'] and v['column_name']==column['name'] for v in constraint_cols)]
                keys.append({'name':c['constraint_name'],'columns':names,'validated':bool(c.get('is_enabled')),'deferrable':False})
        projections=self._query('SELECT projection_schema,projection_id,projection_name,is_segmented,segment_expression,segment_range,is_super_projection,is_key_constraint_projection,has_expressions,is_aggregate_projection,aggregate_type FROM v_catalog.projections WHERE anchor_table_id=%s ORDER BY projection_name LIMIT 20001',(native['table_id'],)) if kind=='table' else []
        pcols=self._query('SELECT projection_id,projection_name,projection_column_name,column_position,sort_position,encoding_type,table_column_name,is_expression,is_aggregate,partition_by_position,order_by_position,order_by_type,column_expression FROM v_catalog.projection_columns WHERE table_schema=%s AND table_name=%s ORDER BY projection_id,column_position LIMIT 20001',params) if kind=='table' else []
        comments=self._query("SELECT object_type,object_schema,object_name,child_object,CASE WHEN OCTET_LENGTH(comment)<=65536 THEN comment ELSE NULL END AS comment,COALESCE(OCTET_LENGTH(comment)>65536,FALSE) AS limited FROM v_catalog.comments WHERE object_schema=%s AND object_name=%s ORDER BY child_object",params)
        # HAS_TABLE_PRIVILEGE rejects views even when the visible view catalog
        # and SELECT grant exist. This native meta-function covers both kinds
        # and effective role/schema prerequisites without reading table rows.
        description=self._query('SELECT GET_PRIVILEGES_DESCRIPTION(%s,%s) AS privileges',
            (kind,quote_identifier(schema)+'.'+quote_identifier(name)))[0]['privileges']
        effective={p.strip().rstrip('*').lower() for p in (description or '').split(',')}
        privileges=sorted(effective & {'select','insert','update','delete'})
        return {'connector_id':'vertica','database':self.config.database,'schema':schema,'name':name,'kind':kind,
            'engine':'columnar','server_version':self.server_version,'columns':columns,'unique_keys':keys,'privileges':privileges,
            'indexes':[],'foreign_keys':[{k:v for k,v in c.items() if k!='epoch'} for c in self._query('SELECT * FROM v_catalog.foreign_keys WHERE table_schema=%s AND table_name=%s ORDER BY constraint_name,ordinal_position',params)] if kind=='table' else [],'checks':[c for c in constraints if c['constraint_type']=='c'],
            'native_metadata':{'storage_model':'columnar','partition_expression':native.get('partition_expression'),
                'projections':projections,'projection_columns':pcols,'constraints':constraints,'constraint_columns':constraint_cols,
                'comments':comments,'definition':views[0].get('view_definition') if views else None,'partition_group_expression':native.get('partition_group_expression'),'storage_mode':native.get('storage_mode'),'external':bool(native.get('is_external_iceberg_table')),'temporary':bool(native.get('is_temp_table')),'flex':bool(native.get('is_flextable')),
                'completeness':'visible_only','row_count_not_collected':True}}
    def _project(self,metadata,fields):
        columns={c['name']:c for c in metadata['columns']}
        if not fields or len(fields)>128 or len(fields)!=len(set(fields)) or not set(fields)<=columns.keys():raise ConnectorError('schema_drift')
        for name in fields:
            t=columns[name]['universal_type']
            if t.kind is K.UNSUPPORTED or t.kind is K.DECIMAL and (t.precision>38 or t.scale>12):raise ConnectorError('unsupported_operation')
        return columns
    def read_batches(self,dataset,fields,*,batch_rows=10000):
        if type(batch_rows) is not int or not 1<=batch_rows<=10000:raise ConnectorError('resource_limit')
        self._check();m=self.metadata(dataset);columns=self._project(m,fields)
        from .registry import registry
        registry.get('vertica').capability(Capability.BATCH_READ,Operation(system_version=self.server_version,dataset_kind=m['kind'],engine=m['engine'],privileges=frozenset(m['privileges']))).require()
        values=[];overs=[]
        for name in fields:
            q=quote_identifier(name);t=columns[name]['universal_type']
            if t.kind in {K.STRING,K.BINARY}:
                good='OCTET_LENGTH('+q+')<='+str(MAX_CELL)
                value='TO_HEX('+q+')' if t.kind is K.BINARY else q
                values.append('CASE WHEN '+good+' THEN '+value+' ELSE NULL END AS '+q);overs.append('CASE WHEN NOT ('+good+') THEN 1 ELSE 0 END')
            else:values.append(q)
        sql='SELECT '+','.join(values)+',('+('+'.join(overs) if overs else '0')+') AS "__dfm_oversized" FROM '+quote_identifier(m['schema'])+'.'+quote_identifier(m['name'])
        try:
            cur=self.connection.cursor('list');cur.execute(sql);out=[];size=0
            while True:
                self._check();row=cur.fetchone()
                if row is None:break
                if row[-1]:raise ConnectorError('resource_limit')
                converted=[]
                for name,v in zip(fields,row[:-1]):
                    if v is not None and columns[name]['universal_type'].kind is K.BINARY:v=bytes.fromhex(v)
                    converted.append(v)
                self._validate(tuple(converted),fields,columns)
                count=sum(len(v.encode('utf8'))*4 if isinstance(v,str) else len(v) if isinstance(v,bytes) else 256 for v in converted)
                if count>MAX_BATCH_BYTES:raise ConnectorError('resource_limit')
                if out and (len(out)>=min(batch_rows,128) or size+count>MAX_BATCH_BYTES):yield out;out=[];size=0
                out.append(tuple(converted));size+=count
            if out:yield out
        except BaseException as error:raise mapped_error(error) from None
    def _validate(self,row,fields,columns):
        if len(row)!=len(fields):raise ConnectorError('conversion_error')
        for name,value in zip(fields,row):
            c=columns[name];t=c['universal_type']
            if value is None:
                if not c['nullable']:raise ConnectorError('conversion_error')
                continue
            if t.kind is K.INT:
                if type(value) is not int or not -(2**63)<=value<2**63:raise ConnectorError('conversion_error')
            elif t.kind is K.BOOLEAN:
                if type(value) is not bool:raise ConnectorError('conversion_error')
            elif t.kind is K.DECIMAL:
                if not isinstance(value,(Decimal,int)) or isinstance(value,bool):raise ConnectorError('conversion_error')
                v=Decimal(value)
                with localcontext() as ctx:
                    ctx.prec=max(80,t.precision+5)
                    if not v.is_finite() or v!=v.quantize(Decimal(1).scaleb(-t.scale)) or abs(v)>=Decimal(10)**(t.precision-t.scale):raise ConnectorError('conversion_error')
            elif t.kind is K.FLOAT:
                if type(value) not in {int,float} or not math.isfinite(value) or float(value)!=value:raise ConnectorError('conversion_error')
            elif t.kind in {K.STRING,K.BINARY}:
                if type(value) is not (str if t.kind is K.STRING else bytes):raise ConnectorError('conversion_error')
                n=len(value.encode('utf8')) if isinstance(value,str) else len(value)
                if n>MAX_CELL:raise ConnectorError('resource_limit')
                if t.length is not None and (n>t.length or t.native.lower().split('(')[0].strip() in {'char','character','binary'} and n!=t.length):raise ConnectorError('conversion_error')
            elif t.kind is K.DATE:
                if type(value) is not date or value.year<1:raise ConnectorError('conversion_error')
            elif t.kind in {K.TIMESTAMP,K.TIMESTAMPTZ}:
                if type(value) is not datetime or value.year<1 or (value.tzinfo is not None)!=(t.kind is K.TIMESTAMPTZ) or value.microsecond%(10**(6-(t.precision or 0))):raise ConnectorError('conversion_error')
            elif t.kind is K.TIME:
                if type(value) is not time or value.tzinfo is not None or value.microsecond%(10**(6-(t.precision or 0))):raise ConnectorError('conversion_error')
            elif t.kind is K.UUID:
                if not isinstance(value,UUID):raise ConnectorError('conversion_error')
            else:raise ConnectorError('unsupported_operation')
    def begin_write(self,dataset,fields,operation,*,conflict_keys=(),update_columns=()):
        self._check()
        if self._write is not None:raise ConnectorError('unsupported_operation')
        if not operation.write_granted or not operation.confirmed:raise ConnectorError('write_forbidden')
        m=self.metadata(dataset)
        if m['kind']!='table' or any(m['native_metadata'][key] for key in ('external','temporary','flex')) or operation.mode not in {'append','upsert'}:raise ConnectorError('unsupported_operation')
        columns=self._project(m,fields)
        if any(columns[n].get('identity') or columns[n].get('generated') for n in fields):raise ConnectorError('unsupported_operation')
        privileges=set(m['privileges'])
        if 'insert' not in privileges:raise ConnectorError('write_forbidden')
        if operation.mode=='upsert':
            if not conflict_keys or not set(conflict_keys)<=set(fields) or not set(update_columns)<=set(fields)-set(conflict_keys):raise ConnectorError('unsupported_operation')
            if any(columns[n]['nullable'] or columns[n]['universal_type'].kind not in {K.INT,K.DECIMAL,K.DATE} for n in conflict_keys):raise ConnectorError('unsupported_operation')
            if not any(k['validated'] and list(conflict_keys)==k['columns'] for k in m['unique_keys']):raise ConnectorError('unsupported_operation')
            if not {'update','delete'}<=privileges:raise ConnectorError('write_forbidden')
            privileges.add('validated_unique_key')
        from .registry import registry
        registry.get('vertica').capability(Capability.UPSERT if operation.mode=='upsert' else Capability.APPEND,replace(operation,system_version=self.server_version,dataset_kind=m['kind'],engine=m['engine'],privileges=frozenset(privileges))).require()
        self.connection.rollback();self._commit_started=False;self._failed=False
        table=quote_identifier(m['schema'])+'.'+quote_identifier(m['name'])
        if operation.mode=='upsert':self._query('LOCK TABLE '+table+' IN EXCLUSIVE MODE NOWAIT')
        self._write={'table':table,'fields':tuple(fields),'columns':columns,'mode':operation.mode,'keys':tuple(conflict_keys),'updates':tuple(update_columns),'seen':set()}
    def write_batch(self,rows):
        try:return self._write_batch(rows)
        except BaseException as error:self._failed=True;raise mapped_error(error) from None
    def _write_batch(self,rows):
        self._check();state=self._write
        if not state or type(rows) is not list or len(rows)>10000:raise ConnectorError('resource_limit')
        size=0
        for row in rows:
            self._validate(row,state['fields'],state['columns'])
            size+=sum(len(v.encode('utf8'))*4 if isinstance(v,str) else len(v)*2 if isinstance(v,bytes) else 256 for v in row)
            if size>MAX_BATCH_BYTES:raise ConnectorError('resource_limit')
            if state['keys']:
                key=tuple(row[state['fields'].index(k)] for k in state['keys'])
                if key in state['seen']:raise ConnectorError('duplicate_target_keys')
                if len(state['seen'])>=100000:raise ConnectorError('resource_limit')
                state['seen'].add(key)
        if not rows:return 0
        if state['mode']=='upsert':return self._upsert(rows,state)
        token='DFMNULL_'+uuid4().hex
        if any(str(v)==token for row in rows for v in row):raise ConnectorError('conversion_error')
        def value(v):
            if v is None:return token
            if type(v) is bytes:s='0x'+v.hex()
            elif isinstance(v,datetime):s=v.isoformat(sep=' ')
            elif isinstance(v,(date,time)):s=v.isoformat()
            elif isinstance(v,bool):s='true' if v else 'false'
            else:s=str(v)
            return '"'+s.replace('\\','\\\\').replace('"','\\"').replace('\n','\\\n').replace('\r','\\\r').replace('\t','\\\t')+'"'
        data=('\n'.join('\t'.join(value(v) for v in row) for row in rows)+'\n').encode('utf8')
        if len(data)>MAX_BATCH_BYTES:raise ConnectorError('resource_limit')
        columns=','.join(quote_identifier(n)+( " FORMAT 'hex'" if state['columns'][n]['universal_type'].kind is K.BINARY else '') for n in state['fields'])
        stream='dfm_'+uuid4().hex
        sql='COPY '+state['table']+' ('+columns+") FROM STDIN DELIMITER E'\\t' ENCLOSED BY '\"' ESCAPE AS E'\\\\' NULL AS '"+token+"' ENFORCELENGTH ABORT ON ERROR STREAM NAME '"+stream+"' NO COMMIT"
        cur=self.connection.cursor('list');cur.copy(sql,BytesIO(data),buffer_size=65536);cur.fetchall()
        accepted=self._query('SELECT GET_NUM_ACCEPTED_ROWS() AS count')[0]['count'];rejected=self._query('SELECT GET_NUM_REJECTED_ROWS() AS count')[0]['count']
        self.last_load={'load_id':stream,'mechanism':'copy_stdin_no_commit','accepted_rows':int(accepted),'rejected_rows':int(rejected),'publication_status':'pending_commit'}
        if int(accepted)!=len(rows) or int(rejected)!=0:raise ConnectorError('constraint_error')
        return int(accepted)
    def _upsert(self,rows,state):
        cols=state['columns'];names=state['fields'];expressions=[]
        # Driver 1.4 uses Python percent interpolation for its bound parameters.
        # Identifier percent characters remain literals, never placeholders.
        q=lambda name:quote_identifier(name).replace('%','%%')
        for n in names:
            t=cols[n]['universal_type'];kind=t.kind
            if kind is K.BINARY:expressions.append('HEX_TO_BINARY(%s)');continue
            native={K.INT:'INT',K.BOOLEAN:'BOOLEAN',K.FLOAT:'FLOAT',K.DATE:'DATE',K.UUID:'UUID'}.get(kind)
            if kind is K.DECIMAL:native=f'NUMERIC({t.precision},{t.scale})'
            elif kind is K.STRING:native=('LONG VARCHAR' if (t.length or MAX_CELL)>65000 else 'VARCHAR')+'('+str(t.length or MAX_CELL)+')'
            elif kind in {K.TIME,K.TIMESTAMP,K.TIMESTAMPTZ}:native=('TIME' if kind is K.TIME else 'TIMESTAMP')+'('+str(t.precision or 0)+')'+(' WITH TIME ZONE' if kind is K.TIMESTAMPTZ else '')
            if native is None:raise ConnectorError('unsupported_operation')
            expressions.append('CAST(%s AS '+native+')')
        source='SELECT '+','.join(e+' AS '+q(n) for n,e in zip(names,expressions))
        sql='MERGE INTO '+state['table'].replace('%','%%')+' t USING ('+source+') s ON ('+' AND '.join('t.'+q(k)+'=s.'+q(k) for k in state['keys'])+')'
        if state['updates']:sql+=' WHEN MATCHED THEN UPDATE SET '+','.join(q(n)+'=s.'+q(n) for n in state['updates'])
        sql+=' WHEN NOT MATCHED THEN INSERT ('+','.join(map(q,names))+') VALUES ('+','.join('s.'+q(n) for n in names)+')'
        total=0;cur=self.connection.cursor('list')
        for row in rows:
            self._check();params=tuple(v.hex() if isinstance(v,bytes) else v.isoformat(sep=' ') if isinstance(v,datetime) else v.isoformat() if isinstance(v,(date,time)) else str(v) if isinstance(v,UUID) else v for v in row)
            cur.execute(sql,params,use_prepared_statements=False);results=cur.fetchall()
            if len(results)!=1 or len(results[0])!=1 or type(results[0][0]) is not int:raise ConnectorError('unknown_write_result')
            total+=results[0][0]
        return total
    def commit(self):
        self._check()
        if self._write is None or self._failed:raise ConnectorError('unsupported_operation')
        self._commit_started=True
        try:self.connection.commit()
        except BaseException:raise ConnectorError('unknown_write_result') from None
        self._write=None
        if self.last_load:self.last_load['publication_status']='committed'
    def rollback(self):
        if self._commit_started:return False
        try:self.connection.rollback();self._write=None;return True
        except BaseException:return False
    def cancel(self):
        self._cancelled.set()
        try:self.connection.cancel()
        except BaseException:
            try:self.connection.close_socket()
            except BaseException:pass
    def cancel_safe(self,timeout=1):self.cancel()
    def close(self):
        connection=self.connection;self.connection=None
        if connection is not None:
            try:connection.close()
            except BaseException:
                try:connection.close_socket()
                except BaseException:pass
