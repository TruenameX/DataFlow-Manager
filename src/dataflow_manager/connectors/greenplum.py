"""Greenplum 7 coordinator adapter; pinned TLS/SCRAM, bounded native COPY.

No segment endpoint discovery, gpfdist, external tables, DDL, retries or implicit
commit. The existing worker owns the durable commit fence. GP catalogs and
storage/constraint semantics are deliberately separate from PostgreSQL adapters.
"""
from dataclasses import replace
from datetime import date,datetime,time,timezone
from decimal import Decimal,localcontext
from pathlib import Path
from uuid import UUID,uuid4
import json,math,os,re,struct
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from .network import pinned_destination
from .postgresql.connection import _validated_parameters
from .greenplum_types import map_greenplum_type
from .datasets import TypeKind as K
from .sdk import ConnectorError,Operation,Capability

MAX_CELL=1024**2
MAX_BATCH_BYTES=8*1024**2
MAX_CATALOG_BYTES=4*1024**2
VERIFIED_VERSION='7.1.0'


def quote_identifier(value):
    if type(value) is not str or not value or len(value.encode('utf8'))>63 or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ConnectorError('invalid_configuration')
    return '"'+value.replace('"','""')+'"'


def classify(error):
    if isinstance(error,ConnectorError):return error
    code=getattr(error,'sqlstate',None)
    if code in {'28P01','28000'}:return ConnectorError('authentication_error')
    if code and code.startswith('23'):return ConnectorError('constraint_error')
    if code in {'40P01','40001','55P03'}:return ConnectorError('deadlock')
    if code=='57014':return ConnectorError('cancelled')
    if code=='42501':return ConnectorError('write_forbidden')
    if code in {'42703','42P01'}:return ConnectorError('schema_drift')
    if code and code.startswith('22'):return ConnectorError('conversion_error')
    # Closed text classification does not expose libpq/SQL/credentials to DTOs.
    if isinstance(error,psycopg.OperationalError):
        text=str(error).lower()
        if 'password authentication failed' in text or 'authentication method' in text:return ConnectorError('authentication_error')
        if 'certificate' in text or 'ssl' in text or 'tls' in text:return ConnectorError('tls_error')
    return ConnectorError('connection_error')


def _size(value):
    if value is None:return 1
    if isinstance(value,str):return len(value.encode('utf8'))
    if isinstance(value,(bytes,bytearray,memoryview)):return len(value)
    if isinstance(value,(list,tuple)):return sum(_size(v) for v in value)
    if isinstance(value,dict):return sum(_size(k)+_size(v) for k,v in value.items())
    return 256


