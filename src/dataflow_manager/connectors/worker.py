"""Bounded one-shot generic check/catalog worker; credentials arrive on stdin."""
import json
import logging
import os
import resource
import signal
import sys


def main():
    os.umask(0o077);logging.disable(logging.CRITICAL)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));resource.setrlimit(resource.RLIMIT_NOFILE,(128,128))
    resource.setrlimit(resource.RLIMIT_CPU,(45,45));signal.alarm(55)
    result=None
    try:
        raw=sys.stdin.buffer.read(65537)
        if len(raw)>65536:raise ValueError
        payload=json.loads(raw);source=payload['source']
        from .session import open_connector
        from .metadata import ch_object,s3_object,relational_object
        from .configuration import RELATIONAL_IDS,ANALYTICAL_IDS
        with open_connector(source,payload) as connector:
            operation=payload['operation'];params=payload.get('parameters',{})
            if operation=='check':connector.check();result={'status':'success'}
            elif operation=='discover':result=connector.discover(**params)
            elif operation=='metadata' and source['connector_id']=='clickhouse':
                obj=ch_object(source['id'],connector.metadata(params['name']))
                result={'format_version':2,'server_version':connector.client.server_version,'scope':[connector.config.database],
                    'completeness':'visible_only','objects':[obj],'connector_id':'clickhouse'}
            elif operation=='metadata' and source['connector_id']=='s3':
                obj=s3_object(source['id'],connector,params)
                result={'format_version':2,'server_version':'s3-compatible','scope':[connector.config.bucket],
                    'completeness':'visible_only','objects':[obj],'connector_id':'s3'}
            elif operation=='cleanup' and source['connector_id']=='s3':result=connector.recover_uploads(params['keys'])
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
    raw=json.dumps(output,separators=(',',':'),ensure_ascii=True).encode()
    if len(raw)>8*1024**2:raw=b'{"error":"result_limit"}'
    sys.stdout.buffer.write(raw);sys.stdout.buffer.flush()


if __name__=='__main__':main()
