"""Connector boundaries around the established isolated local runtime.

PostgreSQL transactions keep their existing implementation. Other writers ask
for durable publication permission before their first irreversible effect.
"""
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from .sdk import ConnectorError,Operation
from .session import open_connector
from .metadata import ch_object,s3_object,file_schema,relational_object,relational_dataset
from .configuration import RELATIONAL_IDS,ANALYTICAL_IDS,TRANSACTIONAL_IDS
from dataflow_manager.execution.domain import ExecutionError


def inspect(source,binding,payload,*,target=False):
    with open_connector(source,payload) as connector:
        if binding['connector_id'] in RELATIONAL_IDS|ANALYTICAL_IDS:
            obj=relational_object(source['id'],connector.metadata(relational_dataset(binding)))
            if target and obj['kind'] not in {'table','partitioned_table'}:raise ExecutionError('target_forbidden')
        elif binding['connector_id']=='clickhouse':
            obj=ch_object(source['id'],connector.metadata(binding['name']))
            if target and obj['native_metadata']['engine']!='MergeTree':raise ExecutionError('unsupported_profile')
        else:
            path=dict(binding['path']);key=path.get('object',path.get('prefix'))
            obj=s3_object(source['id'],connector,{'name':key,'format':binding['format'],'columns':binding['columns'],'manifest_key':path.get('manifest')})
            if target and binding['kind']!='files':raise ExecutionError('target_forbidden')
        if obj['structure_digest']!=binding['structure_digest']:raise ExecutionError('schema_drift')
        return {'structure_digest':obj['structure_digest'],'permissions_checked':False,
            'write_strategy':('transactional_commit' if binding['connector_id'] in TRANSACTIONAL_IDS else 'batch_acknowledgement' if binding['connector_id']=='clickhouse' else 'asynchronous_load' if binding['connector_id']=='starrocks' else 'manifest_publication')}


def read_batches(source,binding,attrs,payload,control,limits):
    if source.get('read_enabled') is not True:raise ExecutionError('source_unavailable')
    from dataflow_manager.execution.values import bounded,target_value
    fields=tuple(a['name'] for a in attrs)
    with open_connector(source,payload) as connector:
        if binding['connector_id'] in RELATIONAL_IDS|ANALYTICAL_IDS:
            control.register(connector)
            batches=connector.read_batches(relational_dataset(binding),fields,batch_rows=limits.batch_rows)
        elif binding['connector_id']=='clickhouse':
            batches=connector.read_batches(binding['name'],fields,batch_rows=limits.batch_rows)
        else:
            from .formats import read_batches as files
            path=dict(binding['path'])
            obj=s3_object(source['id'],connector,{'name':path.get('object',path.get('prefix')),'format':binding['format'],
                'columns':binding['columns'],'manifest_key':path.get('manifest')})
            if obj['structure_digest']!=binding['structure_digest']:raise ExecutionError('schema_drift')
            objects=obj['native_metadata'].get('objects') if 'manifest' in path else [{'key':path['object'],**obj['native_metadata']}] if 'object' in path else None
            if objects is None:raise ExecutionError('unsupported_profile')
            def file_batches():
                for item in objects:
                    control.check();local=control.directory/('extract_'+uuid4().hex)
                    connector.download(item['key'],local,max_bytes=min(268435456,limits.disk_mb*1024**2),expected=item)
                    try:
                        for batch in files(local,binding['format'],file_schema(binding['columns']),batch_rows=limits.batch_rows):
                            yield batch.select(list(fields)).to_pylist()
                    finally:local.unlink()
            batches=file_batches()
        for batch in batches:
            control.check();output=[];size=0
            for row in batch:
                values=[row[n] for n in fields] if isinstance(row,dict) else list(row)
                for i,(v,a) in enumerate(zip(values,attrs)):
                    if isinstance(v,bytes) and a['data_type']=='text':
                        try:values[i]=v.decode('utf-8','strict')
                        except UnicodeError:raise ExecutionError('conversion_error') from None
                checked=tuple(target_value(v,a) for v,a in zip(values,attrs))
                n=bounded(checked,limits,ascii_text=not payload['specification']['physical_plan'].get('unicode_projection',False))
                if output and size+n>limits.batch_bytes:yield output,size;output=[];size=0
                output.append(checked);size+=n
            if output:yield output,size