class GreenplumConnector:
    connector_id='greenplum'
    quote_identifier=staticmethod(quote_identifier)

    def __init__(self,config,auth,*,policy,ca_file):
        self.config=config;self.connection=None;self._cursor=None;self._write=None
        self._commit_started=False;self._cancelled=False
        try:
            if any(k.startswith('PG') for k in os.environ):raise ConnectorError('invalid_configuration')
            if getattr(config,'tls',True) is not True:raise ConnectorError('tls_error')
            destination=pinned_destination(policy,config.host,config.port)
            user=auth.username.get_secret_value();password=auth.password.get_secret_value()
            ca=_validated_parameters(destination,config.database,user,password,ca_file)
            from dataflow_manager.db.session import check_libpq_capability
            if check_libpq_capability().version<180000:raise ConnectorError('driver_unavailable')
            self.connection=psycopg.connect(host=destination.host,hostaddr=destination.hostaddr,port=destination.port,
                dbname=config.database,user=user,password=password,connect_timeout=3,
                sslmode='verify-full',sslrootcert=ca,sslcertmode='disable',gssencmode='disable',
                require_auth='scram-sha-256',passfile=os.devnull,prepare_threshold=None,
                application_name='DataFlowManager',autocommit=False,
                options='-c timezone=UTC -c statement_timeout=30000 -c lock_timeout=3000 -c work_mem=8192 -c statement_mem=32768')
            raw=self._query('SELECT version() AS version',limit=1)[0]['version']
            match=re.search(r'Greenplum Database\s+(\d+\.\d+\.\d+)',raw)
            if not match or match[1]!=VERIFIED_VERSION or self.connection.info.server_version//10000!=12:
                raise ConnectorError('unsupported_operation')
            self.server_version=match[1];self.native_server_version=raw
            self.schema=config.schema_name
            self.connection.rollback();self.connection.isolation_level=psycopg.IsolationLevel.REPEATABLE_READ
        except BaseException as error:
            self.close()
            if isinstance(error,(KeyboardInterrupt,SystemExit)):raise
            raise classify(error) from None

    def _check(self):
        if self._cancelled:raise ConnectorError('cancelled')

    def _query(self,query,params=None,*,limit=20000):
        self._check();rows=[];size=0
        try:
            if limit==0:
                with self.connection.cursor() as c:c.execute(query,params,prepare=False)
                return []
            with self.connection.cursor(name='dfm_catalog_'+uuid4().hex,row_factory=dict_row) as c:
                c.execute(query,params)
                while True:
                    row=c.fetchone()
                    if row is None:break
                    size+=sum(_size(v) for v in row.values())
                    if len(rows)>=limit or size>MAX_CATALOG_BYTES:raise ConnectorError('resource_limit')
                    rows.append(dict(row))
            return rows
        except Exception as error:raise classify(error) from None

    def check(self):
        if self._query('SELECT 1 AS ok',limit=1)!=[{'ok':1}]:raise ConnectorError('connection_error')

    def schemas(self):
        return self._query("SELECT nspname AS name FROM pg_catalog.pg_namespace WHERE nspname NOT LIKE 'pg_%' AND nspname<>'information_schema' AND has_schema_privilege(oid,'USAGE') ORDER BY nspname COLLATE \"C\" LIMIT 20001")

    def discover(self,*,prefix='',cursor=None,limit=100):
        if type(limit) is not int or not 1<=limit<=500 or type(prefix) is not str or cursor is not None and type(cursor) is not str:
            raise ConnectorError('invalid_configuration')
        rows=self._query("""SELECT n.nspname AS schema,c.relname AS name,
            CASE c.relkind WHEN 'v' THEN 'view' WHEN 'm' THEN 'materialized_view' ELSE 'table' END AS kind,
            c.relkind='p' AS partitioned
            FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=%s AND c.relkind IN ('r','p','v','m') AND c.relname>%s
            AND left(c.relname,length(%s))=%s AND has_schema_privilege(n.oid,'USAGE') AND has_table_privilege(c.oid,'SELECT')
            ORDER BY c.relname COLLATE "C" LIMIT %s""",(self.schema,cursor or '',prefix,prefix,limit+1),limit=limit+1)
        return {'items':rows[:limit],'cursor':rows[limit-1]['name'] if len(rows)>limit else None}

    def _dataset(self,dataset):
        if not isinstance(dataset,dict):raise ConnectorError('invalid_configuration')
        name=dataset.get('name');schema=dataset.get('schema') or self.schema
        quote_identifier(schema);quote_identifier(name)
        if dataset.get('database') not in {None,self.config.database}:raise ConnectorError('invalid_configuration')
        return schema,name

    def metadata(self,dataset):
        schema,name=self._dataset(dataset)
        found=self._query("""SELECT c.oid::bigint AS oid,c.relkind,am.amname AS storage_model,c.reloptions,
            c.reltuples::float8 AS estimated_rows,left(obj_description(c.oid,'pg_class'),16384) AS comment,
            CASE WHEN c.relkind IN ('v','m') THEN left(pg_get_viewdef(c.oid,true),16384) END AS definition,
            CASE WHEN c.relkind='p' THEN pg_get_partkeydef(c.oid) END AS partition_key,
            has_schema_privilege(n.oid,'USAGE') AS schema_usage,has_table_privilege(c.oid,'SELECT') AS readable,
            has_table_privilege(c.oid,'INSERT') AS insertable,has_table_privilege(c.oid,'UPDATE') AS updateable
            FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            LEFT JOIN pg_catalog.pg_am am ON am.oid=c.relam
            WHERE n.nspname=%s AND c.relname=%s AND c.relkind IN ('r','p','v','m') LIMIT 2""",(schema,name),limit=2)
        if not found:raise ConnectorError('schema_drift')
        obj=found[0]
        if not obj['schema_usage'] or not obj['readable']:raise ConnectorError('write_forbidden')
        oid=obj['oid']
        columns=self._query("""SELECT a.attname AS name,a.attnum AS position,
            pg_catalog.format_type(a.atttypid,a.atttypmod) AS native_type,NOT a.attnotnull AS nullable,
            a.attidentity AS identity,a.attgenerated AS generated,d.oid IS NOT NULL AS has_default,
            left(pg_catalog.pg_get_expr(d.adbin,d.adrelid),16384) AS default,
            left(pg_catalog.col_description(a.attrelid,a.attnum),16384) AS comment
            FROM pg_catalog.pg_attribute a LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
            WHERE a.attrelid=%s AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum LIMIT 20001""",(oid,))
        for c in columns:c['universal_type']=map_greenplum_type(c['native_type'],c['nullable'])
        constraints=self._query("""SELECT x.conname AS name,x.contype AS type,x.convalidated AS validated,
            x.condeferrable AS deferrable,x.conindid::bigint AS index_oid,left(pg_get_constraintdef(x.oid,true),16384) AS definition,
            ARRAY(SELECT a.attname FROM unnest(x.conkey) WITH ORDINALITY AS k(num,pos)
                JOIN pg_attribute a ON a.attrelid=x.conrelid AND a.attnum=k.num ORDER BY k.pos) AS columns,
            rn.nspname AS referenced_schema,rc.relname AS referenced_table,
            ARRAY(SELECT a.attname FROM unnest(x.confkey) WITH ORDINALITY AS k(num,pos)
                JOIN pg_attribute a ON a.attrelid=x.confrelid AND a.attnum=k.num ORDER BY k.pos) AS referenced_columns
            FROM pg_catalog.pg_constraint x LEFT JOIN pg_class rc ON rc.oid=x.confrelid
            LEFT JOIN pg_namespace rn ON rn.oid=rc.relnamespace WHERE x.conrelid=%s
            ORDER BY x.conname COLLATE "C" LIMIT 20001""",(oid,))
        # Greenplum foreign keys are declarative metadata, not enforcement proof.
        for c in constraints:c['enforced']=c['type']!='f' and c['validated']
        indexes=self._query("""SELECT i.indexrelid::bigint AS oid,c.relname AS name,i.indisunique AS unique,i.indisprimary AS primary,
            i.indisvalid AS valid,left(pg_get_indexdef(i.indexrelid),16384) AS definition,
            ARRAY(SELECT a.attname FROM unnest(i.indkey) WITH ORDINALITY AS k(num,pos)
                JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=k.num ORDER BY k.pos) AS columns,
            i.indpred IS NULL AS not_partial,i.indexprs IS NULL AS not_expression
            FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid WHERE i.indrelid=%s
            ORDER BY c.relname COLLATE "C" LIMIT 20001""",(oid,))
        distribution=self._query("""SELECT p.policytype,p.numsegments,
            ARRAY(SELECT a.attname FROM unnest(p.distkey) WITH ORDINALITY AS k(num,pos)
                JOIN pg_attribute a ON a.attrelid=p.localoid AND a.attnum=k.num ORDER BY k.pos) AS keys,
            pg_get_table_distributedby(p.localoid) AS definition
            FROM gp_distribution_policy p WHERE p.localoid=%s LIMIT 2""",(oid,),limit=2)
        encodings=self._query("""SELECT a.attname AS column,e.attoptions AS options
            FROM pg_attribute_encoding e JOIN pg_attribute a ON a.attrelid=e.attrelid AND a.attnum=e.attnum
            WHERE e.attrelid=%s ORDER BY e.attnum LIMIT 20001""",(oid,))
        partitions=self._query("""SELECT c.relname AS name,pg_get_expr(c.relpartbound,c.oid,true) AS definition
            FROM pg_inherits i JOIN pg_class c ON c.oid=i.inhrelid WHERE i.inhparent=%s
            ORDER BY c.relname COLLATE "C" LIMIT 20001""",(oid,))
        sequences=self._query("""SELECT c.relname AS name,pg_catalog.format_type(s.seqtypid,NULL) AS native_type,
            s.seqstart::text AS start,s.seqincrement::text AS increment,s.seqmin::text AS minimum,s.seqmax::text AS maximum,
            s.seqcache::text AS cache,s.seqcycle AS cycle FROM pg_sequence s JOIN pg_class c ON c.oid=s.seqrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(c.oid,'USAGE,SELECT') ELSE false END
            ORDER BY c.relname COLLATE "C" LIMIT 20001""",(schema,))
        unique=[{'name':i['name'],'columns':i['columns'],'validated':True,'deferrable':any(c['type'] in {'p','u'} and c['index_oid']==i['oid'] and c['deferrable'] for c in constraints)}
            for i in indexes if i['unique'] and i['valid'] and i['not_partial'] and i['not_expression'] and i['columns']]
        return {'connector_id':self.connector_id,'database':self.config.database,'schema':schema,'name':name,
            'kind':{'v':'view','m':'materialized_view'}.get(obj['relkind'],'table'),
            'engine':obj['storage_model'],'server_version':self.server_version,'columns':columns,'unique_keys':unique,
            'indexes':indexes,'foreign_keys':[c for c in constraints if c['type']=='f'],'checks':[c for c in constraints if c['type']=='c'],
            'native_metadata':{'storage_model':obj['storage_model'],'storage_options':obj['reloptions'],
                'distribution':distribution[0] if distribution else None,'partitions':partitions,
                'partition_key':obj['partition_key'],'column_encodings':encodings,'constraints':constraints,'sequences':sequences,
                'comment':obj['comment'],'definition':obj['definition'],'estimated_rows':{'value':obj['estimated_rows'],'kind':'catalog_estimate'},
                'privileges':{k:obj[k] for k in ('readable','insertable','updateable')}}}

    def _value(self,value,column):
        if value is None:
            if not column['nullable']:raise ConnectorError('conversion_error')
            return None
        t=column['universal_type'];base=column['native_type'].lower().split('(',1)[0]
        if t.kind is K.BOOLEAN:
            if type(value) is not bool:raise ConnectorError('conversion_error')
        elif t.kind is K.INT:
            if isinstance(value,Decimal) and value.is_finite() and value==value.to_integral_value():value=int(value)
            if type(value) is not int or not -2**(t.bits-1)<=value<2**(t.bits-1):raise ConnectorError('conversion_error')
        elif t.kind is K.DECIMAL:
            if t.precision>38 or not 0<=t.scale<=12:raise ConnectorError('unsupported_operation')
            if not isinstance(value,Decimal) or not value.is_finite():raise ConnectorError('conversion_error')
            with localcontext() as context:
                context.prec=100
                if value.quantize(Decimal(1).scaleb(-t.scale))!=value or abs(value)>=Decimal(10)**(t.precision-t.scale):raise ConnectorError('conversion_error')
        elif t.kind is K.FLOAT:
            if type(value) is not float or not math.isfinite(value):raise ConnectorError('conversion_error')
            if t.bits==32:
                try:exact=struct.unpack('!f',struct.pack('!f',value))[0]
                except (OverflowError,struct.error):raise ConnectorError('conversion_error') from None
                if exact!=value:raise ConnectorError('conversion_error')
        elif t.kind is K.STRING:
            if type(value) is not str or '\x00' in value or t.length is not None and len(value)>t.length:raise ConnectorError('conversion_error')
            if base=='character' and len(value)!=t.length:raise ConnectorError('conversion_error')
        elif t.kind is K.BINARY:
            if not isinstance(value,(bytes,memoryview)):raise ConnectorError('conversion_error')
            value=bytes(value)
        elif t.kind is K.DATE:
            if type(value) is not date:raise ConnectorError('conversion_error')
        elif t.kind in {K.TIME,K.TIMESTAMP,K.TIMESTAMPTZ}:
            if not isinstance(value,time if t.kind is K.TIME else datetime) or value.microsecond%(10**(6-(t.precision or 0))):raise ConnectorError('conversion_error')
            if t.kind is K.TIMESTAMPTZ:
                if value.tzinfo is None:raise ConnectorError('conversion_error')
                value=value.astimezone(timezone.utc)
            elif value.tzinfo is not None:raise ConnectorError('conversion_error')
        elif t.kind is K.UUID:
            if not isinstance(value,UUID):raise ConnectorError('conversion_error')
        elif t.kind is K.JSON:
            if type(value) is not str:raise ConnectorError('conversion_error')
            try:json.loads(value,parse_float=Decimal,parse_constant=lambda _:(_ for _ in ()).throw(ValueError()))
            except (TypeError,ValueError):raise ConnectorError('conversion_error') from None
        else:raise ConnectorError('unsupported_operation')
        if _size(value)>MAX_CELL:raise ConnectorError('resource_limit')
        return value

    def read_batches(self,dataset,fields,*,batch_rows=10000):
        if type(batch_rows) is not int or not 1<=batch_rows<=10000:raise ConnectorError('resource_limit')
        schema,name=self._dataset(dataset);metadata=self.metadata(dataset);columns={c['name']:c for c in metadata['columns']}
        if not fields or len(fields)>128 or len(set(fields))!=len(fields) or not set(fields)<=columns.keys():raise ConnectorError('schema_drift')
        from .registry import registry
        registry.get(self.connector_id).capability(Capability.READ,Operation(system_version=self.server_version,dataset_kind=metadata['kind'])).require()
        # Guard variable cells on the server before libpq can materialize them.
        parts=[];overs=[]
        for f in fields:
            q=quote_identifier(f);t=columns[f]['universal_type']
            if t.kind is K.UNSUPPORTED or t.kind in {K.ARRAY,K.STRUCT}:raise ConnectorError('unsupported_operation')
            length='octet_length('+q+(')' if t.kind is K.BINARY else '::text)')
            overs.append('COALESCE('+length+'>'+str(MAX_CELL)+',false)')
            expr=q+'::text' if t.kind is K.JSON else q
            parts.append('CASE WHEN '+length+'<='+str(MAX_CELL)+' THEN '+expr+' ELSE NULL END')
        query='SELECT '+','.join(parts)+',('+ ' OR '.join(overs)+') FROM '+quote_identifier(schema)+'.'+quote_identifier(name)
        rows=[];size=0
        try:
            with self.connection.cursor(name='dfm_read_'+uuid4().hex) as cursor:
                self._cursor=cursor;cursor.execute(query)
                while True:
                    self._check();row=cursor.fetchone()
                    if row is None:break
                    if row[-1]:raise ConnectorError('resource_limit')
                    checked=tuple(self._value(v,columns[f]) for f,v in zip(fields,row[:-1]));cost=sum(map(_size,checked))
                    if rows and (len(rows)>=batch_rows or size+cost>MAX_BATCH_BYTES):yield rows;rows=[];size=0
                    rows.append(checked);size+=cost
                if rows:yield rows
        except Exception as error:raise classify(error) from None
        finally:
            self._cursor=None
            if self._write is None:
                try:self.connection.rollback()
                except Exception:pass

    def read_plan(self,query,parameters,attrs,*,batch_rows=10000):
        """Private worker boundary for immutable trusted-AST compiled fragments.

        There is no API accepting this SQL. The planner supplies only the
        compiler's exact C-collation profile and server-owned typed attributes.
        """
        if (type(query) is not str or not query.startswith('WITH ') or len(query.encode())>2*1024**2
                or type(parameters) is not dict or not attrs or len(attrs)>128
                or type(batch_rows) is not int or not 1<=batch_rows<=10000):raise ConnectorError('unsupported_operation')
        from dataflow_manager.pipelines.compiler import _alias
        columns=[{'name':a['name'],'native_type':a['data_type'],'nullable':a['nullable'],
            'universal_type':map_greenplum_type(a['data_type'],a['nullable'])} for a in attrs]
        if any(c['universal_type'].kind in {K.UNSUPPORTED,K.ARRAY,K.STRUCT} for c in columns):raise ConnectorError('unsupported_operation')
        expressions=[];over=[]
        for a,c in zip(attrs,columns):
            q=quote_identifier(_alias(a['id']));length='octet_length('+q+'::text)'
            expressions.append('CASE WHEN '+length+'<='+str(MAX_CELL)+' THEN '+q+' ELSE NULL END AS '+q)
            over.append('COALESCE('+length+'>'+str(MAX_CELL)+',false)')
        wrapped='WITH dfm_result AS ('+query+') SELECT '+','.join(expressions)+',('+' OR '.join(over)+') FROM dfm_result'
        tail=query.rsplit('\nSELECT * FROM ',1)[-1]
        # Only the compiler emits this terminal ORDER BY grammar. Preserve it
        # outside the size-guard projection rather than rely on CTE row order.
        if ' ORDER BY ' in tail:
            order=tail.split(' ORDER BY ',1)[1]
            if not re.fullmatch(r'"a_[0-9a-f]{20}" (?:ASC|DESC) NULLS (?:FIRST|LAST)(?:, "a_[0-9a-f]{20}" (?:ASC|DESC) NULLS (?:FIRST|LAST))*',order):raise ConnectorError('unsupported_operation')
            wrapped+=' ORDER BY '+order
        rows=[];size=0
        try:
            with self.connection.cursor(name='dfm_plan_'+uuid4().hex) as cursor:
                self._cursor=cursor;cursor.execute(wrapped,parameters)
                while True:
                    self._check();row=cursor.fetchone()
                    if row is None:break
                    if row[-1]:raise ConnectorError('resource_limit')
                    checked=tuple(self._value(v,c) for v,c in zip(row[:-1],columns));cost=sum(map(_size,checked))
                    if rows and (len(rows)>=batch_rows or size+cost>MAX_BATCH_BYTES):yield rows;rows=[];size=0
                    rows.append(checked);size+=cost
                if rows:yield rows
        except Exception as error:raise classify(error) from None
        finally:
            self._cursor=None
            try:self.connection.rollback()
            except Exception:pass

    def begin_write(self,dataset,fields,operation:Operation,*,conflict_keys=(),update_columns=()):
        if self._write is not None or not operation.write_granted or not operation.confirmed:raise ConnectorError('write_forbidden')
        if operation.mode not in {'append','upsert'}:raise ConnectorError('unsupported_operation')
        schema,name=self._dataset(dataset);self.connection.rollback()
        actual=self.metadata(dataset);columns={c['name']:c for c in actual['columns']}
        if actual['kind']!='table' or actual['engine'] not in {'heap','ao_row','ao_column'}:raise ConnectorError('unsupported_operation')
        if not fields or len(fields)>128 or len(set(fields))!=len(fields) or not set(fields)<=columns.keys():raise ConnectorError('schema_drift')
        if any(columns[f]['identity'] or columns[f]['generated'] for f in fields):raise ConnectorError('unsupported_operation')
        privileges=actual['native_metadata']['privileges']
        if not privileges['insertable'] or operation.mode=='upsert' and not privileges['updateable']:raise ConnectorError('write_forbidden')
        keys=tuple(conflict_keys);updates=tuple(update_columns)
        if operation.mode=='upsert':
            if actual['engine']!='heap' or not keys or not set(keys)<=set(fields):raise ConnectorError('unsupported_operation')
            candidates=[k for k in actual['unique_keys'] if tuple(k['columns'])==keys and k['validated'] and not k['deferrable']]
            dist=actual['native_metadata']['distribution']
            if not candidates or not dist or dist['policytype']!='p' or not set(dist['keys'])<=set(keys):raise ConnectorError('unsupported_operation')
            if any(columns[f]['nullable'] or columns[f]['universal_type'].kind not in {K.INT,K.DECIMAL,K.DATE} for f in keys):raise ConnectorError('unsupported_operation')
            updates=updates or tuple(f for f in fields if f not in keys)
            if not updates or len(set(updates))!=len(updates) or not set(updates)<=set(fields)-set(keys) or set(updates)&set(dist['keys']):raise ConnectorError('unsupported_operation')
        from .registry import registry
        op=replace(operation,system_version=self.server_version,dataset_kind='table',engine=actual['engine'],
            privileges=frozenset(operation.privileges|({'validated_unique_key'} if keys else set())))
        registry.get(self.connector_id).capability(Capability.UPSERT if keys else Capability.APPEND,op).require()
        try:
            # Strong lock serializes all native writers; no unsupported ON
            # CONFLICT assumption or automatic write retries are involved.
            self._query('LOCK TABLE '+quote_identifier(schema)+'.'+quote_identifier(name)+' IN '+('SHARE ROW EXCLUSIVE MODE NOWAIT' if operation.mode=='upsert' else 'ROW EXCLUSIVE MODE'),limit=0)
            if self.metadata(dataset)!=actual:raise ConnectorError('schema_drift')
            self._write={'schema':schema,'name':name,'fields':tuple(fields),'columns':columns,'mode':operation.mode,
                'keys':keys,'updates':updates,'seen':set()};self._commit_started=False
        except Exception as error:
            self.rollback();raise classify(error) from None

    def write_batch(self,rows):
        self._check();w=self._write
        if w is None:raise ConnectorError('write_forbidden')
        if not rows:return 0
        if len(rows)>10000:raise ConnectorError('resource_limit')
        checked=[];size=0
        for row in rows:
            if len(row)!=len(w['fields']):raise ConnectorError('conversion_error')
            values=tuple(self._value(v,w['columns'][f]) for f,v in zip(w['fields'],row));size+=sum(map(_size,values))
            if size>MAX_BATCH_BYTES:raise ConnectorError('resource_limit')
            if w['mode']=='upsert':
                key=tuple(values[w['fields'].index(f)] for f in w['keys'])
                if key in w['seen']:raise ConnectorError('duplicate_target_keys')
                if len(w['seen'])>=100000:raise ConnectorError('resource_limit')
                w['seen'].add(key)
            checked.append(values)
        target=sql.Identifier(w['schema'],w['name']);fields=sql.SQL(',').join(map(sql.Identifier,w['fields']))
        try:
            with self.connection.cursor() as cursor:
                self._cursor=cursor
                if w['mode']=='append':
                    with cursor.copy(sql.SQL('COPY {} ({}) FROM STDIN').format(target,fields)) as copy:
                        for row in checked:self._check();copy.write_row(row)
                    count=cursor.rowcount
                else:
                    count=0
                    update=sql.SQL('UPDATE {} SET {} WHERE {}').format(target,
                        sql.SQL(',').join(sql.SQL('{}=%s').format(sql.Identifier(f)) for f in w['updates']),
                        sql.SQL(' AND ').join(sql.SQL('{}=%s').format(sql.Identifier(f)) for f in w['keys']))
                    insert=sql.SQL('INSERT INTO {} ({}) VALUES ({})').format(target,fields,sql.SQL(',').join(sql.Placeholder() for _ in w['fields']))
                    for row in checked:
                        self._check();values=dict(zip(w['fields'],row))
                        cursor.execute(update,tuple(values[f] for f in (*w['updates'],*w['keys'])),prepare=False)
                        if cursor.rowcount>1:raise ConnectorError('duplicate_target_keys')
                        if cursor.rowcount==0:cursor.execute(insert,row,prepare=False)
                        count+=1
            self._cursor=None;return count if type(count) is int and count>=0 else None
        except Exception as error:
            if self._cancelled:raise ConnectorError('cancelled') from None
            raise classify(error) from None
        finally:self._cursor=None

    def commit(self):
        if self._write is None:raise ConnectorError('write_forbidden')
        self._commit_started=True
        try:self.connection.commit();self._write=None;self._commit_started=False
        except Exception:raise ConnectorError('unknown_write_result') from None

    def rollback(self):
        if self._commit_started:return False
        try:
            if self.connection is not None:self.connection.rollback()
            self._write=None;return True
        except Exception:return False

    def cancel(self):
        if self.connection is None or self._commit_started:return
        self._cancelled=True
        try:self.connection.cancel_safe(timeout=1)
        except Exception:pass

    def cancel_safe(self,timeout=1):self.cancel()

    def close(self):
        if self.connection is not None:
            try:self.connection.close()
            except Exception:pass
            self.connection=None

    def __enter__(self):return self
    def __exit__(self,*_):self.close()
