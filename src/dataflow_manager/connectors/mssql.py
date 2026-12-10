"""Pinned SQL Server TDS adapter with explicit per-Target transactions.

python-tds is isolated through copied function globals, not process-wide patches.
Only the supplied socket may connect; TDS routing and retry are fail-closed.
"""
from datetime import date, datetime, time
from contextlib import contextmanager
from decimal import Decimal,localcontext,InvalidOperation
from importlib.metadata import version
from ipaddress import ip_address
from pathlib import Path
from types import FunctionType, MethodType, SimpleNamespace
import builtins
import math
import socket
import ssl
import struct
import threading
from uuid import UUID
from .datasets import TypeKind as K
from .mssql_types import map_mssql_type
from .network import pinned_destination
from .sdk import Capability, ConnectorError, Operation


def quote_identifier(value):
    if type(value) is not str or not value or len(value)>128 or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ConnectorError('invalid_configuration')
    return '['+value.replace(']',']]')+']'


def projection(database, schema, table, columns):
    if not 1<=len(columns)<=128 or len(set(columns))!=len(columns):raise ConnectorError('invalid_configuration')
    return 'SELECT '+', '.join(map(quote_identifier,columns))+' FROM '+'.'.join(map(quote_identifier,(database,schema,table)))


def _catalog_text(expression,name):
    """Only fixed internal catalog expressions call this SQL-side bound."""
    return ('CASE WHEN DATALENGTH('+expression+')<=65536 THEN '+expression+' ELSE NULL END AS '+quote_identifier(name)+
        ', CASE WHEN DATALENGTH('+expression+')>65536 THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END AS '+quote_identifier(name+'_limited'))


def _function(original, namespace):
    copy=FunctionType(original.__code__,namespace,original.__name__,original.__defaults__,original.__closure__)
    copy.__kwdefaults__=original.__kwdefaults__
    return copy


def _strict_host(cert, name):
    """SAN required; never accept a matching CN over a conflicting SAN."""
    from cryptography import x509
    try:
        san=cert.to_cryptography().extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        host=name.decode('ascii')
        try:address=ip_address(host)
        except ValueError:
            # Exact DNS SANs only in this bounded profile; no ambiguous wildcard.
            return any(n.lower()==host.lower() for n in san.get_values_for_type(x509.DNSName))
        return address in san.get_values_for_type(x509.IPAddress)
    except (AttributeError,ValueError,UnicodeError,ssl.CertificateError,x509.ExtensionNotFound):return False


