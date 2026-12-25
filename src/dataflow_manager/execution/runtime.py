"""Bounded extraction/materialization/transformation, then atomic per-Target load."""
from decimal import Decimal
import os
from pathlib import Path
import time

import duckdb
import psycopg

from dataflow_manager.pipelines.compiler import _alias,quote_identifier
from dataflow_manager.pipelines.types import parse_type
from dataflow_manager.security.resource_limits import peak_rss_bytes
from .domain import ExecutionError,Limits,terminal_outcome
from .external import connect,begin,inspect,relation,driver_error
from .planner import local_query,table
from .profile import local_type
from .values import bounded,to_local,target_value


def ident(value):return quote_identifier(value)


def connection_store(directory,limits):
    path=Path(directory)
    db=duckdb.connect(str(path/'runtime.duckdb'),config={
        'threads':str(limits.threads),'memory_limit':f'{limits.memory_mb}MiB',
        'max_temp_directory_size':f'{limits.disk_mb}MiB','temp_directory':str(path/'spill'),
        'autoload_known_extensions':'false',
        'autoinstall_known_extensions':'false','allow_community_extensions':'false','allow_unsigned_extensions':'false',
        'error_on_division_by_zero':'true'})
    db.execute('SET enable_progress_bar = false')
    db.execute('SET enable_external_access = false')
    db.execute('SET lock_configuration = true')
    return db


def _insert(db,name,schemas,rows,*,numeric_text=False):
    if not rows:return
    # One bounded batch becomes typed arrays, never a full DataFrame/dataset.
    types=['VARCHAR' if numeric_text and parse_type(a['data_type']).base=='numeric' else local_type(a['data_type']) for a in schemas]
    arrays=[list(values) for values in zip(*[to_local(row,schemas,numeric_text=numeric_text) for row in rows])]
    sql='INSERT INTO '+ident(name)+' SELECT '+','.join('unnest(?::'+t+'[])' for t in types)
    db.execute(sql,arrays)


def _batch_cursor(cursor,limits,control,*,ascii_text=False,on_read=None):
    batch=[];size=0
    while True:
        control.check();rows=cursor.fetchmany(min(128,limits.batch_rows))
        if not rows:break
        if on_read is not None:on_read(len(rows))
        for row in rows:
            n=bounded(row,limits,ascii_text=ascii_text)
            if batch and (len(batch)>=limits.batch_rows or size+n>limits.batch_bytes):
                yield batch,size;batch=[];size=0
            batch.append(row);size+=n
    if batch:yield batch,size


def probe(payload,control):
    plan=payload['specification']['physical_plan'];definition=payload['specification']['definition']
    sources=payload['sources'];objects={}
    by_id={n['id']:n for n in definition['nodes']}
    for source_id in sorted(sources):
        if sources[source_id].get('connector_id') in ('clickhouse','s3','local_fs','sftp','hdfs','oracle','mssql','mysql','mariadb','greenplum','teradata','vertica','starrocks'):
            from dataflow_manager.connectors.runtime import inspect as inspect_dataset
            for node in definition['nodes']:
                b=node['config'].get('binding')
                if b and b['source_id']==source_id and node['type'] in ('Source','Target'):
                    objects[node['id']]=inspect_dataset(sources[source_id],b,payload,target=node['type']=='Target')
            continue
        connection=connect(sources[source_id],payload,control)
        try:
            begin(connection)
            for node in definition['nodes']:
                b=node['config'].get('binding')
                if node['type']!='Source' or b['source_id']!=source_id:continue
                control.check();objects[node['id']]=inspect(connection,b,local=plan['strategy']=='local')
            connection.execute('ROLLBACK')
            # Target readiness opens a read-write transaction solely to hold the
            # same relation lock as load; it does not issue DML.
            for target in plan['targets']:
                if target['binding']['source_id']!=source_id:continue
                begin(connection,read_only=False)
                try:objects[target['node_id']]=inspect(connection,target['binding'],target=target,local=target['mode']=='upsert')
                finally:connection.execute('ROLLBACK')
        finally:connection.close()
    return {'ready':True,'objects':objects,'checked_at_unix':int(time.time()),'record_values_returned':False}


