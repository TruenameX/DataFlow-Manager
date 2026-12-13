"""Publication boundary plugged into the existing worker/controller runtime."""
from dataclasses import asdict
from .metadata import relational_object,relational_dataset
from .session import open_connector
from .sdk import ConnectorError,Operation
from dataflow_manager.execution.domain import ExecutionError,Limits


def load_published(source,target,db,plan,payload,control,outcome):
    from dataflow_manager.execution.runtime import _batch_cursor,ident
    from dataflow_manager.execution.planner import table
    from dataflow_manager.execution.values import target_value
    binding=target['binding'];node=target['node_id'];dataset=relational_dataset(binding)
    limits=Limits.parse(plan['limits']);attrs=plan['schemas'][target['mapping_node']]
    effect={'strategy':'asynchronous_load','acknowledged_rows':0,'created_objects':[],
        'published_objects':[],'partial':False,'unknown':False,'cleanup_confirmed':None,'pending_uploads':[],'loads':[]}
    cursor=connector=None;permitted=False
    try:
        connector=open_connector(source,payload);control.register(connector)
        actual=relational_object(source['id'],connector.metadata(dataset))
        if actual['structure_digest']!=binding['structure_digest']:raise ExecutionError('schema_drift')
        outcome.update(state='LOADING',effects=effect);control.send({'type':'target',**outcome})
        cursor=db.cursor().execute('SELECT * FROM '+ident(table('target:'+node)))
        def batches():
            for rows,_ in _batch_cursor(cursor,limits,control):
                yield [tuple(target_value(v,a) for v,a in zip(row,attrs)) for row in rows]
        outcome['state']='COMMITTING';control.send({'type':'target',**outcome});control.permission('commit_intent',node);permitted=True
        def progress(record,submitted,acknowledged):
            entry=asdict(record)
            if effect['loads'] and effect['loads'][-1]['label']==record.label:effect['loads'][-1]=entry
            else:effect['loads'].append(entry)
            effect['acknowledged_rows']=acknowledged
            effect['partial']=acknowledged>0;effect['unknown']=record.publication_status in {'PENDING','UNKNOWN'} or record.accepted_rows is None
            outcome['rows_transferred']=submitted;control.send({'type':'target',**outcome});control.permission('checkpoint',node)
        names={c['id']:c['name'] for c in binding['columns']}
        result=connector.write_batches(dataset,tuple(a['name'] for a in attrs),batches(),
            Operation(mode=target['mode'],write_granted=True,confirmed=True,privileges=frozenset({'insert'}),load_method='stream_load'),
            on_load=progress,conflict_keys=tuple(names[k] for k in target['conflict_keys']),update_columns=tuple(names[k] for k in target['update_columns']))
        effect.update(acknowledged_rows=result.acknowledged_rows,partial=result.partial,unknown=result.unknown,cleanup_confirmed=result.cleanup_confirmed)
        outcome.update(state='IN_DOUBT' if result.unknown else 'PUBLISHED',rows_transferred=result.submitted_rows)
        control.send({'type':'target',**outcome})
        if not result.unknown:control.permission('outcome',node)
    except BaseException as error:
        if permitted:
            effect['unknown']=effect['unknown'] or not effect['loads'] and bool(getattr(connector,'effect_started',False)) or isinstance(error,ConnectorError) and error.code=='unknown_write_result'
            outcome.update(state='IN_DOUBT' if effect['unknown'] else 'PARTIAL_EFFECTS' if effect['acknowledged_rows'] else 'NO_EFFECT')
            effect['partial']=bool(effect['acknowledged_rows']);control.send({'type':'target',**outcome})
        if isinstance(error,ConnectorError):
            raise ExecutionError({'unknown_write_result':'commit_unknown','write_forbidden':'target_forbidden','unsupported_operation':'unsupported_profile'}.get(error.code,error.code)) from None
        raise
    finally:
        control.committing=False
        if cursor is not None:cursor.close()
        if connector is not None:connector.close()
