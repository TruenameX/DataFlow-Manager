"""Teradata candidate adapter; server execution remains NOT VERIFIED.

The native Go driver cannot accept a supplied socket. A private loopback CONNECT
broker permits only one policy-resolved endpoint, with native VERIFY-FULL TLS.
No FastLoad/FastExport, extra sessions, arbitrary SQL or driver options are exposed.
This code is not an assertion that an untested native server profile is available.
"""
from datetime import date,datetime,time,timezone
from decimal import Decimal,localcontext,InvalidOperation
from importlib.metadata import version,PackageNotFoundError
from ipaddress import ip_address
from pathlib import Path
import math
import re
import select
import socket
import threading
from .datasets import TypeKind as K
from .network import pinned_destination
from .sdk import Capability,ConnectorError,Operation
from .teradata_types import CATALOG_TYPES,map_teradata_type

DRIVER_VERSION='20.0.0.76'
MAX_CELL=1024**2
MAX_BATCH=8*1024**2


def quote_identifier(value):
    if type(value) is not str or not value or len(value)>128 or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ConnectorError('invalid_configuration')
    return '"'+value.replace('"','""')+'"'


def projection(database,table,fields):
    if not 1<=len(fields)<=128 or len(set(fields))!=len(fields):raise ConnectorError('invalid_configuration')
    return 'SELECT '+','.join(map(quote_identifier,fields))+' FROM '+quote_identifier(database)+'.'+quote_identifier(table)


def _authority(host,port):
    return ('['+host+']' if ':' in host else host)+':'+str(port)


