"""Native StarRocks SQL TLS + pinned direct HTTPS Stream Load.

A synchronous HTTP response and a published load are different facts. Each load
has its own label; unknown responses never trigger a second data submission.
"""
from dataclasses import replace
from datetime import date,datetime
from decimal import Decimal,localcontext
from pathlib import Path
from urllib.parse import quote as urlquote
from uuid import uuid4
import base64,json,math,re,socket,ssl,struct,threading
from .datasets import TypeKind as K
from .mysql import MySQLConnector,quote_identifier,mapped_error,projection
from .network import pinned_destination,pinned_pool
from .sdk import ConnectorError,Operation,Capability,NativeLoadRecord,PublicationStrategy,WriteEffect
from .starrocks_types import map_starrocks_type


class StarRocksConnector:
    connector_id='starrocks'
    _connect=MySQLConnector._connect
    _dataset=MySQLConnector._dataset
    cancel=MySQLConnector.cancel
    cancel_safe=MySQLConnector.cancel_safe
    close=MySQLConnector.close
    __enter__=MySQLConnector.__enter__
    __exit__=MySQLConnector.__exit__

    def __init__(self,config,auth,*,policy,ca_file):
        self.config=config;self.auth=auth;self.client=None;self._closed=False;self._commit_started=False
        self._cancel_lock=threading.Lock();self._cancelled=threading.Event();self._pool=None;self.effect_started=False
        self.destination=pinned_destination(policy,config.host,config.port)
        self.load_destination=pinned_destination(policy,config.load_host,config.load_port)
        ca=Path(ca_file)
        if not ca.is_absolute() or not ca.is_file():raise ConnectorError('tls_error')
        self._tls=ssl.create_default_context(cafile=str(ca));self._tls.minimum_version=ssl.TLSVersion.TLSv1_2
        try:
            self.client=self._connect();self._pool=pinned_pool(self.load_destination,ca_file)
            row=self._query('SELECT current_version() AS version')[0];self.server_version=row['version']
            if self.server_version!='4.0.18-bebaa45':raise ConnectorError('unsupported_operation')
            self._query("SET time_zone='+00:00'")
            self._query('SET query_timeout=30');self._query('SET exec_mem_limit=268435456')
            self._query('SET parallel_fragment_exec_instance_num=1')
        except Exception as error:
            self.close();raise mapped_error(error) from None

    def _query(self,sql,parameters=None):
        import pymysql
        try:
            with self.client.cursor(pymysql.cursors.SSDictCursor) as c:
                c.execute(sql,parameters);rows=[];size=0
                while True:
                    if self._cancelled.is_set():raise ConnectorError('cancelled')
                    row=c.fetchone()
                    if row is None:return rows
                    size+=sum(len(v.encode('utf8')) if isinstance(v,str) else len(v) if isinstance(v,bytes) else 32 for v in row.values())
                    if len(rows)>=20000 or size>4*1024**2:raise ConnectorError('resource_limit')
                    rows.append(row)
        except Exception as error:raise mapped_error(error) from None

    def _http(self,method,path,*,body=None,headers=None):
        from urllib3.util import Timeout
        username=self.auth.username.get_secret_value();password=self.auth.password.get_secret_value()
        if ':' in username:raise ConnectorError('invalid_configuration')
        h={'Authorization':'Basic '+base64.b64encode((username+':'+password).encode()).decode(),**(headers or {})}
        host=self.config.load_host
        if ':' in host:host='['+host+']'
        response=None
        try:
            response=self._pool.request(method,f'https://{host}:{self.config.load_port}'+path,body=body,headers=h,
                preload_content=False,redirect=False,retries=False,timeout=Timeout(connect=3,read=30))
            raw=response.read(65537)
            if len(raw)>65536:raise ConnectorError('resource_limit')
            if response.status in (401,403):raise ConnectorError('authentication_error')
            if response.status!=200:raise ConnectorError('connection_error')
            value=json.loads(raw)
            if type(value) is not dict:raise ValueError
            return value
        except ConnectorError:raise
        except Exception:raise ConnectorError('connection_error') from None
        finally:
            if response is not None:response.close()

    def check(self):
        if self._query('SELECT 1 AS ok')!=[{'ok':1}]:raise ConnectorError('connection_error')
        health=self._http('GET','/api/health')
        if health.get('status') not in {'OK','ok'}:raise ConnectorError('connection_error')

    def catalogs(self):return [{'name':'default_catalog','scope':'verified_internal_catalog_only'}]
    def databases(self):return self._query('SHOW DATABASES')

    def discover(self,*,prefix='',cursor=None,limit=100):
        if type(limit) is not int or not 1<=limit<=500 or type(prefix) is not str or cursor is not None and type(cursor) is not str:raise ConnectorError('invalid_configuration')
        rows=self._query("SELECT TABLE_NAME AS name,TABLE_TYPE AS native_kind FROM information_schema.tables WHERE TABLE_SCHEMA=%s AND TABLE_NAME>%s AND LEFT(TABLE_NAME,%s)=%s ORDER BY TABLE_NAME LIMIT "+str(limit+1),
            (self.config.database,cursor or '',len(prefix),prefix))
        for row in rows:row.update(database=self.config.database,catalog='default_catalog',kind='view' if row['native_kind']=='VIEW' else 'table')
        return {'items':rows[:limit],'cursor':rows[limit-1]['name'] if len(rows)>limit else None}

    def metadata(self,dataset):
        database,name=self._dataset(dataset)
        tables=self._query('SELECT TABLE_NAME AS name,TABLE_TYPE AS object_type,ENGINE AS engine,TABLE_COMMENT AS comment FROM information_schema.tables WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s LIMIT 2',(database,name))
        if len(tables)!=1:raise ConnectorError('schema_drift')
        table=tables[0];kind={'VIEW':'view','MATERIALIZED VIEW':'materialized_view'}.get(table['object_type'],'table')
        ddl_rows=self._query('SHOW CREATE '+('VIEW ' if kind=='view' else 'MATERIALIZED VIEW ' if kind=='materialized_view' else 'TABLE ')+quote_identifier(database)+'.'+quote_identifier(name))
        ddl=next((v for k,v in ddl_rows[0].items() if 'create' in k.lower()),'')
        if type(ddl) is not str or len(ddl.encode())>65536:raise ConnectorError('resource_limit')
        engine='OLAP' if table['engine'] in {'StarRocks','OLAP'} and re.search(r'ENGINE\s*=\s*OLAP',ddl,re.I) else table['engine']
        model_match=re.search(r'\b(DUPLICATE|PRIMARY|UNIQUE|AGGREGATE)\s+KEY\s*\((.*?)\)',ddl,re.S|re.I)
        model={'DUPLICATE':'DUP_KEYS','PRIMARY':'PRIMARY_KEYS','UNIQUE':'UNIQUE_KEYS','AGGREGATE':'AGG_KEYS'}.get(model_match[1].upper()) if model_match else None
        keynames=[x.replace('``','`') for x in re.findall(r'`((?:``|[^`])+)`',model_match[2])] if model_match else []
        rows=self._query('SELECT COLUMN_NAME AS name,ORDINAL_POSITION AS position,COLUMN_TYPE AS native_type,DATETIME_PRECISION AS datetime_precision,IS_NULLABLE AS nullable,COLUMN_DEFAULT AS default_value,CHARACTER_MAXIMUM_LENGTH AS length,NUMERIC_PRECISION AS precision_value,NUMERIC_SCALE AS scale_value FROM information_schema.columns WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION LIMIT 129',(database,name))
        if not rows or len(rows)>128:raise ConnectorError('resource_limit')
        cols=[]
        for row in rows:
            nullable=row['nullable']=='YES';native=row['native_type']
            t=map_starrocks_type(native,nullable,precision=row['precision_value'],scale=row['scale_value'],length=row['length'],datetime_precision=row['datetime_precision'])
            cols.append({**row,'nullable':nullable,'has_default':row['default_value'] is not None,'identity':'','generated':'','universal_type':t})
        unique=[{'name':'PRIMARY','columns':keynames,'validated':bool(keynames) and all(not c['nullable'] for c in cols if c['name'] in keynames),'deferrable':False}] if model=='PRIMARY_KEYS' else []
        partitions=[]
        if kind=='table' and engine=='OLAP':
            for p in self._query('SHOW PARTITIONS FROM '+quote_identifier(database)+'.'+quote_identifier(name)):
                partitions.append({k:v for k,v in p.items() if k in {'PartitionName','PartitionKey','Range','DistributionKey','Buckets','ReplicationNum','StorageMedium','StorageCooldownTime'}})
        native={'catalog':'default_catalog','table_model':model,'key_columns':keynames,'definition':ddl,'partitions':partitions,
            'distribution':next((p.get('DistributionKey') for p in partitions if p.get('DistributionKey')),None),
            'storage':engine,'catalog_engine':table['engine'],'comment':table['comment'],'completeness':'visible_only',
            'keys_semantics':'Primary Key model identity' if model=='PRIMARY_KEYS' else 'native sorting/aggregation keys; not relational uniqueness'}
        return {'connector_id':'starrocks','database':database,'catalog':'default_catalog','name':name,'kind':kind,'engine':engine,
            'server_version':self.server_version,'columns':cols,'unique_keys':unique,'indexes':[],'foreign_keys':[],'checks':[], 'native_metadata':native}

    @staticmethod
    def _value(value,column):
        t=column['universal_type']
        if value is None:
            if not t.nullable:raise ConnectorError('conversion_error')
            return None
        if t.kind is K.BOOLEAN:
            if not(type(value) is bool or type(value) is int and value in (0,1)):raise ConnectorError('conversion_error')
            return bool(value)
        if t.kind is K.INT:
            if isinstance(value,Decimal) and value==value.to_integral_value():value=int(value)
            if type(value) is not int or not -(2**(t.bits-1))<=value<2**(t.bits-1):raise ConnectorError('conversion_error')
        elif t.kind is K.DECIMAL:
            if not isinstance(value,Decimal) or not value.is_finite():raise ConnectorError('conversion_error')
            with localcontext() as ctx:
                ctx.prec=max(80,t.precision+2)
                if value.quantize(Decimal(1).scaleb(-t.scale))!=value or abs(value)>=Decimal(10)**(t.precision-t.scale):raise ConnectorError('conversion_error')
        elif t.kind is K.FLOAT:
            if type(value) is not float or not math.isfinite(value):raise ConnectorError('conversion_error')
            if t.bits==32:
                try:rounded=struct.unpack('!f',struct.pack('!f',value))[0]
                except OverflowError:raise ConnectorError('conversion_error') from None
                if rounded!=value:raise ConnectorError('conversion_error')
        elif t.kind is K.STRING:
            if type(value) is not str:raise ConnectorError('conversion_error')
            if len(value.encode('utf8'))>1048576:raise ConnectorError('resource_limit')
            if t.length is not None and len(value.encode('utf8'))>t.length:raise ConnectorError('conversion_error')
            if t.native.upper().startswith('CHAR(') and (len(value.encode())!=t.length or value.endswith(' ')):raise ConnectorError('unsupported_operation')
        elif t.kind is K.DATE:
            if type(value) is not date:raise ConnectorError('conversion_error')
        elif t.kind is K.TIMESTAMP:
            if type(value) is not datetime or value.tzinfo is not None or value.microsecond%(10**(6-(t.precision or 0))):raise ConnectorError('conversion_error')
        else:raise ConnectorError('unsupported_operation')
        return value

    def read_batches(self,dataset,fields,*,batch_rows=10000):
        import pymysql
        if type(batch_rows) is not int or not 1<=batch_rows<=10000:raise ConnectorError('resource_limit')
        database,name=self._dataset(dataset);m=self.metadata(dataset);cols={c['name']:c for c in m['columns']}
        from .registry import registry
        registry.get(self.connector_id).capability(Capability.BATCH_READ,Operation(system_version=self.server_version,dataset_kind=m['kind'],engine=m['engine'],storage_model=m['native_metadata']['table_model'])).require()
        if not fields or len(fields)>128 or len(set(fields))!=len(fields) or not set(fields)<=cols.keys():raise ConnectorError('schema_drift')
        lengths=['COALESCE(LENGTH('+quote_identifier(f)+'),0)' for f in fields if cols[f]['universal_type'].kind in {K.STRING,K.BINARY,K.JSON,K.ARRAY,K.STRUCT}]
        total='+'.join(lengths) or '0';query='SELECT '+','.join('IF(('+total+')<=1048576,'+quote_identifier(f)+',NULL)' for f in fields)+',('+total+') FROM '+quote_identifier(database)+'.'+quote_identifier(name)
        c=self.client.cursor(pymysql.cursors.SSCursor);complete=False
        try:
            c.execute(query);batch=[];size=0
            while True:
                if self._cancelled.is_set():raise ConnectorError('cancelled')
                row=c.fetchone()
                if row is None:
                    if batch:yield batch
                    complete=True;break
                if row[-1]>1048576:raise ConnectorError('resource_limit')
                values=tuple(self._value(v,cols[f]) for f,v in zip(fields,row[:-1]));n=int(row[-1])+len(fields)*64
                if batch and (len(batch)>=batch_rows or size+n>8*1024**2):yield batch;batch=[];size=0
                batch.append(values);size+=n
        except Exception as error:raise mapped_error(error) from None
        finally:
            if not complete:self.cancel()
            try:c.close()
            except Exception:pass

    def load_status(self,label):
        if not re.fullmatch(r'dfm_[a-f0-9]{32}_[0-9]{1,6}',label):raise ConnectorError('invalid_configuration')
        value=self._http('GET','/api/'+urlquote(self.config.database,safe='')+'/get_load_state?label='+label)
        # Only closed native state values escape diagnostics.
        data=value.get('data',value);state=data.get('state',data.get('State')) if isinstance(data,dict) else None
        return state if state in {'VISIBLE','FINISHED','COMMITTED','PREPARED','ABORTED','CANCELLED','UNKNOWN','PREPARE'} else 'UNKNOWN'

    @staticmethod
    def _encode(rows,fields,cols):
        lines=[];size=0
        for row in rows:
            if len(row)!=len(fields):raise ConnectorError('conversion_error')
            values=[]
            for value,name in zip(row,fields):
                v=StarRocksConnector._value(value,cols[name])
                if v is None:text=r'\N'
                elif type(v) is str:
                    if v==r'\N' or any(ord(c)<32 for c in v):raise ConnectorError('unsupported_operation')
                    text='"'+v.replace('"','""')+'"'
                elif type(v) is bool:text='1' if v else '0'
                elif isinstance(v,datetime):text=v.isoformat(sep=' ',timespec='microseconds')
                elif isinstance(v,date):text=v.isoformat()
                else:text=str(v)
                values.append(text)
            line='\t'.join(values)+'\n';size+=len(line.encode('utf8'))
            if size>8*1024**2:raise ConnectorError('resource_limit')
            lines.append(line)
        return ''.join(lines).encode('utf8')

    def write_batches(self,dataset,fields,batches,operation,*,on_load=None,conflict_keys=(),update_columns=()):
        if not operation.write_granted or not operation.confirmed:raise ConnectorError('write_forbidden')
        m=self.metadata(dataset);model=m['native_metadata']['table_model'];cols={c['name']:c for c in m['columns']}
        if m['kind']!='table' or m['engine']!='OLAP':raise ConnectorError('unsupported_operation')
        if not fields or len(fields)>128 or len(set(fields))!=len(fields) or not set(fields)<=cols.keys():raise ConnectorError('schema_drift')
        if operation.mode=='append' and model!='DUP_KEYS' or operation.mode=='upsert' and model!='PRIMARY_KEYS' or operation.mode not in {'append','upsert'}:raise ConnectorError('unsupported_operation')
        keys=m['native_metadata']['key_columns']
        if operation.mode=='upsert' and (not keys or tuple(conflict_keys)!=tuple(keys) or not set(keys)<=set(fields)):raise ConnectorError('unsupported_operation')
        if operation.mode=='upsert' and (any(cols[k]['nullable'] or cols[k]['universal_type'].kind is not K.INT or cols[k]['universal_type'].bits>64 for k in keys) or set(update_columns or (set(fields)-set(keys)))!=set(fields)-set(keys)):raise ConnectorError('unsupported_operation')
        if set(fields)!={c['name'] for c in m['columns'] if not c['generated'] and not c['identity']}:raise ConnectorError('unsupported_operation')
        from .registry import registry
        op=replace(operation,system_version=self.server_version,dataset_kind=m['kind'],engine=m['engine'],storage_model=model,
            load_method='stream_load',privileges=operation.privileges|frozenset({'validated_unique_key'} if keys and model=='PRIMARY_KEYS' else ()))
        registry.get(self.connector_id).capability(Capability.UPSERT if operation.mode=='upsert' else Capability.APPEND,op).require()
        run=uuid4().hex;submitted=ack=0;records=[];seen=set()
        for i,rows in enumerate(batches):
            if i>=250 or not rows or len(rows)>10000:raise ConnectorError('resource_limit')
            if self._cancelled.is_set():raise ConnectorError('cancelled')
            body=self._encode(rows,fields,cols)
            if operation.mode=='upsert':
                indices=[fields.index(k) for k in keys]
                for row in rows:
                    key=tuple(row[n] for n in indices)
                    if key in seen:raise ConnectorError('duplicate_target_keys')
                    if len(seen)>=100000:raise ConnectorError('resource_limit')
                    seen.add(key)
            if self.metadata(dataset)!=m:raise ConnectorError('schema_drift')
            label='dfm_'+run+'_'+str(i);submitted+=len(rows);operation_id=None
            # Persist the label before sending any irreversible data. The worker
            # waits for a durable controller checkpoint through this callback.
            if on_load:on_load(NativeLoadRecord(label,None,len(rows),None,None,'SUBMITTED','UNKNOWN'),submitted,ack)
            self.effect_started=True
            try:
                response=self._http('PUT','/api/'+urlquote(self.config.database,safe='')+'/'+urlquote(m['name'],safe='')+'/_stream_load',body=body,
                    headers={'label':label,'format':'csv','column_separator':'\\t','row_delimiter':'\\n','enclose':'"',
                        'columns':','.join(quote_identifier(f) for f in fields),'strict_mode':'true','max_filter_ratio':'0','timeout':'30','load_mem_limit':'268435456','timezone':'UTC','Expect':'100-continue'})
                raw_id=response.get('TxnId');operation_id=str(raw_id) if type(raw_id) is int and raw_id>=0 else None
                status=response.get('Status');loaded=response.get('NumberLoadedRows');filtered=response.get('NumberFilteredRows');total=response.get('NumberTotalRows')
                valid_counts=all(type(v) is int and v>=0 for v in (loaded,filtered,total)) and total==len(rows)
                published=status=='Success' and response.get('Label',label)==label
                reconciled=status=='Publish Timeout' and self.load_status(label) in {'VISIBLE','FINISHED'}
                if reconciled:
                    # Publish-timeout counters are not a successful load report.
                    # Visibility confirms publication, not accepted row counts.
                    record=NativeLoadRecord(label,operation_id,len(rows),None,None,'FINISHED','PUBLISHED')
                elif published and valid_counts and loaded==len(rows) and filtered==0:
                    record=NativeLoadRecord(label,operation_id,len(rows),loaded,0,'FINISHED','PUBLISHED');ack+=loaded
                elif status=='Fail' and not loaded and valid_counts:
                    record=NativeLoadRecord(label,operation_id,len(rows),0,filtered,'REJECTED','NOT_PUBLISHED')
                else:record=NativeLoadRecord(label,operation_id,len(rows),None,filtered if type(filtered) is int and filtered>=0 else None,'IN_DOUBT','PENDING' if status=='Publish Timeout' else 'UNKNOWN')
            except Exception:
                record=NativeLoadRecord(label,operation_id,len(rows),None,None,'IN_DOUBT','UNKNOWN')
            records.append(record)
            if on_load:on_load(record,submitted,ack)
            if record.publication_status in {'PENDING','UNKNOWN'} or record.accepted_rows is None:
                return WriteEffect(PublicationStrategy.ASYNCHRONOUS,submitted,ack,partial=ack>0,unknown=True,cleanup_confirmed=True,loads=tuple(records))
            if record.load_status=='REJECTED':raise ConnectorError('constraint_error')
        return WriteEffect(PublicationStrategy.ASYNCHRONOUS,submitted,ack,partial=False,unknown=False,cleanup_confirmed=True,loads=tuple(records))

    def close(self):
        MySQLConnector.close(self)
        if self._pool is not None:self._pool.clear();self._pool=None
