"""Create-only per-run parts. The final manifest is the publication acknowledgement."""
from uuid import uuid4
from .file_dataset import encoded,require,verify
from .formats import write_batch
from .metadata import file_schema
from .storage import MAX_FILE, MAX_FILES, MAX_TOTAL, parts


def publish(storage,binding,prefix,batches,attrs,control,effect,outcome,progress,operation=None):
    import pyarrow as pa
    spec=binding.get('file_spec',{})
    if spec:verify(storage,binding,target=True)
    schema=file_schema(binding['columns'])
    names=[a['name'] for a in attrs]
    directories=set()
    objects=[]
    total=0
    def part(group,rows):
        nonlocal total
        require(len(objects)<MAX_FILES,'resource_limit')
        key=prefix+group+f"part-{len(objects):05d}."+binding['format']
        if spec:parts(key)
        local=control.directory/uuid4().hex
        try:
            control.check()
            batch=pa.RecordBatch.from_pylist(rows,schema=schema)
            write_batch(local,batch,binding['format'],options=spec.get('options'))
            total+=local.stat().st_size
            require(local.stat().st_size<=MAX_FILE and total<=MAX_TOTAL,'resource_limit')
            if operation:
                item=storage.put_new(key,local,operation,cancel=control.check)
            else:
                # A directory may have been created even if the first part fails.
                effect['partial']=True
                folder=key.rpartition('/')[0]
                if binding.get('connector_id') in ('sftp','hdfs'):
                    components=folder.split('/')
                    for depth in range(1,len(components)+1):
                        parent='/'.join(components[:depth])
                        if parent in directories:continue
                        try:storage.mkdir(parent)
                        except Exception:
                            if not storage.stat(parent)['directory']:raise
                        directories.add(parent)
                else:storage.mkdir(folder)
                item=storage.put(key,local,cancel=control.check)
            objects.append(item)
            effect['created_objects'].append(key)
            outcome['rows_transferred']+=len(rows)
            effect['acknowledged_rows']+=len(rows)
            if 'file_metrics' in effect:
                effect['file_metrics'].update(files=len(objects),bytes_written=total)
            progress(True)
        finally:local.unlink(missing_ok=True)

    for rows in batches:
        groups={}
        for row in rows:
            record=dict(zip(names,row,strict=True))
            group=''.join(f'{key}={encoded(record[key])}/' for key in spec.get('partition_columns',[]))
            groups.setdefault(group,[]).append(record)
            require(len(groups)+len(objects)<=MAX_FILES,'resource_limit')
        for group,values in groups.items():
            limit=spec.get('max_rows_per_file',len(values))
            require(len(objects)+(len(values)+limit-1)//limit<=MAX_FILES,'resource_limit')
            for start in range(0,len(values),limit):
                part(group,values[start:start+limit])
    if not objects:part('',[])
    control.check()
    local=control.directory/uuid4().hex
    try:
        if operation:
            result=storage.publish(prefix,objects,local,operation)
            effect['cleanup_confirmed']=result.cleanup_confirmed
        else:
            from .worker import bounded_json
            from .sdk import ConnectorError
            try:raw=bounded_json(dict(format_version=1,state='published',objects=objects),262144)
            except ValueError:raise ConnectorError('resource_limit') from None
            with local.open('xb') as f:f.write(raw)
            storage.put(prefix+'_manifest.json',local,cancel=control.check)
            effect['cleanup_confirmed']=True
        effect['published_objects']=[i.get('path',i.get('key')) for i in objects]
        effect['created_objects'].append(prefix+'_manifest.json')
        effect['partial']=False
        outcome['state']='PUBLISHED'
    finally:local.unlink(missing_ok=True)
