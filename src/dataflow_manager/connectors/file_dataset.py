"""Fixed file sets. Directory discovery is bounded and repeated at admission and read."""
from base64 import urlsafe_b64encode, urlsafe_b64decode
from contextlib import contextmanager, nullcontext
from fnmatch import fnmatchcase
from hashlib import sha256
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from dataflow_manager.security.owned_workspace import operation_path
from .datasets import DatasetIdentity
from .formats import REGISTRY, validate_options, discover_schema, read_batches, list_sheets
from .metadata import fingerprint, arrow_columns, file_schema
from .sdk import ConnectorError
from .storage import STORES, MAX_FILES, MAX_FILE, MAX_TOTAL, parts


def require(condition,code='invalid_configuration'):
    if not condition:raise ConnectorError(code)


def encoded(value):
    if value is None:return '__HIVE_DEFAULT_PARTITION__'
    text=str(value)
    if re.fullmatch('[A-Za-z0-9-]+',text):return text
    return '_b64_'+urlsafe_b64encode(text.encode()).decode().rstrip('=')


def partitions(path):
    result={}
    for name in parts(path)[:-1]:
        if '=' not in name:continue
        key,value=name.split('=',1)
        require(key not in result)
        if value=='__HIVE_DEFAULT_PARTITION__':value=None
        elif value.startswith('_b64_'):
            try:
                decoded=urlsafe_b64decode(value[5:]+'===').decode()
                require(encoded(decoded)==value)
                value=decoded
            except ValueError:raise ConnectorError('invalid_configuration') from None
        result[key]=value
    return result


def validate_spec(spec,fmt,backend):
    if type(spec) is dict and 'lakehouse_spec' in spec:
        from .iceberg import validate
        require(backend=='local_fs' and fmt=='parquet' and
                spec==dict(lakehouse_spec=spec['lakehouse_spec'],options={},partition_filters={}))
        validate(spec['lakehouse_spec'])
        return
    require(backend in STORES and type(spec) is dict and set(spec)-{'max_rows_per_file','hdfs_selection'}=={
        'version','files','options','partition_columns','partition_filters','pattern','manifest_key'})
    require(type(spec['version']) is int and spec['version']==1)
    require(type(spec['options']) is dict)
    validate_options(fmt,spec['options'])
    files=spec['files']
    require(type(files) is list and len(files)<=MAX_FILES and len(set(files))==len(files))
    for key in files:parts(key)
    if 'hdfs_selection' in spec:
        selection = spec['hdfs_selection']
        require(backend == 'hdfs' and 'max_rows_per_file' not in spec)
        require(type(selection) is dict and set(selection) == {'snapshot_id','indices','partitions','bytes'})
        from dataflow_manager.api.schemas import validate_source_id
        validate_source_id(selection['snapshot_id'])
        indices = selection['indices']
        require(type(indices) is list and 0 < len(indices) <= MAX_FILES)
        require(all(type(i) is int and 0 <= i < MAX_FILES for i in indices))
        require(sorted(set(indices)) == indices)
        require(type(selection['partitions']) is int and 1 <= selection['partitions'] <= len(indices))
        require(type(selection['bytes']) is int and 0 <= selection['bytes'] <= MAX_TOTAL)
    if 'max_rows_per_file' in spec:
        limit=spec['max_rows_per_file']
        require(type(limit) is int and 1<=limit<=10000)
        require(not files and not spec['pattern'] and not spec['manifest_key'])
    cols=spec['partition_columns']
    require(type(cols) is list and len(cols)<=8 and len(set(cols))==len(cols))
    require(all(re.fullmatch('[A-Za-z_][A-Za-z_0-9]{0,62}',c) for c in cols))
    filters=spec['partition_filters']
    require(type(filters) is dict and filters.keys()<=set(cols))
    require(all(v is None or type(v) is str and len(v)<=255 for v in filters.values()))
    if spec['pattern'] is not None:
        require(not files and not spec['manifest_key'] and re.fullmatch(r'[A-Za-z0-9_.*?-]{1,128}',spec['pattern']) and '**' not in spec['pattern'])
    if spec['manifest_key'] is not None:
        require(not files and type(spec['manifest_key']) is str)
        parts(spec['manifest_key'])


def listing(storage,backend,prefix,limit=100,cursor=None):
    if backend=='s3':return storage.discover(prefix=prefix,cursor=cursor,limit=limit)
    entries=storage.list((prefix or '').removesuffix('/'))
    require(cursor is None or re.fullmatch('[0-9]{1,3}',cursor))
    offset=int(cursor or 0)
    return {'items':entries[offset:offset+limit],'cursor':str(offset+limit) if offset+limit<len(entries) else None}