def _connect(driver, *, host, port, database, auth, ca_file, transport):
    """Private copies preserve upstream protocol while prohibiting new sockets."""
    import OpenSSL.SSL
    tls_globals=dict(driver.tls.__dict__);tls_globals['validate_host']=_strict_host
    def context(cafile):
        ctx=OpenSSL.SSL.Context(OpenSSL.SSL.TLS_CLIENT_METHOD)
        ctx.set_min_proto_version(OpenSSL.SSL.TLS1_2_VERSION)
        ctx.set_verify(OpenSSL.SSL.VERIFY_PEER,lambda _,__,___,____,valid:valid==1)
        ctx.load_verify_locations(cafile=cafile)
        return ctx
    tls_globals['create_context']=context
    establish=_function(driver.tls.establish_channel,tls_globals)
    def establish_checked(session):
        try:return establish(session)
        except ConnectorError:raise
        except Exception:raise ConnectorError('tls_error') from None
    tls_globals['establish_channel']=establish_checked
    safe_tls=SimpleNamespace(**tls_globals)
    from pytds.tds_session import _TdsSession
    process=_function(_TdsSession.process_prelogin,{**_TdsSession.process_prelogin.__globals__,'tls':safe_tls})
    private_builtins=dict(builtins.__dict__)
    def private_import(name,globals=None,locals=None,fromlist=(),level=0):
        # parse_prelogin imports TLS locally; route just that relative import
        # into the private namespace, without touching sys.modules/builtins.
        if name=='' and level==1 and 'tls' in fromlist and (globals or {}).get('__package__')=='pytds':
            return SimpleNamespace(tls=safe_tls)
        return builtins.__import__(name,globals,locals,fromlist,level)
    private_builtins['__import__']=private_import
    parse=_function(_TdsSession.parse_prelogin,{**_TdsSession.parse_prelogin.__globals__,'__builtins__':private_builtins})
    def prelogin(session,login):
        process(session,login)
        if login.server_enc_flag not in (driver.PreLoginEnc.ENCRYPT_ON,driver.PreLoginEnc.ENCRYPT_REQ):
            raise ConnectorError('tls_error')
        if not isinstance(session.conn.sock,driver.tls.EncryptedSocket):raise ConnectorError('tls_error')
    wire_lock=threading.Lock()
    class TdsSocket(driver._TdsSocket):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs)
            self._main_session.process_prelogin=MethodType(prelogin,self._main_session)
            self._main_session.parse_prelogin=MethodType(parse,self._main_session)
            original_querying=self._main_session.querying_context
            @contextmanager
            def querying(packet_type):
                # ATTENTION must never interleave a partially encoded RPC.
                with wire_lock:
                    with original_querying(packet_type):yield
            self._main_session.querying_context=querying
    namespace={**driver.__dict__,'_TdsSocket':TdsSocket}
    physical=_function(driver._connect,namespace)
    def only_supplied(*args,**kwargs):
        if kwargs.get('sock') is None or kwargs.get('host')!=host or kwargs.get('port')!=port:
            raise ConnectorError('network_policy_denied')
        return physical(*args,**kwargs)
    namespace['_connect']=only_supplied
    utils=SimpleNamespace(**driver.utils.__dict__)
    utils.exponential_backoff=lambda *,work,first_attempt_time_sec,**_:work(first_attempt_time_sec)
    login=_function(driver.connect,{**driver.__dict__,'_connect':only_supplied,'tls':safe_tls,'utils':utils})
    connection=login(dsn=host,port=port,database=database,user=auth.username.get_secret_value(),password=auth.password.get_secret_value(),
        sock=transport,cafile=str(ca_file),validate_host=True,enc_login_only=False,autocommit=False,timeout=30,login_timeout=3,
        pooling=False,use_mars=False,use_sso=False,disable_connect_retry=True,bytes_to_unicode=True,appname='DataFlow Manager')
    connection._dfm_wire_lock=wire_lock
    return connection