class _PinnedBroker:
    """One lifecycle-owned CONNECT endpoint, no DNS/redirect/proxy forwarding.

    This is an internal transport mechanism, not a configurable user proxy. Its
    listener/threads/sockets belong only to this adapter and close on cancellation.
    Header bytes and tunneled data are never logged or accumulated as records.
    """
    def __init__(self,destination):
        self.destination=destination;self.closed=threading.Event();self._lock=threading.Lock();self._sockets=set();self._threads=[]
        self.accepted=0;self.denied=0;self._listener=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        self._listener.bind(('127.0.0.1',0));self._listener.listen(4);self._listener.settimeout(.1)
        self.port=self._listener.getsockname()[1]
        self._thread=threading.Thread(target=self._serve,daemon=True);self._thread.start()

    def _serve(self):
        while not self.closed.is_set():
            try:client,_=self._listener.accept()
            except socket.timeout:continue
            except OSError:return
            with self._lock:
                if len(self._threads)>=4:client.close();self.denied+=1;continue
                self._sockets.add(client)
                thread=threading.Thread(target=self._tunnel,args=(client,),daemon=True);self._threads.append(thread)
            thread.start()

    def _tunnel(self,client):
        remote=None
        try:
            client.settimeout(3);headers=bytearray()
            while b'\r\n\r\n' not in headers:
                chunk=client.recv(1)
                if not chunk:return
                headers.extend(chunk)
                if len(headers)>8192:raise ConnectorError('network_policy_denied')
            first=bytes(headers).split(b'\r\n',1)[0].decode('ascii','strict').split(' ')
            allowed={_authority(self.destination.host,self.destination.port),_authority(self.destination.hostaddr,self.destination.port)}
            if len(first)!=3 or first[0]!='CONNECT' or first[1] not in allowed or first[2] not in {'HTTP/1.0','HTTP/1.1'}:
                self.denied+=1;client.sendall(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n');return
            family=socket.AF_INET6 if ip_address(self.destination.hostaddr).version==6 else socket.AF_INET
            remote=socket.socket(family,socket.SOCK_STREAM);remote.settimeout(3)
            with self._lock:self._sockets.add(remote)
            remote.connect((self.destination.hostaddr,self.destination.port));self.accepted+=1
            client.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n');client.settimeout(1);remote.settimeout(1)
            while not self.closed.is_set():
                ready,_,_=select.select([client,remote],[],[],.1)
                for source in ready:
                    data=source.recv(65536)
                    if not data:return
                    (remote if source is client else client).sendall(data)
        except (OSError,ValueError,UnicodeError,ConnectorError):pass
        finally:
            with self._lock:
                self._sockets.discard(client)
                if remote is not None:self._sockets.discard(remote)
            client.close()
            if remote is not None:remote.close()

    @property
    def url(self):return 'http://127.0.0.1:'+str(self.port)

    def close(self):
        self.closed.set();self._listener.close()
        with self._lock:owned=list(self._sockets)
        for stream in owned:
            try:stream.shutdown(socket.SHUT_RDWR)
            except OSError:pass
            stream.close()
        self._thread.join(.5)
        for thread in self._threads:thread.join(.2)


def driver_parameters(config,auth,ca_file,broker):
    ca=Path(ca_file)
    if not ca.is_absolute() or not ca.is_file():raise ConnectorError('tls_error')
    # Native credential-file magic is prohibited: credentials are literal values.
    password=auth.password.get_secret_value();username=auth.username.get_secret_value()
    if password.upper().startswith(('ENCRYPTED_PASSWORD(','WALLET(')) or username.upper().startswith('WALLET('):
        raise ConnectorError('invalid_configuration')
    return {'host':config.host,'https_port':str(config.port),'database':config.database,'user':username,'password':password,
        'logmech':'TD2','sslmode':'VERIFY-FULL','sslca':str(ca),'sslprotocol':'TLSv1.2','sslcrc':'ALLOW',
        'cop':'false','coplast':'false','redrive':'0','https_retry':'0','tmode':'ANSI','runstartup':'false',
        'https_proxy':broker.url,'http_proxy':broker.url,'proxy_bypass_hosts':'__dfm_never_bypass.invalid',
        'use_system_proxy':'false','connect_timeout':'3000','request_timeout':'30','log':'0',
        'teradata_values':'true','charset':'UTF8'}


class TeradataConnector:
    connector_id='teradata';quote_identifier=staticmethod(quote_identifier)
    load_mechanism='parameter_batch';native_profile_verified=False

    def __init__(self,config,auth,*,policy,ca_file):
        self.config=config;self.connection=None;self.cursor=None;self._broker=None;self._writing=False;self._committing=False
        self._cancelled=False;self._seen=set();self.server_version='unknown'
        try:
            if not ip_address(config.host).is_loopback:raise ValueError('not loopback')
        except ValueError:raise ConnectorError('network_policy_denied') from None
        destination=pinned_destination(policy,config.host,config.port)
        try:
            if version('teradatasql')!=DRIVER_VERSION:raise ConnectorError('driver_unavailable')
            import teradatasql
        except (ImportError,PackageNotFoundError):raise ConnectorError('driver_unavailable') from None
        try:
            self._broker=_PinnedBroker(destination)
            self.connection=teradatasql.connect(**driver_parameters(config,auth,ca_file,self._broker));self.connection.autocommit=False
            rows=self._rows("SELECT InfoData AS version FROM DBC.DBCInfoV WHERE InfoKey='VERSION'",limit=1)
            if len(rows)!=1:raise ConnectorError('connection_error')
            self.server_version=str(rows[0]['version']).strip()
        except Exception as error:
            self.close();raise self.classify(error) from None

    def classify(self,error):
        if isinstance(error,ConnectorError):return error
        if self._cancelled:return ConnectorError('cancelled')
        text=str(error)
        code=re.search(r'\[Error (\d+)\]',text);number=int(code[1]) if code else None
        if number in {8017,8018,8020,3032}:return ConnectorError('authentication_error')
        if number==2631:return ConnectorError('deadlock')
        if number in {3523,3524}:return ConnectorError('write_forbidden')
        if number in {2801,2802,2803,2804,3811,5317,5451}:return ConnectorError('constraint_error')
        if isinstance(error,(TimeoutError,socket.timeout)):return ConnectorError('timeout')
        # Never return a driver's raw error: it may contain native SQL/parameters.
        return ConnectorError('connection_error')

    def _rows(self,query,parameters=(),*,limit=20000):
        if type(limit) is not int or not 1<=limit<=20000:raise ConnectorError('resource_limit')
        cursor=self.connection.cursor();self.cursor=cursor;rows=[];size=0
        try:
            cursor.execute(query,parameters);names=[d[0].lower() for d in cursor.description]
            while True:
                batch=cursor.fetchmany(1)
                if self._cancelled:raise ConnectorError('cancelled')
                if not batch:return rows
                for row in batch:
                    size+=sum(len(v.encode('utf-8')) if isinstance(v,str) else len(v) if isinstance(v,bytes) else 32 for v in row)
                    if len(rows)>=limit or size>4*1024**2:raise ConnectorError('resource_limit')
                    rows.append(dict(zip(names,row)))
        except Exception as error:raise self.classify(error) from None
        finally:cursor.close();self.cursor=None

    def check(self):
        # A normal SELECT is allowed for this connector; PG no-SQLcheck is unchanged.
        if self._rows('SELECT 1 AS ok',limit=1)!=[{'ok':1}]:raise ConnectorError('connection_error')

    def databases(self):
        return self._rows("SELECT DISTINCT DatabaseName AS name FROM DBC.TablesVX WHERE TableKind IN ('T','O','V') ORDER BY 1")

    def discover(self,*,prefix='',cursor=None,limit=100):
        if type(limit) is not int or not 1<=limit<=500 or type(prefix) is not str or cursor is not None and type(cursor) is not str:
            raise ConnectorError('invalid_configuration')
        # TOP is a validated integer; all identifiers and comparison values bind.
        rows=self._rows('SELECT TOP '+str(limit+1)+''' TRIM(DatabaseName) AS database_name,TRIM(TableName) AS name,
            CASE WHEN TableKind='V' THEN 'view' ELSE 'table' END AS kind FROM DBC.TablesVX
            WHERE DatabaseName=? AND TableKind IN ('T','O','V') AND TableName>?
            AND SUBSTR(TableName,1,?)=? ORDER BY TableName''',(self.config.database,cursor or '',len(prefix),prefix),limit=501)
        for row in rows:row['database']=row.pop('database_name')
        return {'items':rows[:limit],'cursor':rows[limit-1]['name'] if len(rows)>limit else None}

    def _dataset(self,dataset):
        if type(dataset) is not dict:raise ConnectorError('invalid_configuration')
        database=dataset.get('database',self.config.database);name=dataset.get('name')
        if database!=self.config.database or dataset.get('schema') is not None:raise ConnectorError('unsupported_operation')
        quote_identifier(database);quote_identifier(name);return database,name

    def metadata(self,dataset):
        database,name=self._dataset(dataset)
        objects=self._rows('''SELECT TRIM(TableKind) AS kind,CheckOpt AS check_option,
            CommentString AS comment,RequestText AS last_definition FROM DBC.TablesVX
            WHERE DatabaseName=? AND TableName=? AND TableKind IN ('T','O','V')''',(database,name),limit=1)
        if len(objects)!=1:raise ConnectorError('schema_drift')
        kind='view' if objects[0]['kind']=='V' else 'table'
        rows=self._rows('''SELECT TRIM(ColumnName) AS name,ColumnId AS position,TRIM(ColumnType) AS native_code,
            Nullable AS nullable_native,DecimalTotalDigits AS precision_native,DecimalFractionalDigits AS scale_native,
            ColumnLength AS length_bytes,CharType AS character_set_code,UpperCaseFlag AS case_specific_native,
            DefaultValue AS default_value,IdColType AS identity_native,CommentString AS comment,
            ColumnConstraint AS column_constraint,Compressible AS compression_native
            FROM DBC.ColumnsVX WHERE DatabaseName=? AND TableName=? ORDER BY ColumnId''',(database,name))
        columns=[]
        for c in rows:
            code=c['native_code'];nullable=c['nullable_native']!='N';length=c['length_bytes']
            if code in {'CF','CV'} and c['character_set_code']==2 and length is not None:length//=2
            native=CATALOG_TYPES.get(code,code or 'unknown')
            dtype=map_teradata_type(native,nullable,precision=c['precision_native'],scale=c['scale_native'],length=length,
                datetime_precision=c['scale_native'] if code in {'AT','TZ','TS','SZ'} else None)
            columns.append({**c,'native_type':native,'universal_type':dtype,'nullable':nullable,'has_default':c['default_value'] is not None,
                'identity':c['identity_native'] if c['identity_native'] in {'GA','GD'} else '', 'generated':'stored' if c['identity_native'] in {'GE','GS'} else '','native_length_bytes':c['length_bytes']})
        indexes=self._rows('''SELECT TRIM(IndexName) AS name,IndexNumber AS index_number,IndexType AS index_type,
            UniqueFlag AS unique_native,TRIM(ColumnName) AS column_name,ColumnPosition AS ordinal
            FROM DBC.IndicesVX WHERE DatabaseName=? AND TableName=? ORDER BY IndexNumber,ColumnPosition''',(database,name))
        keys=[]
        for n in sorted({i['index_number'] for i in indexes}):
            group=[i for i in indexes if i['index_number']==n];first=group[0]
            if first['unique_native']=='Y':keys.append({'name':first['name'] or 'index_'+str(n),
                'columns':[i['column_name'] for i in group],'validated':True,'deferrable':False,
                'primary':first['index_type']=='K','native_index_type':first['index_type']})
        rights=self._rows('''SELECT DISTINCT AccessRight AS access_right FROM DBC.AllRightsV
            WHERE DatabaseName=? AND TableName=? AND UserName IN (USER,'PUBLIC')''',(database,name))
        privileges=[label for code,label in (('R','select'),('I','insert'),('U','update')) if any(r['access_right'].strip()==code for r in rights)]
        definition=None;definition_kind='unknown';table_model='unknown'
        # SHOW is metadata, not DDL execution. TablesVX RequestText is only the
        # last DDL; it must never be treated as an authoritative CREATE statement.
        try:
            chunks=self._rows(('SHOW VIEW ' if kind=='view' else 'SHOW TABLE ')+quote_identifier(database)+'.'+quote_identifier(name),limit=1000)
            definition=''.join(str(v) for row in chunks for v in row.values())
            if len(definition.encode('utf-8'))>65536:definition=None
            else:
                definition_kind='show_definition'
                model=re.search(r'\bCREATE\s+(MULTISET|SET)\s+TABLE\b',definition,re.I)
                if model:table_model=model[1].upper()
        except ConnectorError as error:
            if error.code!='write_forbidden':raise
        partitions={'status':'unknown','reason':'native_catalog_not_verified'}
        try:
            items=self._rows('''SELECT IndexNumber AS index_number,ConstraintText AS definition,
                PartitioningLevels AS levels,ColumnPartitioningLevel AS column_partition_level
                FROM DBC.PartitioningConstraintsVX WHERE DatabaseName=? AND TableName=? ORDER BY IndexNumber''',(database,name))
            partitions={'status':'visible_catalog','items':items}
        except ConnectorError as error:
            if error.code!='write_forbidden':raise
            partitions={'status':'unknown','reason':'permission_denied'}
        native={'table_model':table_model,'definition':definition,'definition_kind':definition_kind,
            'last_ddl':objects[0]['last_definition'],'comment':objects[0]['comment'],'check_option':objects[0]['check_option'],
            'primary_index':[i for i in indexes if i['index_number']==1],
            'primary_index_semantics':'distribution; only native IndexType K is a primary-key constraint',
            'secondary_indexes':[i for i in indexes if i['index_number']!=1],
            'privilege_completeness':'direct_user_and_public_only; role rights unknown','partitioning':partitions,
            'foreign_key_information':{'status':'unknown','reason':'catalog_not_verified'},
            'metadata_completeness':'visible_only'}
        checks=[{'column':c['name'],'definition':c['column_constraint']} for c in columns if c['column_constraint']]
        return {'connector_id':'teradata','server_version':self.server_version,'database':database,'name':name,'kind':kind,
            'engine':table_model,'columns':columns,'unique_keys':keys,'indexes':indexes,'foreign_keys':[],
            'checks':checks,'native_metadata':native,'privileges':privileges}

    def _capability(self,capability,native,operation=None):
        from .registry import registry
        facts=operation or Operation(system_version=self.server_version,dataset_kind=native['kind'],engine=native.get('engine'),
            privileges=frozenset(native.get('privileges',())))
        registry.get('teradata').capability(capability,facts).require()

    def read_batches(self,dataset,fields,*,batch_rows=10000):
        if type(batch_rows) is not int or not 1<=batch_rows<=10000:raise ConnectorError('resource_limit')
        native=self.metadata(dataset);self._capability(Capability.BATCH_READ,native)
        columns={c['name']:c for c in native['columns']}
        if not fields or len(fields)>128 or len(set(fields))!=len(fields) or not set(fields)<=columns.keys():raise ConnectorError('schema_drift')
        selected=[columns[n] for n in fields]
        for c in selected:
            t=c['universal_type']
            if t.kind in {K.UNSUPPORTED,K.JSON} or c['native_code'] in {'BO','CO'}:raise ConnectorError('unsupported_operation')
            if c['native_code'] in {'CF','CV'} and c['character_set_code'] not in {1,2}:raise ConnectorError('unsupported_operation')
        if sum((c['native_length_bytes'] or 256) for c in selected)>MAX_CELL:raise ConnectorError('resource_limit')
        database,name=self._dataset(dataset);cursor=self.connection.cursor();self.cursor=cursor
        try:
            cursor.execute(projection(database,name,fields));rows=[];size=0
            while True:
                fetched=cursor.fetchmany(1)
                if self._cancelled:raise ConnectorError('cancelled')
                if not fetched:
                    if rows:yield rows
                    return
                row=tuple(self._value(v,c) for v,c in zip(fetched[0],selected));count=self._size(row)
                if rows and (len(rows)>=batch_rows or size+count>MAX_BATCH):yield rows;rows=[];size=0
                rows.append(row);size+=count
        except Exception as error:raise self.classify(error) from None
        finally:cursor.close();self.cursor=None

    @staticmethod
    def _size(row):
        sizes=[len(v.encode('utf-8')) if isinstance(v,str) else len(v) if isinstance(v,bytes) else 32 for v in row]
        if any(n>MAX_CELL for n in sizes) or sum(sizes)>MAX_BATCH:raise ConnectorError('resource_limit')
        return sum(sizes)

    def _value(self,value,column):
        t=column['universal_type'];k=t.kind
        if value is None:
            if not t.nullable:raise ConnectorError('conversion_error')
            return value
        if k is K.INT:
            if type(value) is not int or not -(2**(t.bits-1))<=value<2**(t.bits-1):raise ConnectorError('conversion_error')
        elif k is K.DECIMAL:
            if not isinstance(value,Decimal) or not value.is_finite():raise ConnectorError('conversion_error')
            with localcontext() as context:
                context.prec=80
                try:
                    if value.quantize(Decimal(1).scaleb(-t.scale))!=value or abs(value)>=Decimal(10)**(t.precision-t.scale):raise ConnectorError('conversion_error')
                except InvalidOperation:raise ConnectorError('conversion_error') from None
        elif k is K.FLOAT:
            if type(value) is not float or not math.isfinite(value):raise ConnectorError('conversion_error')
        elif k is K.STRING:
            if type(value) is not str or t.length is not None and len(value.encode('utf-16-le'))//2>t.length:raise ConnectorError('conversion_error')
            if column.get('character_set_code')==1 and not value.isascii():raise ConnectorError('unsupported_operation')
        elif k is K.BINARY:
            if type(value) is not bytes or t.length is not None and len(value)>t.length:raise ConnectorError('conversion_error')
        elif k is K.DATE:
            if type(value) is not date:raise ConnectorError('conversion_error')
        elif k in {K.TIMESTAMP,K.TIMESTAMPTZ,K.TIME}:
            if not isinstance(value,time if k is K.TIME else datetime):raise ConnectorError('conversion_error')
            if value.microsecond%(10**(6-(t.precision or 0))):raise ConnectorError('conversion_error')
            aware=value.utcoffset() is not None
            if aware!=(t.timezone is not None):raise ConnectorError('conversion_error')
            if k is K.TIMESTAMPTZ:value=value.astimezone(timezone.utc)
        else:raise ConnectorError('unsupported_operation')
        self._size((value,));return value

    def begin_write(self,dataset,fields,operation,*,conflict_keys=(),update_columns=()):
        if self._writing or operation.mode not in {'append','upsert'}:raise ConnectorError('unsupported_operation')
        if not operation.write_granted or not operation.confirmed:raise ConnectorError('write_forbidden')
        native=self.metadata(dataset);self._capability(Capability.WRITE,native,operation)
        if native['kind']!='table' or native['engine']!='MULTISET':raise ConnectorError('unsupported_operation')
        columns={c['name']:c for c in native['columns']}
        if not fields or len(fields)>128 or len(set(fields))!=len(fields) or not set(fields)<=columns.keys():raise ConnectorError('schema_drift')
        if any(columns[n]['identity'] or columns[n]['generated'] for n in fields):raise ConnectorError('unsupported_operation')
        if any(c['name'] not in fields and not c['nullable'] and not c['has_default'] and not c['identity'] for c in native['columns']):raise ConnectorError('schema_drift')
        if 'insert' not in native['privileges']:raise ConnectorError('write_forbidden')
        if operation.mode=='upsert':
            if 'update' not in native['privileges'] or not conflict_keys or not update_columns or not set(conflict_keys)<=set(fields) or not set(update_columns)<=set(fields)-set(conflict_keys):raise ConnectorError('unsupported_operation')
            matches=[k for k in native['unique_keys'] if tuple(k['columns'])==tuple(conflict_keys) and k['validated']]
            if not matches or any(columns[n]['nullable'] or columns[n]['universal_type'].kind not in {K.INT,K.DECIMAL,K.DATE} for n in conflict_keys):raise ConnectorError('unsupported_operation')
        self.connection.rollback()
        database,name=self._dataset(dataset);qualified=quote_identifier(database)+'.'+quote_identifier(name)
        self._rows('LOCKING TABLE '+qualified+' FOR WRITE SELECT TOP 1 1 AS dfm_lock FROM '+qualified,limit=1)
        self._writing=True;self._fields=tuple(fields);self._columns=columns;self._keys=tuple(conflict_keys);self._updates=tuple(update_columns);self._mode=operation.mode;self._seen.clear();self._qualified=qualified
        self._insert='INSERT INTO '+qualified+' ('+','.join(map(quote_identifier,fields))+') VALUES ('+','.join('?' for _ in fields)+')'

    def write_batch(self,rows):
        if not self._writing:raise ConnectorError('write_forbidden')
        if type(rows) is not list or not 1<=len(rows)<=10000:raise ConnectorError('resource_limit')
        values=[];total=0
        for row in rows:
            if len(row)!=len(self._fields):raise ConnectorError('schema_drift')
            value=tuple(self._value(v,self._columns[n]) for v,n in zip(row,self._fields));total+=self._size(value)
            if total>MAX_BATCH:raise ConnectorError('resource_limit')
            if self._mode=='upsert':
                key=tuple(value[self._fields.index(n)] for n in self._keys)
                if key in self._seen:raise ConnectorError('duplicate_target_keys')
                if len(self._seen)>=100000:raise ConnectorError('resource_limit')
                self._seen.add(key)
            values.append(value)
        cursor=self.connection.cursor();self.cursor=cursor;affected=0
        try:
            if self._mode=='append':
                cursor.executemany(self._insert,values);return cursor.rowcount if type(cursor.rowcount) is int and cursor.rowcount>=0 else None
            update='UPDATE '+self._qualified+' SET '+','.join(quote_identifier(n)+'=?' for n in self._updates)+' WHERE '+' AND '.join(quote_identifier(n)+'=?' for n in self._keys)
            for row in values:
                if self._cancelled:raise ConnectorError('cancelled')
                cursor.execute(update,tuple(row[self._fields.index(n)] for n in self._updates+self._keys))
                count=cursor.rowcount
                if count not in {0,1}:raise ConnectorError('duplicate_target_keys' if type(count) is int and count>1 else 'unknown_write_result')
                if count==0:
                    cursor.execute(self._insert,row);count=cursor.rowcount
                    if count!=1:raise ConnectorError('unknown_write_result')
                affected+=count
            return affected
        except Exception as error:raise self.classify(error) from None
        finally:cursor.close();self.cursor=None

    def commit(self):
        if not self._writing or self._cancelled:raise ConnectorError('cancelled' if self._cancelled else 'write_forbidden')
        self._committing=True
        try:self.connection.commit();self._writing=False
        except Exception:raise ConnectorError('unknown_write_result') from None

    def rollback(self):
        if self._committing:return False
        try:self.connection.rollback();self._writing=False;return True
        except Exception:return False

    def cancel(self):
        self._cancelled=True
        if self.connection is not None:
            try:self.connection.cancel()
            except Exception:
                if self._broker is not None:self._broker.close()

    def cancel_safe(self,timeout=1):self.cancel()

    def close(self):
        if self.connection is not None:
            try:self.connection.close()
            except Exception:pass
            self.connection=None
        if self._broker is not None:self._broker.close();self._broker=None

    def __enter__(self):return self
    def __exit__(self,*_):self.close()
