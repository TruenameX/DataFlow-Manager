"""Relational adapter boundary in the existing worker transaction state machine."""
from .session import open_connector
from .metadata import relational_object,relational_dataset
from .sdk import ConnectorError,Operation
from dataflow_manager.execution.domain import ExecutionError,Limits

def load_transaction(source,target,db,plan,payload,control,outcome):
    from dataflow_manager.execution.runtime import _batch_cursor,ident
    from dataflow_manager.execution.planner import table
    from dataflow_manager.execution.values import target_value
    binding=target['binding'];node=target['node_id'];dataset=relational_dataset(binding)
    attrs=plan['schemas'][target['mapping_node']];limits=Limits.parse(plan['limits'])
    names={c['id']:c['name'] for c in binding['columns']}
    fields=tuple(a['name'] for a in attrs);connector=None;cursor=None;commit_started=False;affected=0
    effect={'strategy':'transactional_commit','acknowledged_rows':0,'created_objects':[],
        'published_objects':[],'partial':False,'unknown':False,'cleanup_confirmed':None,'pending_uploads':[]}
    try:
        connector=open_connector(source,payload);control.register(connector)
        outcome.update(state='LOADING',effects=effect);control.send({'type':'target',**outcome})
        native=connector.metadata(dataset)
        operation=Operation(system_version=connector.server_version,dataset_kind=native['kind'],engine=native.get('engine'),
            mode=target['mode'],load_method=target.get('load_method'),privileges=frozenset({'insert','update'}),write_granted=True,confirmed=True)
        connector.begin_write(dataset,fields,operation,
            conflict_keys=tuple(names[k] for k in target['conflict_keys']),update_columns=tuple(names[k] for k in target['update_columns']))
        # Native locks and transactional DML profile are established first.
        actual=relational_object(source['id'],connector.metadata(dataset))
        if actual['structure_digest']!=binding['structure_digest']:raise ExecutionError('schema_drift')
        cursor=db.cursor().execute('SELECT * FROM '+ident(table('target:'+node)))
        for rows,_ in _batch_cursor(cursor,limits,control):
            count=connector.write_batch([tuple(target_value(v,a) for v,a in zip(row,attrs)) for row in rows])
            affected=affected+count if affected is not None and type(count) is int and count>=0 else None
            outcome['rows_transferred']+=len(rows)
        control.check();outcome['state']='COMMITTING';control.send({'type':'target',**outcome})
        control.permission('commit_intent',node)
        commit_started=True;connector.commit()
        outcome.update(state='COMMITTED',rows_committed=affected)
        effect.update(acknowledged_rows=affected,cleanup_confirmed=True)
        control.send({'type':'target',**outcome});control.permission('outcome',node)
    except BaseException as error:
        if outcome['state'] not in {'NOT_STARTED','COMMITTED'}:
            if commit_started:
                outcome.update(state='IN_DOUBT',error_code='commit_unknown');effect['unknown']=True
            elif connector is not None and connector.rollback():
                outcome['state']='ROLLED_BACK';effect['cleanup_confirmed']=True
            else:
                outcome.update(state='IN_DOUBT',error_code='rollback_unknown');effect['unknown']=True
            control.send({'type':'target',**outcome})
        if isinstance(error,ConnectorError):
            code={'unknown_write_result':'commit_unknown','write_forbidden':'target_forbidden','unsupported_operation':'unsupported_profile'}.get(error.code,error.code)
            raise ExecutionError(code) from None
        raise
    finally:
        control.committing=False
        if cursor is not None:cursor.close()
        if connector is not None:connector.close()