class SQLServerConnector:
    connector_id='mssql'
    quote_identifier=staticmethod(quote_identifier)

    def __init__(self,config,auth,*,policy,ca_file):
        self.config=config;self.connection=None;self.cursor=None;self._writing=False;self._committing=False
        self._transport=None;self._cancelled=False
        self._seen=set();self._fields=();self._columns={};self._keys=();self._updates=()
        try:destination=pinned_destination(policy,config.host,config.port)
        except Exception:raise ConnectorError('network_policy_denied') from None
        ca=Path(ca_file)
        if not ca.is_absolute() or not ca.is_file():raise ConnectorError('tls_error')
        try:
            if version('python-tds')!='1.17.1':raise ConnectorError('driver_unavailable')
            import pytds
        except ImportError:raise ConnectorError('driver_unavailable') from None
        self.driver=pytds;transport=None
        try:
            family=socket.AF_INET6 if ip_address(destination.hostaddr).version==6 else socket.AF_INET
            transport=socket.socket(family,socket.SOCK_STREAM);transport.settimeout(3)
            self._transport=transport
            transport.connect((destination.hostaddr,destination.port))
            self.connection=_connect(pytds,host=config.host,port=config.port,database=config.database,auth=auth,ca_file=ca,transport=transport)
            row=self._rows("SELECT CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(128)) AS version")[0]
            self.server_version=row['version']
        except Exception as exc:
            if transport is not None:transport.close()
            if self.connection is not None:
                try:self.connection.close()
                except Exception:pass
            raise self.classify(exc) from None

    def classify(self,error):
        if isinstance(error,ConnectorError):return error
        code=getattr(error,'msg_no',None)
        if code in {18456,18452,18486,18487,18488,4060}:return ConnectorError('authentication_error')
        if code==1205:return ConnectorError('deadlock')
        if code in {2601,2627,547,515,2628,8152,8115}:return ConnectorError('constraint_error')
        if isinstance(error,(TimeoutError,socket.timeout)):return ConnectorError('timeout')
        return ConnectorError('connection_error')

    def _rows(self,query,parameters=(),*,limit=20000):
        if type(limit) is not int or not 1<=limit<=20000:raise ConnectorError('resource_limit')
        cursor=self.connection.cursor();self.cursor=cursor
        try:
            cursor.execute(query,parameters)
            names=[d[0] for d in cursor.description]
            result=[];size=0
            while True:
                # Catalog variable-width values are bounded in SQL first;
                # fetch one row so the budget precedes list accumulation.
                rows=cursor.fetchmany(1)
                if self._cancelled:raise ConnectorError('cancelled')
                if not rows:return result
                for row in rows:
                    count=sum(len(v.encode('utf-8')) if isinstance(v,str) else len(v) if isinstance(v,bytes) else 32 for v in row)
                    if len(result)>=limit or size+count>4*1024**2:raise ConnectorError('resource_limit')
                    size+=count;result.append(dict(zip(names,row)))
        except Exception as exc:raise self.classify(exc) from None
        finally:
            cursor.close();self.cursor=None

    def check(self):
        if self._rows('SELECT CAST(1 AS int) AS ok')!=[{'ok':1}]:raise ConnectorError('connection_error')

    def databases(self):
        return self._rows('SELECT name FROM sys.databases WHERE HAS_DBACCESS(name)=1 ORDER BY name')

    def schemas(self):return self._rows('SELECT name FROM sys.schemas ORDER BY name')

    def discover(self,*,prefix='',cursor=None,limit=100):
        if type(limit) is not int or not 1<=limit<=500 or cursor is not None and type(cursor) is not str:
            raise ConnectorError('invalid_configuration')
        owner=prefix or self.config.schema_name
        rows=self._rows('''SELECT DB_NAME() AS [database],s.name AS [schema],o.name,
            CASE o.type WHEN 'V' THEN 'view' ELSE 'table' END AS kind
            FROM sys.objects o JOIN sys.schemas s ON s.schema_id=o.schema_id
            WHERE o.type IN ('U','V') AND o.is_ms_shipped=0 AND s.name=%s AND o.name>%s
            ORDER BY o.name OFFSET 0 ROWS FETCH NEXT %s ROWS ONLY''',(owner,cursor or '',limit+1),limit=501)
        return {'items':rows[:limit],'cursor':rows[limit-1]['name'] if len(rows)>limit else None}

    def _dataset(self,dataset):
        if not isinstance(dataset,dict) or not dataset.get('name'):raise ConnectorError('invalid_configuration')
        database=dataset.get('database',self.config.database);owner=dataset.get('schema',self.config.schema_name);name=dataset['name']
        if database!=self.config.database:raise ConnectorError('unsupported_operation')
        for value in (database,owner,name):quote_identifier(value)
        return database,owner,name

    def metadata(self,dataset):
        database,owner,name=self._dataset(dataset)
        objects=self._rows('''SELECT o.object_id,o.type,o.modify_date,'''+_catalog_text('OBJECT_DEFINITION(o.object_id)','definition')+''',
            tab.is_memory_optimized,tab.temporal_type,tab.is_external,
            '''+_catalog_text('CONVERT(nvarchar(max),ep.value)','comment')+'''
            FROM sys.objects o JOIN sys.schemas s ON o.schema_id=s.schema_id
            LEFT JOIN sys.tables tab ON tab.object_id=o.object_id
            LEFT JOIN sys.extended_properties ep ON ep.major_id=o.object_id AND ep.minor_id=0 AND ep.name='MS_Description'
            WHERE s.name=%s AND o.name=%s AND o.type IN ('U','V')''',(owner,name))
        if len(objects)!=1:raise ConnectorError('schema_drift')
        oid=objects[0]['object_id'];kind='view' if objects[0]['type']=='V' else 'table'
        rows=self._rows('''SELECT c.name,c.column_id AS position,t.name AS native_type,c.max_length,c.precision,c.scale,
            c.is_nullable,c.is_identity,c.is_computed,c.generated_always_type,
            CASE WHEN c.default_object_id<>0 THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END AS has_default_native,
            '''+_catalog_text('dc.definition','default_definition')+''',
            '''+_catalog_text('cc.definition','computed_definition')+''',c.collation_name,
            '''+_catalog_text('CONVERT(nvarchar(max),ep.value)','comment')+''',
            t.is_user_defined
            FROM sys.columns c JOIN sys.types t ON c.user_type_id=t.user_type_id
            LEFT JOIN sys.default_constraints dc ON dc.object_id=c.default_object_id
            LEFT JOIN sys.computed_columns cc ON cc.object_id=c.object_id AND cc.column_id=c.column_id
            LEFT JOIN sys.extended_properties ep ON ep.major_id=c.object_id AND ep.minor_id=c.column_id AND ep.name='MS_Description'
            WHERE c.object_id=%s ORDER BY c.column_id''',(oid,))
        columns=[]
        for c in rows:
            native=c['native_type'];length=c['max_length']
            if native in ('nchar','nvarchar') and length>0:length//=2
            dtype=map_mssql_type(native,bool(c['is_nullable']),precision=c['precision'],scale=c['scale'],length=length)
            if c['is_user_defined']:
                from .datasets import DataType
                dtype=DataType(K.UNSUPPORTED,native,nullable=bool(c['is_nullable']))
            columns.append({**c,'universal_type':dtype,'nullable':bool(c['is_nullable']),'has_default':bool(c['has_default_native']),
                'identity':'always' if c['is_identity'] else '',
                'generated':'stored' if c['is_computed'] or c['generated_always_type'] or native in ('timestamp','rowversion') else ''})
        indexes=self._rows('''SELECT i.name,i.index_id,i.is_unique,i.is_primary_key,i.is_disabled,i.has_filter,
            '''+_catalog_text('i.filter_definition','filter_definition')+''',i.type_desc,c.name AS column_name,ic.key_ordinal,ic.is_included_column
            FROM sys.indexes i JOIN sys.index_columns ic ON i.object_id=ic.object_id AND i.index_id=ic.index_id
            JOIN sys.columns c ON ic.object_id=c.object_id AND ic.column_id=c.column_id
            WHERE i.object_id=%s ORDER BY i.index_id,ic.key_ordinal,ic.index_column_id''',(oid,))
        keys=[]
        for number in sorted({i['index_id'] for i in indexes}):
            group=[i for i in indexes if i['index_id']==number];first=group[0]
            if first['is_unique']:
                names=[i['column_name'] for i in group if i['key_ordinal']>0 and not i['is_included_column']]
                keys.append({'name':first['name'],'columns':names,'validated':not bool(first['is_disabled'] or first['has_filter']),
                    'deferrable':False,'primary':bool(first['is_primary_key'])})
        foreign=self._rows('''SELECT fk.name,pc.name AS column_name,rs.name AS referenced_schema,rt.name AS referenced_table,
            rc.name AS referenced_column,fkc.constraint_column_id AS ordinal,fk.is_disabled,fk.is_not_trusted,
            fk.delete_referential_action_desc,fk.update_referential_action_desc
            FROM sys.foreign_keys fk JOIN sys.foreign_key_columns fkc ON fk.object_id=fkc.constraint_object_id
            JOIN sys.columns pc ON pc.object_id=fkc.parent_object_id AND pc.column_id=fkc.parent_column_id
            JOIN sys.tables rt ON rt.object_id=fkc.referenced_object_id JOIN sys.schemas rs ON rs.schema_id=rt.schema_id
            JOIN sys.columns rc ON rc.object_id=fkc.referenced_object_id AND rc.column_id=fkc.referenced_column_id
            WHERE fk.parent_object_id=%s ORDER BY fk.name,fkc.constraint_column_id''',(oid,))
        checks=self._rows('SELECT name,'+_catalog_text('definition','definition')+',is_disabled,is_not_trusted FROM sys.check_constraints WHERE parent_object_id=%s ORDER BY name',(oid,))
        qualified=quote_identifier(owner)+'.'+quote_identifier(name)
        permissions=self._rows("SELECT HAS_PERMS_BY_NAME(%s,'OBJECT','SELECT') AS can_read,HAS_PERMS_BY_NAME(%s,'OBJECT','INSERT') AS can_insert,HAS_PERMS_BY_NAME(%s,'OBJECT','UPDATE') AS can_update",(qualified,qualified,qualified))[0]
        native={'object_id':oid,'definition':objects[0]['definition'],'definition_limited':objects[0]['definition_limited'],
            'comment':objects[0]['comment'],'comment_limited':objects[0]['comment_limited'],
            'column_details':[{k:c[k] for k in ('name','default_definition','default_definition_limited','computed_definition',
                'computed_definition_limited','comment','comment_limited','collation_name')} for c in columns],
            'indexes':indexes,'foreign_keys':foreign,'checks':checks,'completeness':'visible_only',
            'triggers':self._rows('SELECT name,is_disabled,is_instead_of_trigger FROM sys.triggers WHERE parent_id=%s ORDER BY name',(oid,)),
            'sequences':self._rows('''SELECT s.name AS [schema],q.name,TYPE_NAME(q.user_type_id) AS native_type,
                CAST(q.start_value AS nvarchar(100)) AS start_value,CAST(q.increment AS nvarchar(100)) AS increment
                FROM sys.sequences q JOIN sys.schemas s ON q.schema_id=s.schema_id WHERE s.name=%s ORDER BY q.name''',(owner,))}
        engine=('memory_optimized' if objects[0]['is_memory_optimized'] else 'temporal' if objects[0]['temporal_type'] else 'external' if objects[0]['is_external'] else
            'columnstore' if any('COLUMNSTORE' in i['type_desc'] for i in indexes) else 'rowstore')
        return {'connector_id':'mssql','server_version':self.server_version,'database':database,'schema':owner,'name':name,'kind':kind,
            'engine':engine,'columns':columns,'unique_keys':keys,'indexes':indexes,'foreign_keys':foreign,'checks':checks,
            'native_metadata':native,'privileges':[label for key,label in (('can_read','select'),('can_insert','insert'),('can_update','update')) if permissions[key]]}

    def _read_types(self,columns):
        for c in columns:
            t=c['universal_type']
            if t.kind is K.UNSUPPORTED or t.kind in (K.TIME,K.TIMESTAMP,K.TIMESTAMPTZ) and (t.precision or 0)>6:
                raise ConnectorError('unsupported_operation')
            if c['native_type'] in ('datetime',):raise ConnectorError('unsupported_operation')

    def read_batches(self,dataset,fields,*,batch_rows=10000):
        from .registry import registry
        if type(batch_rows) is not int or not 1<=batch_rows<=10000:raise ConnectorError('resource_limit')
        metadata=self.metadata(dataset);columns={c['name']:c for c in metadata['columns']}
        registry.get('mssql').capability(Capability.BATCH_READ,Operation(system_version=self.server_version,dataset_kind=metadata['kind'],engine=metadata['engine'],privileges=frozenset(metadata['privileges']))).require()
        if not fields or len(set(fields))!=len(fields) or not set(fields)<=columns.keys():raise ConnectorError('schema_drift')
        if 'select' not in metadata['privileges']:raise ConnectorError('write_forbidden')
        self._read_types([columns[n] for n in fields])
        qualified='.'.join(map(quote_identifier,self._dataset(dataset)))
        bounded_names=[n for n in fields if columns[n]['universal_type'].kind in (K.STRING,K.BINARY)]
        guard=(' + '.join('COALESCE(CAST(DATALENGTH('+quote_identifier(n)+') AS bigint),0)' for n in bounded_names)+' > 1048576') if bounded_names else '1=0'
        expression=[]
        for n in fields:
            q=quote_identifier(n)
            expression.append('CASE WHEN '+guard+' THEN NULL ELSE '+q+' END' if n in bounded_names else q)
        query='SELECT '+', '.join(expression)+', CASE WHEN '+guard+' THEN 1 ELSE 0 END AS [_dfm_oversize] FROM '+qualified
        cursor=self.connection.cursor();self.cursor=cursor
        try:
            cursor.execute(query)
            while True:
                if self._cancelled:raise ConnectorError('cancelled')
                # LOBs are bounded in SQL before transport. Keep a single native
                # row per fetch when variable-size fields can reach that bound.
                # Bound native Decimal/datetime objects before materializing a
                # wide fixed-width result; the outer worker limit comes later.
                fixed_rows=max(1,min(batch_rows,(8*1024**2)//(256*max(1,len(fields)))))
                rows=cursor.fetchmany(1 if bounded_names else fixed_rows)
                if not rows:break
                if any(row[-1] for row in rows):raise ConnectorError('resource_limit')
                yield [tuple(row[:-1]) for row in rows]
        except Exception as exc:raise self.classify(exc) from None
        finally:cursor.close();self.cursor=None

    def begin_write(self,dataset,fields,operation,conflict_keys=(),update_columns=()):
        from .registry import registry
        if self._cancelled:raise ConnectorError('cancelled')
        if self._writing or self._committing:raise ConnectorError('unsupported_operation')
        metadata=self.metadata(dataset);self._columns={c['name']:c for c in metadata['columns']}
        op=Operation(system_version=self.server_version,dataset_kind=metadata['kind'],engine=metadata['engine'],
            mode=operation.mode,privileges=frozenset(metadata['privileges'])|({'validated_unique_key'} if conflict_keys else set()),
            write_granted=operation.write_granted,confirmed=operation.confirmed)
        registry.get('mssql').capability(Capability.UPSERT if operation.mode=='upsert' else Capability.APPEND,op).require()
        if metadata['kind']!='table' or metadata['engine']!='rowstore' or operation.mode not in ('append','upsert') or not fields or len(fields)>128 or len(set(fields))!=len(fields):raise ConnectorError('unsupported_operation')
        if not set(fields)<=self._columns.keys():raise ConnectorError('schema_drift')
        for name in fields:
            c=self._columns[name]
            if c['generated'] or c['identity']:raise ConnectorError('write_forbidden')
        self._read_types([self._columns[n] for n in fields])
        self._keys=tuple(conflict_keys);self._updates=tuple(update_columns)
        self._unknown_counts=any(not t['is_disabled'] for t in metadata['native_metadata']['triggers'])
        if operation.mode=='upsert':
            if 'update' not in metadata['privileges'] or not self._keys or len(set(self._keys))!=len(self._keys) or not set(self._keys)<=set(fields):raise ConnectorError('write_forbidden')
            if not any(k['validated'] and not k['deferrable'] and len(k['columns'])==len(self._keys) and set(k['columns'])==set(self._keys) for k in metadata['unique_keys']):raise ConnectorError('unsupported_operation')
            if any(self._columns[n]['nullable'] for n in self._keys):raise ConnectorError('unsupported_operation')
            # SQL Server collations and trailing-space comparison are not
            # Python equality. Until an equivalent key normalizer is proven,
            # only exact numeric/date keys are admitted for Upsert.
            if any(self._columns[n]['universal_type'].kind not in {K.INT,K.UINT,K.DECIMAL,K.DATE} for n in self._keys):raise ConnectorError('unsupported_operation')
            if not self._updates:self._updates=tuple(n for n in fields if n not in self._keys)
            if not self._updates or not set(self._updates)<=set(fields)-set(self._keys):raise ConnectorError('unsupported_operation')
        elif conflict_keys or update_columns:raise ConnectorError('invalid_configuration')
        self._fields=tuple(fields);self._qualified='.'.join(map(quote_identifier,self._dataset(dataset)));self._mode=operation.mode
        self._seen=set();self._seen_bytes=0;self._rows_written=0
        try:
            self.connection.rollback()
            cursor=self.connection.cursor()
            try:cursor.execute('SET XACT_ABORT ON; SET TRANSACTION ISOLATION LEVEL SERIALIZABLE')
            finally:cursor.close()
            self._writing=True
        except Exception as exc:raise self.classify(exc) from None

    def _value(self,value,column):
        t=column['universal_type']
        if value is None:
            if not column['nullable']:raise ConnectorError('conversion_error')
            return None
        if isinstance(value,(str,bytes)) and len(value)>1048576:raise ConnectorError('resource_limit')
        if t.kind in (K.INT,K.UINT):
            if isinstance(value,bool) or not isinstance(value,(int,Decimal)) or Decimal(value)!=Decimal(value).to_integral_value():raise ConnectorError('conversion_error')
            value=int(value);low=0 if t.kind is K.UINT else -(2**(t.bits-1));high=2**t.bits if t.kind is K.UINT else 2**(t.bits-1)
            if not low<=value<high:raise ConnectorError('conversion_error')
        elif t.kind is K.DECIMAL:
            if isinstance(value,float) or not isinstance(value,(int,Decimal)):raise ConnectorError('conversion_error')
            value=Decimal(value)
            try:
                with localcontext() as context:
                    context.prec=100
                    if not value.is_finite() or value.quantize(Decimal(1).scaleb(-t.scale))!=value or abs(value)>=Decimal(10)**(t.precision-t.scale):raise ConnectorError('conversion_error')
                    value=value.quantize(Decimal(1).scaleb(-t.scale))
            except InvalidOperation:raise ConnectorError('conversion_error') from None
        elif t.kind is K.STRING:
            if not isinstance(value,str):raise ConnectorError('conversion_error')
            if t.length is not None and len(value.encode('utf-16-le'))//2>t.length:raise ConnectorError('conversion_error')
            if column['native_type'] in ('char','nchar') and t.length is not None and len(value.encode('utf-16-le'))//2!=t.length:raise ConnectorError('conversion_error')
            if column['native_type'] in ('char','varchar','text') and not value.isascii():raise ConnectorError('conversion_error')
        elif t.kind is K.BINARY:
            if not isinstance(value,bytes) or t.length is not None and len(value)>t.length:raise ConnectorError('conversion_error')
            if column['native_type']=='binary' and t.length is not None and len(value)!=t.length:raise ConnectorError('conversion_error')
            # pytds otherwise infers bytes as text under bytes_to_unicode=True.
            value=self.driver.Binary(value)
        elif t.kind is K.BOOLEAN:
            if type(value) is not bool:raise ConnectorError('conversion_error')
        elif t.kind is K.FLOAT:
            if isinstance(value,bool) or not isinstance(value,(float,int)) or not math.isfinite(value):raise ConnectorError('conversion_error')
            converted=float(value)
            if isinstance(value,int) and int(converted)!=value:raise ConnectorError('conversion_error')
            try:
                if t.bits==32 and struct.unpack('!f',struct.pack('!f',converted))[0]!=converted:raise ConnectorError('conversion_error')
            except (OverflowError,struct.error):raise ConnectorError('conversion_error') from None
            value=converted
        elif t.kind in (K.TIMESTAMP,K.TIMESTAMPTZ,K.TIME):
            if not isinstance(value,time if t.kind is K.TIME else datetime):raise ConnectorError('conversion_error')
            aware=value.tzinfo is not None and value.utcoffset() is not None
            if aware!=(t.kind is K.TIMESTAMPTZ) or value.microsecond%10**(6-(t.precision or 0)):raise ConnectorError('conversion_error')
            if aware and (value.utcoffset().total_seconds()%60 or abs(value.utcoffset().total_seconds())>14*3600):raise ConnectorError('conversion_error')
            if column['native_type']=='smalldatetime' and (value.second or value.microsecond):raise ConnectorError('conversion_error')
        elif t.kind is K.DATE:
            if type(value) is not date:raise ConnectorError('conversion_error')
        elif t.kind is K.UUID:
            if not isinstance(value,UUID):raise ConnectorError('conversion_error')
        else:raise ConnectorError('unsupported_operation')
        return value

    def write_batch(self,rows):
        if not self._writing:raise ConnectorError('unsupported_operation')
        if not isinstance(rows,(list,tuple)) or len(rows)>10000:raise ConnectorError('resource_limit')
        cursor=self.connection.cursor();self.cursor=cursor
        insert='INSERT INTO '+self._qualified+' ('+', '.join(map(quote_identifier,self._fields))+') VALUES ('+', '.join(['%s']*len(self._fields))+')'
        try:
            normalized=[];batch_size=0
            for row in rows:
                if len(row)!=len(self._fields):raise ConnectorError('conversion_error')
                values=tuple(self._value(v,self._columns[n]) for v,n in zip(row,self._fields));normalized.append(values)
                batch_size+=sum(len(v.encode('utf-8')) if isinstance(v,str) else len(v) if isinstance(v,bytes) else 32 for v in values)
                if batch_size>8*1024**2:raise ConnectorError('resource_limit')
                if self._mode=='upsert':
                    key=tuple(values[self._fields.index(n)] for n in self._keys)
                    if key in self._seen:raise ConnectorError('duplicate_target_keys')
                    if len(self._seen)>=1000000:raise ConnectorError('resource_limit')
                    self._seen_bytes+=sum(len(str(v).encode('utf-8'))+16 for v in key)
                    if self._seen_bytes>8*1024**2:raise ConnectorError('resource_limit')
                    self._seen.add(key)
            affected=0;unknown=self._unknown_counts
            if self._mode=='append':
                for values in normalized:
                    if self._cancelled:raise ConnectorError('cancelled')
                    cursor.execute(insert,values)
                    if cursor.rowcount<0:unknown=True
                    else:affected+=cursor.rowcount
            else:
                where=' AND '.join(quote_identifier(n)+'=%s' for n in self._keys)
                update='UPDATE '+self._qualified+' SET '+', '.join(quote_identifier(n)+'=%s' for n in self._updates)+' WHERE '+where
                exists='SELECT TOP (1) 1 FROM '+self._qualified+' WITH (UPDLOCK,HOLDLOCK) WHERE '+where
                for values in normalized:
                    if self._cancelled:raise ConnectorError('cancelled')
                    keys=tuple(values[self._fields.index(n)] for n in self._keys)
                    cursor.execute(exists,keys)
                    if cursor.fetchone():cursor.execute(update,tuple(values[self._fields.index(n)] for n in self._updates)+keys)
                    else:cursor.execute(insert,values)
                    if cursor.rowcount<0:unknown=True
                    else:affected+=cursor.rowcount
            self._rows_written+=len(normalized)
            return None if unknown else affected
        except Exception as exc:raise self.classify(exc) from None
        finally:cursor.close();self.cursor=None

    def commit(self):
        if not self._writing:raise ConnectorError('unsupported_operation')
        self._committing=True
        try:self.connection.commit()
        except Exception:raise ConnectorError('unknown_write_result') from None
        finally:self._writing=False
        self._committing=False

    def rollback(self):
        if self._committing:return False
        try:self.connection.rollback();self._writing=False;return True
        except Exception:return False

    def cancel(self):
        self.cancel_safe()

    def cancel_safe(self,timeout=1):
        self._cancelled=True
        acquired=False
        try:
            lock=getattr(self.connection,'_dfm_wire_lock',None)
            if lock is None:return
            acquired=lock.acquire(timeout=max(0,min(float(timeout),1)))
            if not acquired:
                if self._transport is not None:self._transport.shutdown(socket.SHUT_RDWR)
                return
            if self.cursor is not None:
                # DB-API cursor.cancel() also reads the cancellation response;
                # concurrent readers would race the worker's blocked fetch.
                # Send ATTENTION only and leave response consumption to the
                # existing query reader.
                session=self.cursor._session
                if session is not None and session.state in (self.driver.tds_base.TDS_PENDING,self.driver.tds_base.TDS_READING) and not session.in_cancel:session.put_cancel()
        except Exception:pass
        finally:
            if acquired:lock.release()

    def close(self):
        try:
            if self.connection is not None:self.connection.close()
        except Exception:pass
        self.connection=None

    def __enter__(self):return self
    def __exit__(self,*_):self.close()