def load(source,target,db,plan,payload,control,outcome):
    if target['binding']['connector_id'] in TRANSACTIONAL_IDS:
        from .relational_runtime import load_transaction
        return load_transaction(source,target,db,plan,payload,control,outcome)
    if target['binding']['connector_id']=='starrocks':
        from .analytical_runtime import load_published
        return load_published(source,target,db,plan,payload,control,outcome)
    from dataflow_manager.execution.runtime import _batch_cursor,ident
    from dataflow_manager.execution.planner import table
    from dataflow_manager.execution.values import target_value
    from dataflow_manager.execution.domain import Limits
    limits=Limits.parse(plan['limits']);binding=target['binding'];node=target['node_id'];attrs=plan['schemas'][target['mapping_node']]
    effect={'strategy':target['publication_strategy'],'acknowledged_rows':0,'created_objects':[],
        'published_objects':[],'partial':False,'unknown':False,'cleanup_confirmed':None,'pending_uploads':[]}
    outcome.update(state='LOADING',effects=effect);control.send({'type':'target',**outcome})
    outcome['state']='COMMITTING';control.send({'type':'target',**outcome})
    control.permission('commit_intent',node)
    cursor=db.cursor().execute('SELECT * FROM '+ident(table('target:'+node)))
    connector=None
    def progress(checkpoint=False):
        control.send({'type':'target',**outcome})
        if checkpoint:control.permission('checkpoint',node)
    try:
        connector=open_connector(source,payload)
        def batches():
            for rows,_ in _batch_cursor(cursor,limits,control):
                values=[tuple(target_value(v,a) for v,a in zip(row,attrs)) for row in rows]
                yield values
        if binding['connector_id']=='clickhouse':
            native=connector.metadata(binding['name']);types={c['name']:c['universal_type'] for c in native['columns']}
            def native_batches():
                from .datasets import TypeKind
                for rows in batches():
                    normalized=[]
                    for row in rows:
                        converted=[]
                        for v,a in zip(row,attrs):
                            t=types[a['name']]
                            if v is not None and t.kind in (TypeKind.INT,TypeKind.UINT):
                                if isinstance(v,Decimal) and v!=v.to_integral_value():raise ExecutionError('conversion_error')
                                v=int(v);low=0 if t.kind is TypeKind.UINT else -(2**(t.bits-1));high=2**t.bits if t.kind is TypeKind.UINT else 2**(t.bits-1)
                                if not low<=v<high:raise ExecutionError('conversion_error')
                            converted.append(v)
                        normalized.append(tuple(converted))
                    yield normalized
            def ack(count,submitted):
                effect['acknowledged_rows']=count;outcome['rows_transferred']=submitted;progress(True)
            actual=connector.write_batches(binding['name'],tuple(a['name'] for a in attrs),native_batches(),
                Operation(write_granted=True,confirmed=True,mode='append',privileges=frozenset({'insert'})),on_ack=ack)
            effect['unknown']=actual.unknown;effect['partial']=actual.partial
            outcome['rows_transferred']=actual.submitted_rows
            outcome['state']='IN_DOUBT' if actual.unknown else 'ACKNOWLEDGED'
        else:
            from .formats import write_batch
            import pyarrow as pa
            prefix=dict(binding['path'])['prefix']+payload['run_id']+'/'+node+'/'
            def journal(key,upload,phase):
                effect['pending_uploads']=[u for u in effect['pending_uploads'] if u['key']!=key]
                if phase in ('intent','created'):effect['pending_uploads'].append({'key':key,'upload_id':upload})
                effect['cleanup_confirmed']=not effect['pending_uploads'];progress()
                # The intent precedes CreateMultipartUpload. A lost create
                # response is recoverable by listing this exact owned key.
                control.permission('checkpoint',node)
            connector.upload_journal=journal
            # Verify conditional create on a unique owned canary after explicit
            # run permission. Never probe overwrite behavior on user objects.
            canary=prefix+'_conditional_probe';connector._key(canary)
            try:connector._call('put_object',Key=canary,Body=b'v1',IfNoneMatch='*')
            except ConnectorError:raise ConnectorError('unknown_write_result') from None
            effect['created_objects'].append(canary);progress(True)
            try:connector._call('put_object',Key=canary,Body=b'v2',IfNoneMatch='*')
            except ConnectorError as error:
                if error.code!='object_exists':raise
            else:raise ExecutionError('unsupported_profile')
            operation=Operation(write_granted=True,confirmed=True,mode='create',format=binding['format'],
                privileges=frozenset({'put_object'}),conditional_create_verified=True)
            # PutObject support does not prove conditional multipart completion.
            # Probe that independently on the same unique owned canary, never
            # on a user object, before publishing any result part.
            probe_file=control.directory/('conditional_'+uuid4().hex)
            with open(probe_file,'xb') as stream:stream.write(b'v2')
            try:
                try:connector.put_new(canary,probe_file,operation,multipart_threshold=1,cancel=control.check)
                except ConnectorError as error:
                    if error.code!='object_exists':raise
                else:raise ExecutionError('unsupported_profile')
            finally:probe_file.unlink()
            objects=[];schema=file_schema(binding['columns'])
            for i,rows in enumerate(batches()):
                if i>=250:raise ExecutionError('resource_limit')
                local=control.directory/('publish_'+uuid4().hex)
                # Schema mapping follows explicit target field order.
                dictionaries=[dict(zip((a['name'] for a in attrs),row)) for row in rows]
                batch=pa.RecordBatch.from_pylist(dictionaries,schema=schema)
                write_batch(local,batch,binding['format']);control.check()
                obj=connector.put_new(prefix+f'part-{i:05d}.'+binding['format'],local,operation,cancel=control.check)
                objects.append(obj);effect['created_objects'].append(obj['key'])
                outcome['rows_transferred']+=len(rows);effect['acknowledged_rows']+=len(rows);progress(True);local.unlink()
            if not objects:
                # Empty results still have an explicit schema-bearing data file.
                local=control.directory/('publish_'+uuid4().hex);write_batch(local,pa.RecordBatch.from_pylist([],schema=schema),binding['format'])
                objects.append(connector.put_new(prefix+'part-00000.'+binding['format'],local,operation,cancel=control.check))
                effect['created_objects'].append(objects[-1]['key']);local.unlink()
            published=connector.publish(prefix,objects,control.directory/('manifest_'+uuid4().hex),operation)
            effect['created_objects'].append(prefix+'_manifest.json');effect['published_objects']=list(published.published_objects)
            effect['cleanup_confirmed']=published.cleanup_confirmed;outcome['state']='PUBLISHED'
        control.send({'type':'target',**outcome})
        if outcome['state'] in ('ACKNOWLEDGED','PUBLISHED'):control.permission('outcome',node)
        else:raise ExecutionError('commit_unknown')
    except BaseException as error:
        if outcome['state'] not in ('ACKNOWLEDGED','PUBLISHED','IN_DOUBT'):
            effect['partial']=bool(effect['acknowledged_rows'] or effect['created_objects'])
            effect['unknown']=isinstance(error,ConnectorError) and error.code=='unknown_write_result'
            outcome['state']='IN_DOUBT' if effect['unknown'] else 'PARTIAL_EFFECTS' if effect['partial'] else 'NO_EFFECT'
            control.send({'type':'target',**outcome})
        raise
    finally:
        control.committing=False;cursor.close()
        if connector is not None:connector.close()


def read_plan(source,stage,payload,control,limits):
    """Only a compiler-proven native stage, never arbitrary imported SQL."""
    from dataflow_manager.execution.values import bounded,target_value
    if source['connector_id']!='greenplum' or stage.get('proof_profile')!='gp7_exact_scalar_C_collation_v1':raise ExecutionError('unsupported_profile')
    with open_connector(source,payload) as connector:
        control.register(connector);attrs=stage['output_schema']
        for rows in connector.read_plan(stage['sql'],stage['parameters'],attrs,batch_rows=limits.batch_rows):
            batch=[];size=0
            for row in rows:
                values=tuple(target_value(v,a) for v,a in zip(row,attrs));n=bounded(values,limits,ascii_text=False)
                if batch and size+n>limits.batch_bytes:yield batch,size;batch=[];size=0
                batch.append(values);size+=n
            if batch:yield batch,size