def execute(payload,control,*,exchange=None):
    spec=payload['specification'];plan=spec['physical_plan'];definition=spec['definition'];limits=Limits.parse(plan['limits'])
    outcomes={t['node_id']:{'node_id':t['node_id'],'state':'NOT_STARTED','rows_transferred':0,'rows_committed':None} for t in plan['targets']}
    db=None
    objects=payload.get('readiness',{}).get('objects',{})
    node_types={n['id']:n['type'] for n in definition['nodes']}
    stage_rows={};metrics={'rows_read':0,'rows_transferred':0,'rows_committed':0,'batches':0,'peak_batch_rows':0,'peak_batch_bytes':0};last_metrics=0
    def stage_event(stage,state,rows=None):
        control.send({'type':'stage','stage_id':stage['id'],'state':state,'rows':rows,'grouped':len(stage['nodes'])>1})
    try:
        remote=spec.get('distributed')
        if remote is not None or exchange is not None:
            if not remote or exchange is None:
                raise ExecutionError('resource_limit')
            exchange.preflight(spec,payload['run_id'])
        db=connection_store(control.directory,limits);control.duck=db
        # All SQL read stages of a registered connection share one Source TX.
        for source_id in plan['source_ids']:
            if payload['sources'][source_id].get('connector_id') in ('clickhouse','s3','local_fs','sftp','hdfs','oracle','mssql','mysql','mariadb','greenplum','teradata','vertica','starrocks'):
                from dataflow_manager.connectors.runtime import read_batches,read_plan,inspect as inspect_dataset
                for stage in plan['stages']:
                    if stage.get('source_id')!=source_id:continue
                    native_plan=stage.get('kind')=='greenplum_pushdown'
                    if native_plan:
                        for n in definition['nodes']:
                            if n['type']=='Source' and n['config']['binding']['source_id']==source_id:
                                inspect_dataset(payload['sources'][source_id],n['config']['binding'],payload)
                        binding=None
                    else:
                        binding=next(n for n in definition['nodes'] if n['id']==stage['id'])['config']['binding']
                        inspect_dataset(payload['sources'][source_id],binding,payload)
                    control.check();stage_event(stage,'RUNNING');attrs=stage['output_schema'];name=table(stage['id'])
                    db.execute('CREATE TABLE '+ident(name)+' ('+','.join(ident(_alias(a['id']))+' '+local_type(a['data_type']) for a in attrs)+')')
                    count=0
                    if stage.get('file_plan'):
                        control.file_stats={'files_read':0,'bytes_read':0}
                    batches=read_plan(payload['sources'][source_id],stage,payload,control,limits) if native_plan else read_batches(payload['sources'][source_id],binding,attrs,payload,control,limits)
                    for batch,size in batches:
                        if stage.get('file_plan'):
                            for key,number in control.file_stats.items():
                                metrics[key]=metrics.get(key,0)+number
                                control.file_stats[key]=0
                        _insert(db,name,attrs,batch);count+=len(batch);metrics['rows_read']+=len(batch);metrics['batches']+=1
                        metrics['peak_batch_rows']=max(metrics['peak_batch_rows'],len(batch));metrics['peak_batch_bytes']=max(metrics['peak_batch_bytes'],size)
                        control.send({'type':'metrics',**metrics})
                    if stage.get('file_plan'):
                        # Schema-only files may return no row batch.
                        for key,number in control.file_stats.items():
                            metrics[key]=metrics.get(key,0)+number
                        del control.file_stats
                    stage_rows[stage['id']]=count;stage_event(stage,'SUCCEEDED',count)
                continue
            connection=connect(payload['sources'][source_id],payload,control)
            try:
                begin(connection)
                for node in definition['nodes']:
                    b=node['config'].get('binding')
                    if node['type']=='Source' and b['source_id']==source_id:
                        inspect(connection,b,local=plan['strategy']=='local',expected_oid=objects.get(node['id'],{}).get('oid'))
                for stage in plan['stages']:
                    if stage.get('source_id')!=source_id:continue
                    control.check();stage_event(stage,'RUNNING');attrs=stage['output_schema'];name=table(stage['id']);textnum=stage['numeric_storage']=='exact_decimal_text'
                    types=['VARCHAR' if textnum and parse_type(a['data_type']).base=='numeric' else local_type(a['data_type']) for a in attrs]
                    db.execute('CREATE TABLE '+ident(name)+' ('+','.join(ident(_alias(a['id']))+' '+t for a,t in zip(attrs,types))+')')
                    count=0
                    with connection.cursor(name='dfm_execution_extract') as cursor:
                        cursor.execute(stage['sql'],stage['parameters'] or None)
                        def received(number):metrics['rows_read']+=number
                        for batch,size in _batch_cursor(cursor,limits,control,ascii_text=plan['strategy']=='local' and not plan.get('unicode_projection',False),on_read=received):
                            if textnum:
                                # Pushdown Mapping outputs retain expression
                                # types. Validate BEFORE Duck typed insertion:
                                # otherwise Decimal -> INTEGER can round first.
                                batch=[tuple(target_value(v,a) for v,a in zip(row,attrs)) for row in batch]
                            _insert(db,name,attrs,batch,numeric_text=textnum);count+=len(batch);metrics['batches']+=1
                            metrics['peak_batch_rows']=max(metrics['peak_batch_rows'],len(batch));metrics['peak_batch_bytes']=max(metrics['peak_batch_bytes'],size)
                            if time.monotonic()-last_metrics>=.5:
                                control.send({'type':'metrics','rows_read':metrics['rows_read'],'batches':metrics['batches'],
                                    'peak_batch_rows':metrics['peak_batch_rows'],'peak_batch_bytes':metrics['peak_batch_bytes']})
                                last_metrics=time.monotonic()
                    stage_rows[stage['id']]=count;stage_event(stage,'SUCCEEDED',count)
                connection.execute('ROLLBACK')
            finally:connection.close()
        if exchange is not None:
            exchange.transform(db,control,spec,limits)
        for stage in plan['stages']:
            if exchange is not None or stage['kind']!='duckdb':continue
            control.check();stage_event(stage,'RUNNING')
            query,params=local_query(definition,plan,stage['id'])
            result=db.execute('CREATE TABLE '+ident(table(stage['id']))+' AS '+query,params).fetchone()
            count=int(result[0]);stage_rows[stage['id']]=count
            # Duck SUM(integer) uses HUGEINT whereas PostgreSQL SUM(integer)
            # uses int8. Enforce the logical range before any downstream stage
            # could conceal a PostgreSQL overflow by narrowing the result.
            for attr in stage['output_schema']:
                # Mapping deliberately keeps expression values uncoerced;
                # exact target conversion and integer bounds follow below.
                if node_types[stage['id']]=='Mapping':continue
                t=parse_type(attr['data_type']);bits={'smallint':16,'integer':32,'bigint':64}.get(t.base)
                if bits:
                    col=ident(_alias(attr['id']))
                    bad=db.execute('SELECT 1 FROM '+ident(table(stage['id']))+' WHERE '+col+' < ? OR '+col+' > ? LIMIT 1',[-2**(bits-1),2**(bits-1)-1]).fetchone()
                    if bad:raise ExecutionError('conversion_error')
            stage_event(stage,'SUCCEEDED',count)
        # Validate all mapped values and global Upsert uniqueness before *any*
        # target transaction is opened for load. No lossy implicit CAST is used.
        for target in plan['targets']:
            attrs=plan['schemas'][target['mapping_node']]
            canonical=table('target:'+target['node_id'])
            types=['VARCHAR' if parse_type(a['data_type']).base=='numeric' else local_type(a['data_type']) for a in attrs]
            db.execute('CREATE TABLE '+ident(canonical)+' ('+','.join(ident(_alias(a['id']))+' '+t for a,t in zip(attrs,types))+')')
            cursor=db.cursor().execute('SELECT * FROM '+ident(table(target['mapping_node'])))
            try:
                for batch,_ in _batch_cursor(cursor,limits,control):
                    converted=[tuple(target_value(value,column) for value,column in zip(row,attrs)) for row in batch]
                    _insert(db,canonical,attrs,converted,numeric_text=True)
            finally:cursor.close()
            if target['mode']=='upsert':
                keys=[ident(_alias(next(a['id'] for a in attrs if a['target_column_id']==k))) for k in target['conflict_keys']]
                duplicate=db.execute('SELECT 1 FROM '+ident(canonical)+' GROUP BY '+','.join(keys)+' HAVING COUNT(*)>1 LIMIT 1').fetchone()
                if duplicate:raise ExecutionError('duplicate_target_keys')
        for node in definition['nodes']:
            binding = node['config'].get('binding') or {}
            if node['type']=='Source' and 'lakehouse_spec' in binding.get('file_spec',{}):
                control.check()
                inspect_dataset(payload['sources'][binding['source_id']],binding,payload)
        if exchange is not None:
            control.check()
            exchange.claim()
        control.send({'type':'validated'})
        for target in plan['targets']:
            # A decoder spike can end between ps probes. Reject a known
            # overrun before opening the next Target, preserving prior effects.
            if peak_rss_bytes()>limits.rss_mb*1024**2:raise ExecutionError('memory_limit')
            control.check();node_id=target['node_id'];outcome=outcomes[node_id];connection=None
            if target['binding'].get('format_version')==2:
                from dataflow_manager.connectors.runtime import load,inspect as inspect_dataset
                source=payload['sources'][target['binding']['source_id']]
                inspect_dataset(source,target['binding'],payload,target=True)
                load(source,target,db,plan,payload,control,outcome)
                metrics['rows_transferred']+=outcome['rows_transferred']
                continue
            try:
                connection=connect(payload['sources'][target['binding']['source_id']],payload,control)
                begin(connection,read_only=False)
                inspect(connection,target['binding'],target=target,local=target['mode']=='upsert',expected_oid=objects.get(node_id,{}).get('oid'))
                outcome.update(state='LOADING',backend_pid=connection.info.backend_pid)
                control.send({'type':'target',**outcome})
                attrs=plan['schemas'][target['mapping_node']];cols=[a['name'] for a in attrs]
                prefix='INSERT INTO '+relation(target['binding'])+' ('+','.join(map(ident,cols))+')'
                source=db.cursor().execute('SELECT * FROM '+ident(table('target:'+target['node_id'])))
                affected=0
                try:
                    if target['mode']=='append':
                        with connection.cursor() as cursor:
                            with cursor.copy('COPY '+relation(target['binding'])+' ('+','.join(map(ident,cols))+') FROM STDIN') as copy:
                                for batch,_ in _batch_cursor(source,limits,control):
                                    for row in batch:copy.write_row(tuple(target_value(value,a) for value,a in zip(row,attrs)))
                                    outcome['rows_transferred']+=len(batch)
                            affected=cursor.rowcount if cursor.rowcount>=0 else None
                    else:
                        columns={c['id']:c['name'] for c in target['binding']['columns']}
                        updates=','.join(ident(columns[k])+'=EXCLUDED.'+ident(columns[k]) for k in target['update_columns'])
                        sql=prefix+' VALUES ('+','.join(['%s']*len(cols))+') ON CONFLICT ON CONSTRAINT '+ident(target['conflict_constraint'])+' DO UPDATE SET '+updates
                        with connection.cursor() as cursor:
                            for batch,_ in _batch_cursor(source,limits,control):
                                values=[tuple(target_value(value,a) for value,a in zip(row,attrs)) for row in batch]
                                cursor.executemany(sql,values);outcome['rows_transferred']+=len(batch)
                                affected=affected+cursor.rowcount if affected is not None and cursor.rowcount>=0 else None
                finally:source.close()
                control.check();outcome['state']='COMMITTING'
                # Parent durably records the intent and checks grants/revisions
                # before its permission; worker never commits on a timeout/EOF.
                control.send({'type':'target',**outcome})
                control.permission('commit_intent',node_id)
                try:connection.execute('COMMIT')
                except Exception as error:
                    # A received integrity/serialization rejection is distinct
                    # from lost confirmation. Confirm rollback on the same live
                    # session before reporting an atomic target failure.
                    rejected=(isinstance(error,psycopg.Error) and error.sqlstate is not None
                        and (error.sqlstate.startswith('23') or error.sqlstate in ('40001','40P01'))
                        and connection.info.transaction_status in (psycopg.pq.TransactionStatus.INERROR,psycopg.pq.TransactionStatus.IDLE))
                    if rejected:
                        try:connection.execute('ROLLBACK')
                        except Exception:pass
                        else:
                            outcome.update(state='ROLLED_BACK',error_code=driver_error(error));control.committing=False
                            control.send({'type':'target',**outcome})
                            raise ExecutionError(driver_error(error)) from None
                    outcome.update(state='IN_DOUBT',error_code='commit_unknown');control.send({'type':'target',**outcome})
                    raise ExecutionError('commit_unknown') from None
                outcome.update(state='COMMITTED',rows_committed=affected)
                metrics['rows_transferred']+=outcome['rows_transferred'];metrics['rows_committed']+=affected or 0
                if affected is None:metrics['rows_committed_unknown_targets']=metrics.get('rows_committed_unknown_targets',0)+1
                control.send({'type':'target',**outcome})
                control.permission('outcome',node_id);control.committing=False
            except BaseException as error:
                # A connection or preflight failure precedes LOADING. Preserve
                # NOT_STARTED and the original error without a fake transition.
                if outcome['state'] in ('LOADING','COMMITTING'):
                    if connection is not None:
                        try:connection.execute('ROLLBACK');outcome['state']='ROLLED_BACK'
                        except Exception:outcome.update(state='IN_DOUBT',error_code='rollback_unknown')
                    control.send({'type':'target',**outcome})
                raise
            finally:
                if connection is not None:connection.close()
        return {'state':terminal_outcome(list(outcomes.values())),'metrics':metrics,'outcomes':list(outcomes.values())}
    except Exception as error:
        if isinstance(error,ExecutionError):code=error.code
        elif isinstance(error,psycopg.Error):code=driver_error(error)
        elif isinstance(error,(duckdb.OutOfMemoryException,duckdb.TransactionException)):
            # Private Duck autocommit can wrap a failed bounded WAL write in
            # TransactionException after truncating that WAL during rollback.
            # No target transaction is inferred from this local-store error.
            code='resource_limit'
        elif isinstance(error,duckdb.IOException):code='disk_limit'
        elif isinstance(error,(duckdb.ConversionException,duckdb.OutOfRangeException,duckdb.InvalidInputException)):code='conversion_error'
        else:code='execution_failed'
        # A native write failure can surface as a different DuckDB subclass
        # after RLIMIT_FSIZE. Re-observe the actual owned directory/deadline;
        # classify the verified exhausted budget without parsing error strings.
        try:control.check()
        except ExecutionError as limit:code=limit.code
        if control.cancelled.is_set():code=control.error or 'cancelled'
        return {'state':terminal_outcome(list(outcomes.values()),cancelled=code=='cancelled',error=True),
            'error_code':code,'metrics':metrics,'outcomes':list(outcomes.values())}
