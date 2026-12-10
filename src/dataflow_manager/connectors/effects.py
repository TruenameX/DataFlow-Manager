"""Closed public write-effect projection, validated before durable history."""
from dataflow_manager.execution.domain import ExecutionError


def validate_effect(value,binding):
    allowed={'strategy','acknowledged_rows','created_objects','published_objects','partial','unknown','cleanup_confirmed','pending_uploads'}
    if type(value) is not dict or set(value)!=allowed:raise ExecutionError('worker_failed')
    expected=('batch_acknowledgement' if binding.get('connector_id')=='clickhouse' else 'manifest_publication' if binding.get('connector_id')=='s3' else 'transactional_commit')
    if value['strategy']!=expected:raise ExecutionError('worker_failed')
    count=value['acknowledged_rows']
    if count is not None and (type(count) is not int or count<0):raise ExecutionError('worker_failed')
    for name in ('partial','unknown'):
        if type(value[name]) is not bool:raise ExecutionError('worker_failed')
    if value['cleanup_confirmed'] is not None and type(value['cleanup_confirmed']) is not bool:raise ExecutionError('worker_failed')
    for name in ('created_objects','published_objects'):
        objects=value[name]
        if type(objects) is not list or len(objects)>256 or any(type(k) is not str or len(k.encode())>1024 or any(ord(c)<32 for c in k) for k in objects):
            raise ExecutionError('worker_failed')
    pending=value['pending_uploads']
    if type(pending) is not list or len(pending)>1:raise ExecutionError('worker_failed')
    for upload in pending:
        if type(upload) is not dict or set(upload)!={'key','upload_id'}:raise ExecutionError('worker_failed')
        if type(upload['key']) is not str or len(upload['key'])>1024:raise ExecutionError('worker_failed')
        if upload['upload_id'] is not None and (type(upload['upload_id']) is not str or len(upload['upload_id'])>2048):raise ExecutionError('worker_failed')