def discover(storage,backend,prefix,pattern):
    stack=[prefix]
    found=[]
    for _ in range(64):
        if not stack:return sorted(found)
        current=stack.pop()
        require(current.count('/')<=12,'resource_limit')
        page=listing(storage,backend,current,500)
        require(not page.get('cursor'),'resource_limit')
        stack.extend(page.get('prefixes',[]))
        for item in page['items']:
            key=item.get('key',item.get('path'))
            if item.get('directory'):stack.append(key+'/')
            elif fnmatchcase(key.rsplit('/',1)[-1],pattern):found.append(key)
        require(len(stack)<=64 and len(found)<=MAX_FILES,'resource_limit')
    require(not stack,'resource_limit')
    return sorted(found)


def _staging_directory():
    path = operation_path()
    return nullcontext(path) if path is not None else TemporaryDirectory()


@contextmanager
def staged(storage,backend,info,*,directory,cancel,limit=MAX_FILE):
    # The connector worker has exactly one staged file at a time.
    path = Path(directory) / ('stage' if directory == operation_path() else uuid4().hex)
    require(not os.path.lexists(path), 'cleanup_failed')
    try:
        storage.download(info.get('key',info.get('path')),path,max_bytes=limit,expected=info,cancel=cancel)
    except FileExistsError:
        # Exclusive open failed. Never unlink the other writer's file.
        raise ConnectorError('cleanup_failed') from None
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    identity = path.lstat()
    try:
        yield path
    finally:
        require(os.path.samestat(identity, path.lstat()), 'cleanup_failed')
        path.unlink()


def describe(storage,backend,name,spec,fmt):
    validate_spec(spec,fmt,backend)
    parts(name.removesuffix('/'))
    if backend=='s3':storage._key(name)
    files=spec['files']
    if spec['pattern']:
        require(name.endswith('/'))
        files=discover(storage,backend,name,spec['pattern'])
    manifest=spec['manifest_key']
    if manifest:
        require(name.endswith('/') and manifest.startswith(name))
        if backend=='s3':
            records,_=storage.manifest(manifest,name)
            files=[item['key'] for item in records]
        else:
            with _staging_directory() as temp, staged(storage,backend,storage.stat(manifest),directory=temp,cancel=lambda:None,limit=262144) as path:
                from .formats import strict_json
                value=strict_json(path.read_bytes())
                require(value['state']=='published' and value['format_version']==1)
                records=value['objects']
                files=[item['path'] for item in records]
        require(all(key.startswith(name) for key in files))
        require(files and len(files)<=MAX_FILES)
    require(len(files)<=MAX_FILES and len(set(files))==len(files))
    if not files:
        require(name.endswith('/') and not manifest and not spec['pattern'] and not spec['partition_filters'])
        return [],[]
    selected=[]
    inventory=[]
    size=0
    for i,key in enumerate(files):
        parts(key)
        info=storage.metadata(key) if backend=='s3' else storage.stat(key)
        require(not info.get('directory') and 0<=info['size']<=min(MAX_FILE,REGISTRY[fmt].max_bytes),'resource_limit')
        if manifest:require(all(info.get(k)==v for k,v in records[i].items()),'schema_drift')
        size+=info['size']
        require(size<=MAX_TOTAL,'resource_limit')
        values=partitions(key)
        require(set(spec['partition_columns'])<=values.keys())
        inventory.append(info)
        if 'hdfs_selection' in spec and i not in spec['hdfs_selection']['indices']:
            continue
        if all(values[k]==v for k,v in spec['partition_filters'].items()):selected.append(info)
    if 'hdfs_selection' in spec:
        subset = spec['hdfs_selection']
        require(len(selected) == len(subset['indices']) and
                sum(item['size'] for item in selected) == subset['bytes'], 'schema_drift')
    require(selected)
    return inventory,selected


