"""Universal metadata payload and immutable binding v2, without fake SQL schemas."""
from dataclasses import asdict
from hashlib import sha256
import json
from uuid import UUID
from .datasets import DatasetIdentity,TypeKind as K
from .sdk import ConnectorError


def runtime_type(data_type,*,text_utf8=False):
    """Explicit supported local profile projection; native type is retained too."""
    t=data_type;k=t.kind
    if k is K.BOOLEAN:return 'boolean'
    if k is K.INT and t.bits<=64:return {8:'smallint',16:'smallint',32:'integer',64:'bigint'}[t.bits]
    if k is K.UINT and t.bits<=64:return {8:'smallint',16:'integer',32:'bigint',64:'numeric(20,0)'}[t.bits]
    if k is K.DECIMAL and t.precision<=38 and 0<=t.scale<=12:return f'numeric({t.precision},{t.scale})'
    if k is K.STRING or k is K.BINARY and text_utf8:return 'text'
    if k is K.DATE:return 'date'
    if k in (K.TIMESTAMP,K.TIMESTAMPTZ) and (t.precision or 0)<=6:
        return f'timestamp({t.precision if t.precision is not None else 6}) '+('with time zone' if k is K.TIMESTAMPTZ else 'without time zone')
    return 'unsupported'


def fingerprint(value):return sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()


def check_mapping_conversion(source,target):
    """Enforce native exactness for a direct mapping in a relational plan."""
    from dataclasses import replace
    from .datasets import data_type_from_dict,conversion,Conversion
    from .type_mapping import postgres_type
    from dataflow_manager.execution.domain import ExecutionError
    from dataflow_manager.pipelines.types import parse_type
    def descriptor(column):
        value=(data_type_from_dict(column['universal_type']) if 'universal_type' in column else postgres_type(column['data_type'],nullable=column['nullable']))
        # CH String is binary natively. Its tested textual runtime projection
        # explicitly validates UTF8 on input and encodes UTF8 on output.
        if value.kind is K.BINARY and parse_type(column['data_type']).base in {'text','character varying'}:
            value=replace(value,kind=K.STRING)
        return value
    try:decision=conversion(descriptor(source),descriptor(target))
    except (ValueError,TypeError,KeyError):raise ExecutionError('invalid_version') from None
    if decision in {Conversion.UNSUPPORTED,Conversion.LOSSY}:raise ExecutionError('unsupported_profile')


def relational_dataset(binding):
    path=dict(binding['path'])
    return {'name':binding['name'],**{k:path[k] for k in ('database','schema') if k in path}}


def relational_object(source_id,metadata):
    """Normalize native catalogs without inventing schemas or losing parameters."""
    ident=metadata['connector_id'];path=[]
    if ident=='starrocks':path.append(['catalog',metadata.get('catalog','default_catalog')])
    if ident!='oracle':path.append(['database',metadata['database']])
    if ident in {'oracle','mssql','greenplum','vertica'}:path.append(['schema',metadata['schema']])
    path.append([metadata['kind'],metadata['name']])
    identity=DatasetIdentity(UUID(str(source_id)),ident,tuple(map(tuple,path)),metadata['kind'])
    cols=[]
    for c in metadata['columns']:
        t=c['universal_type'];cols.append({'id':'f_'+sha256(c['name'].encode()).hexdigest()[:24],
            'ordinal':c['position'],'name':c['name'],'data_type':runtime_type(t),
            'native_type':c['native_type'],'universal_type':asdict(t),'nullable':c['nullable'],
            'has_default':c.get('has_default',False),'identity':c.get('identity',''),'generated':c.get('generated','')})
        if c.get('nullability_known') is False:cols[-1]['nullability_known']=False
    ids={c['name']:c['id'] for c in cols}
    keys=[{'name':key['name'],'columns':[ids[n] for n in key['columns']],
        'validated':key['validated'],'deferrable':key['deferrable']} for key in metadata.get('unique_keys',[])]
    native={**metadata.get('native_metadata',{}),'engine':metadata.get('engine'),
        'indexes':metadata.get('indexes',[]),'foreign_keys':metadata.get('foreign_keys',[]),'checks':metadata.get('checks',[]),
        'columns':[{k:v for k,v in c.items() if k!='universal_type'} for c in metadata['columns']]}
    return {'connector_id':ident,'dataset_id':identity.id,'path':path,'name':metadata['name'],'kind':metadata['kind'],
        'columns':cols,'unique_keys':keys,'has_checks':bool(metadata.get('checks')),'native_metadata':native,
        'structure_digest':fingerprint([cols,keys,{k:v for k,v in native.items() if not (ident in {'greenplum','teradata','vertica','starrocks'} and k in {'estimated_rows','statistics','estimates','last_analyzed'})}])}


