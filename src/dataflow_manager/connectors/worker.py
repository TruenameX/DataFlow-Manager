"""Bounded one-shot generic check/catalog worker; credentials arrive on stdin."""
import json
import logging
import os
import resource
import signal
import sys


def bounded_json(value, limit, *, separators=(',', ':'), ensure_ascii=True, **kwargs):
    """Stop before growing the output past its byte budget, one JSON token at a time."""
    raw = bytearray()
    encoder = json.JSONEncoder(separators=separators, ensure_ascii=ensure_ascii, **kwargs)
    for token in encoder.iterencode(value):
        if len(token) > limit - len(raw):
            raise ValueError('result_limit')
        chunk = token.encode('utf-8')
        if len(chunk) > limit - len(raw):
            raise ValueError('result_limit')
        raw.extend(chunk)
    return raw


def main():
    os.umask(0o077);logging.disable(logging.CRITICAL)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));resource.setrlimit(resource.RLIMIT_NOFILE,(128,128))
    resource.setrlimit(resource.RLIMIT_CPU,(45,45));signal.alarm(55)
    result=None
    try:
        raw=sys.stdin.buffer.read(65537)
        if len(raw)>65536:raise ValueError
        payload=json.loads(raw);source=payload['source']
        if (source['connector_id'] in ('local_fs','hdfs','sftp','s3')
                and payload['operation'] in ('metadata','preview','sheets')):
            from dataflow_manager.security.owned_workspace import enter_worker
            enter_worker()
        from .session import open_connector
        from .metadata import ch_object,s3_object,relational_object
        from .configuration import RELATIONAL_IDS,ANALYTICAL_IDS
        with open_connector(source,payload) as connector:
            operation=payload['operation'];params=payload.get('parameters',{})
            if source['connector_id']=='local_fs' and operation in ('metadata','preview') and '_iceberg' in params:
                from dataflow_manager.security.owned_workspace import operation_path
                from .iceberg import operation as lakehouse
                os.chdir(operation_path())
                os.environ['HOME']=str(operation_path())
                result=lakehouse(source,connector,params['_iceberg'])
            elif operation=='check':connector.check();result={'status':'success'}
            elif source['connector_id'] in ('local_fs','sftp','hdfs','s3') and operation in ('metadata','preview','sheets','discover') and (
                source['connector_id']!='s3' or operation!='metadata' or params.get('files') or params.get('options')
                or params.get('pattern') or params.get('max_rows_per_file') is not None or params.get('partition_columns') or params.get('format') not in ('csv','jsonl','parquet')):
                from .file_dataset import file_object,listing
                if operation=='discover':result=listing(connector,source['connector_id'],params.get('prefix'),params.get('limit',100),params.get('cursor'))
                else:
                    result=file_object(source,connector,params,operation)
                    if operation=='metadata':
                        result={'format_version':2,'server_version':source['connector_id'],'scope':[source['configuration'].get('bucket',source['configuration'].get('root'))],
                            'completeness':'visible_only','objects':[result],'connector_id':source['connector_id']}
            elif operation=='discover':result=connector.discover(**params)
            elif operation=='metadata' and source['connector_id']=='clickhouse':
                obj=ch_object(source['id'],connector.metadata(params['name']))
                result={'format_version':2,'server_version':connector.client.server_version,'scope':[connector.config.database],
                    'completeness':'visible_only','objects':[obj],'connector_id':'clickhouse'}
            elif operation=='metadata' and source['connector_id']=='s3':
                obj=s3_object(source['id'],connector,params)
                result={'format_version':2,'server_version':'s3-compatible','scope':[connector.config.bucket],
                    'completeness':'visible_only','objects':[obj],'connector_id':'s3'}
            elif operation=='cleanup' and source['connector_id']=='s3':result=connector.recover_uploads(params['keys'],params.get('upload_id'))
            elif operation=='metadata' and source['connector_id'] in RELATIONAL_IDS|ANALYTICAL_IDS:
                dataset={'name':params['name']}
                if params.get('database'):dataset['database']=params['database']
                if params.get('schema_name'):dataset['schema']=params['schema_name']
                obj=relational_object(source['id'],connector.metadata(dataset))
                result={'format_version':2,'server_version':connector.server_version,'scope':[dict(obj['path']).get('schema',dict(obj['path']).get('database'))],
                    'completeness':'visible_only','objects':[obj],'connector_id':source['connector_id']}
            else:raise ValueError
        output={'result':result}
    except Exception as error:
        from .sdk import ConnectorError
        output={'error':error.code if isinstance(error,ConnectorError) else 'internal_error'}
    from dataflow_manager.security.resource_limits import peak_rss_bytes
    try:
        raw = bounded_json(output, 8 * 1024**2)
    except ValueError:
        raw = b'{"error":"result_limit"}'
    if peak_rss_bytes() > 512 * 1024**2:
        raw = b'{"error":"resource_limit"}'
    sys.stdout.buffer.write(raw);sys.stdout.buffer.flush()


if __name__=='__main__':main()