def file_object(source,storage,params,operation):
    backend=source['connector_id']
    name=params['name']
    fmt=params.get('format') or ('xlsx' if operation=='sheets' else None)
    spec={k:params.get(k) for k in ('pattern','manifest_key')}
    spec.update(version=1,options=params.get('options',{}),partition_columns=params.get('partition_columns',[]),
                partition_filters=params.get('partition_filters',{}),files=params.get('files') or ([] if name.endswith('/') else [name]))
    if params.get('max_rows_per_file') is not None:
        require(operation=='metadata' and name.endswith('/'))
        spec['max_rows_per_file']=params['max_rows_per_file']
    inventory,selected=describe(storage,backend,name,spec,fmt)
    columns=params.get('columns')
    origin='explicit'
    if not columns or operation!='metadata':
        require(selected and (operation!='metadata' or params.get('sample_data_read') is True))
        with _staging_directory() as temp, staged(storage,backend,selected[0],directory=temp,cancel=lambda:None,
                limit=8*1024**2 if operation!='metadata' else MAX_FILE) as path:
            if operation=='sheets':
                require(fmt=='xlsx')
                return {'sheets':list_sheets(path)}
            if not columns:
                columns=arrow_columns(discover_schema(path,fmt,spec['options']))
                origin='embedded' if REGISTRY[fmt].embedded else 'sample'
            if operation=='preview':
                batch=next(iter(read_batches(path,fmt,file_schema(columns),batch_rows=20,options=spec['options'])),None)
                from .worker import bounded_json
                rows = []
                remaining = 65536 - 2  # JSON list brackets, default comma + space
                for index in range(min(20, batch.num_rows if batch is not None else 0)):
                    item = batch.slice(index, 1).to_pylist()[0]
                    row = {k: None if v is None else str(v) for k, v in item.items()}
                    if rows:
                        remaining -= 2
                    try:
                        remaining -= len(bounded_json(row, remaining, separators=None))
                    except ValueError:
                        raise ConnectorError('resource_limit') from None
                    rows.append(row)
                return {'rows':rows}
    require(1<=len(columns)<=128 and len({c['name'] for c in columns})==len(columns))
    normalized=[dict(c,id='f_'+sha256(c['name'].encode()).hexdigest()[:24],ordinal=i+1,
                     native_type=c.get('native_type',c['data_type']),has_default=False,identity='',generated='') for i,c in enumerate(columns)]
    file_schema(normalized)
    if not inventory:
        require(set(spec['partition_columns'])<={c['name'] for c in normalized})
        require(not partitions(name+'part'))
        require(not set(spec['options']) & {'header_row','min_column','max_column','max_row'})
    else:
        require(not spec['options'].get('spreadsheet_safe'))
    kind='files' if not inventory else 'partitioned_dataset' if len(inventory)>1 or spec['partition_columns'] else 'object'
    path=[['bucket',storage.config.bucket]] if backend=='s3' else []
    path.append(['prefix' if name.endswith('/') else 'object',name])
    path.append(['selection',fingerprint([spec['files'],spec['pattern'],spec['manifest_key'],spec['partition_filters'],spec['options'].get('sheet')])])
    identity=DatasetIdentity(UUID(str(source['id'])),backend,tuple(map(tuple,path)),kind)
    return dict(connector_id=backend,dataset_id=identity.id,path=path,name=name.rstrip('/').split('/')[-1],
                kind=kind,columns=normalized,unique_keys=[],has_checks=False,format=fmt,file_spec=spec,
                native_metadata=dict(**({'inventory_complete':True} if backend=='hdfs' and inventory else {}),schema_origin=origin,objects=inventory,partitions=[partitions(i.get('key',i.get('path'))) for i in inventory],
                                     selected_files=len(selected),schema_fingerprint=fingerprint(normalized)),
                structure_digest=fingerprint([fmt,normalized,spec,inventory]))


def verify(storage,binding,target=False):
    path=dict(binding['path'])
    spec=binding['file_spec']
    inventory,selected=describe(storage,binding['connector_id'],path.get('object',path.get('prefix')),spec,binding['format'])
    require(target==bool(not inventory) and target==(binding['kind']=='files'),'write_forbidden')
    require(fingerprint([binding['format'],binding['columns'],spec,inventory])==binding['structure_digest'],'schema_drift')
    return selected


def batches(storage,binding,control,limits,fields):
    expanded=0
    for info in verify(storage,binding):
        control.check()
        with staged(storage,binding['connector_id'],info,directory=control.directory,cancel=control.check,
                    limit=min(MAX_FILE,limits.disk_mb*1024**2)) as path:
            if hasattr(control,'file_stats'):
                control.file_stats['files_read']+=1
                control.file_stats['bytes_read']+=info['size']
            projected=binding['format'] in ('parquet','orc') and all('.' not in c['name'] for c in binding['columns'])
            for batch in read_batches(path,binding['format'],file_schema(binding['columns']),columns=fields if projected else None,
                                      batch_rows=limits.batch_rows,options=binding['file_spec']['options']):
                control.check()
                expanded+=batch.nbytes
                require(expanded<=MAX_TOTAL,'resource_limit')
                # Avoid one full to_pydict alongside the complete list of rows.
                # Preserve the original batch boundary for downstream publication.
                projected_batch = batch.select(list(fields))
                yield [row for start in range(0, batch.num_rows, 128)
                       for row in projected_batch.slice(start, 128).to_pylist()]
    verify(storage,binding)