def ch_object(source_id,metadata):
    path=[['database',metadata['database']],['table',metadata['name']]]
    ident=DatasetIdentity(UUID(str(source_id)),'clickhouse',tuple(map(tuple,path)),metadata['kind'])
    columns=[]
    for c in metadata['columns']:
        t=c['universal_type'];columns.append({'id':'f_'+sha256(c['name'].encode()).hexdigest()[:24],
            'ordinal':c['position'],'name':c['name'],'data_type':runtime_type(t,text_utf8=c['type'] in {'String','Nullable(String)','LowCardinality(String)'}),
            'native_type':c['type'],'universal_type':asdict(t),'nullable':t.nullable,
            'has_default':bool(c['default_kind']),'identity':'','generated':'stored' if c['default_kind'] in {'MATERIALIZED','ALIAS'} else ''})
    native={k:metadata[k] for k in ('engine','sorting_key','partition_key','primary_key','primary_key_semantics')}
    return {'connector_id':'clickhouse','dataset_id':ident.id,'path':path,'name':metadata['name'],'kind':metadata['kind'],
        'columns':columns,'unique_keys':[],'has_checks':False,'native_metadata':native,'structure_digest':fingerprint([columns,native])}


def binding(source_id,revision,snapshot_id,index,obj):
    from dataflow_manager.pipelines.bindings import timestamp
    return {'format_version':2,'source_id':str(source_id),'source_revision':timestamp(revision),'snapshot_id':str(snapshot_id),
        'object_index':index,**{k:obj[k] for k in ('connector_id','dataset_id','path','name','kind','columns','unique_keys','has_checks','structure_digest')},
        **({'file_spec':obj['file_spec']} if 'file_spec' in obj else {}),
        **({'format':obj['format']} if 'format' in obj else {}),
        **({'storage_model':obj['native_metadata'].get('table_model'),'native_engine':obj['native_metadata'].get('engine')} if obj['connector_id'] in {'greenplum','teradata','vertica','starrocks'} else {})}


def arrow_columns(schema):
    import pyarrow as pa
    from .type_mapping import arrow_data_type
    result=[]
    for i,f in enumerate(schema):
        t=f.type;dtype='unsupported'
        if pa.types.is_boolean(t):dtype='boolean'
        elif pa.types.is_signed_integer(t):dtype='smallint' if t.bit_width<=16 else 'integer' if t.bit_width==32 else 'bigint'
        elif pa.types.is_unsigned_integer(t):dtype='integer' if t.bit_width<=16 else 'bigint' if t.bit_width==32 else 'numeric(20,0)'
        elif pa.types.is_decimal(t) and t.precision<=38 and 0<=t.scale<=12:dtype=f'numeric({t.precision},{t.scale})'
        elif pa.types.is_string(t):dtype='text'
        elif pa.types.is_date(t):dtype='date'
        elif pa.types.is_timestamp(t) and t.unit!='ns':dtype='timestamp('+str({'s':0,'ms':3,'us':6}[t.unit])+') '+('with time zone' if t.tz else 'without time zone')
        result.append({'id':'f_'+sha256(f.name.encode()).hexdigest()[:24],'ordinal':i+1,'name':f.name,'data_type':dtype,
            'native_type':str(t),'universal_type':asdict(arrow_data_type(t,nullable=f.nullable)),
            'nullable':f.nullable,'has_default':False,'identity':'','generated':''})
    return result


def file_schema(columns):
    import pyarrow as pa
    import re
    from .type_mapping import postgres_type
    from .datasets import arrow_type
    fields=[]
    for c in columns:
        # Arrow native uint widths are preserved for files; local runtime uses
        # exact DECIMAL(20,0) for UInt64 and checked integers before output.
        native=c.get('native_type','')
        temporal=re.fullmatch(r'timestamp\[(s|ms|us|ns)(?:, tz=([^\]]+))?\]',native)
        if native in ('int8','int16','int32','int64','uint8','uint16','uint32','uint64'):t=getattr(pa,native)()
        elif temporal:t=pa.timestamp(temporal[1],tz=temporal[2])
        elif native=='date64[ms]':t=pa.date64()
        elif native=='date32[day]':t=pa.date32()
        else:t=arrow_type(postgres_type(c['data_type'],nullable=c['nullable']))
        fields.append(pa.field(c['name'],t,nullable=c['nullable']))
    return pa.schema(fields)


def s3_object(source_id,connector,params):
    name=params['name'];fmt=params.get('format')
    if fmt not in ('parquet','csv','jsonl'):raise ConnectorError('invalid_configuration')
    is_prefix=name.endswith('/');native={};columns=params.get('columns');manifest=params.get('manifest_key')
    if is_prefix:
        if not connector.config.allows(name):raise ConnectorError('invalid_configuration')
        if manifest:
            objects,manifest_metadata=connector.manifest(manifest,name)
            native={'manifest':manifest_metadata,'objects':objects}
            if fmt=='parquet' and not columns:
                schema,_=connector.parquet_schema(objects[0]['key']);columns=arrow_columns(schema)
        if not columns:raise ConnectorError('invalid_configuration')
    elif fmt=='parquet':
        schema,native=connector.parquet_schema(name);columns=arrow_columns(schema)
    else:
        if not columns and params.get('sample_data_read') is True:
            from .formats import infer_sample
            sample=connector.sample(name)
            schema,warning=infer_sample(sample,fmt,explicit_data_read=True)
            columns=arrow_columns(schema);del sample
            native['schema_origin']='sample';native['schema_warning']=warning
        if not columns:raise ConnectorError('invalid_configuration')
        native.update(connector.metadata(name))
    if not columns:raise ConnectorError('unsupported_operation')
    normalized=[]
    for i,c in enumerate(columns):
        normalized.append({'id':'f_'+sha256(c['name'].encode()).hexdigest()[:24],'ordinal':i+1,'name':c['name'],
            'data_type':c['data_type'],'native_type':c.get('native_type',c['data_type']),
            'nullable':c.get('nullable',True),'has_default':False,'identity':'','generated':''})
        if 'universal_type' in c:normalized[-1]['universal_type']=c['universal_type']
    if is_prefix or fmt!='parquet' and native.get('schema_origin')!='sample':file_schema(normalized)
    path=[['bucket',connector.config.bucket],['prefix' if is_prefix else 'object',name]]
    if manifest:path.append(['manifest',manifest])
    kind='files' if is_prefix else 'object'
    identity=DatasetIdentity(UUID(str(source_id)),'s3',tuple(map(tuple,path)),kind)
    return {'connector_id':'s3','dataset_id':identity.id,'path':path,'name':name.rsplit('/',2)[-2] if is_prefix else name.rsplit('/',1)[-1],
        'kind':kind,'columns':normalized,'unique_keys':[],'has_checks':False,'format':fmt,
        'native_metadata':native,'structure_digest':fingerprint([normalized,{k:v for k,v in native.items() if k not in ('schema_origin','schema_warning')}])}


def compare_datasets(left,right):
    from dataflow_manager.pipelines.types import parse_type
    common={k for k in ('name','kind','columns') if k in left and k in right}
    unknown={k for k in ('name','kind','columns') if k not in common}
    described=[{c.get('name') for c in obj.get('columns',[]) if 'universal_type' in c} for obj in (left,right)]
    shared_descriptors=described[0]&described[1]
    nullable_unknown={c.get('name') for obj in (left,right) for c in obj.get('columns',[]) if c.get('nullability_known') is False}
    unknown.update('columns.'+str(n)+'.nullable' for n in nullable_unknown)
    unknown.update('columns.'+str(n)+'.universal_type' for n in described[0]^described[1])
    def columns(obj):
        result=[]
        for c in obj.get('columns',[]):
            value={k:c[k] for k in ('name','nullable') if k in c and not(k=='nullable' and c.get('name') in nullable_unknown)}
            for key in ('name','nullable','data_type'):
                if key not in c:unknown.add('columns.'+key)
            if not parse_type(c.get('data_type')).known:
                unknown.add('columns.'+str(c.get('name','?'))+'.type')
            else:value['data_type']=c['data_type']
            if c.get('name') in shared_descriptors:
                def canonical(t):
                    if type(t) is dict:return {k:canonical(v) for k,v in t.items() if k!='native'}
                    if isinstance(t,(list,tuple)):return [canonical(v) for v in t]
                    return t
                value['universal_type']=canonical(c['universal_type'])
                if c.get('name') in nullable_unknown:value['universal_type'].pop('nullable',None)
            result.append(value)
        return result
    changed=[k for k in common if (columns(left)!=columns(right) if k=='columns' else left[k]!=right[k])]
    return {'status':'modified' if changed else 'unknown' if unknown else 'unchanged','comparable_properties':sorted(common),'changed_fields':sorted(changed),
        'native_specific_properties':['native_metadata','columns.native_type'],'unknown_properties':sorted(unknown),
        'capabilities_not_evaluated':True}
