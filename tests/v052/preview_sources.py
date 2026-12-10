"""Fresh CH/S3 demo Sources encrypted with the current preview Fernet key.

Only existing identity-registered loopback servers are used. This helper never
starts/stops a server or changes historical connections/credentials/evidence.
"""
import json
from ipaddress import ip_network
from pathlib import Path
from uuid import UUID,uuid4
from dataflow_manager.connectors.configuration import ClickHouseConfig,PasswordAuth,S3Config,S3Auth
from dataflow_manager.connectors.clickhouse import ClickHouseConnector,quote
from dataflow_manager.connectors.s3 import S3Connector
from dataflow_manager.connectors.metadata import ch_object,s3_object
from dataflow_manager.connectors.sdk import Operation
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget

ROOT=Path(__file__).resolve().parents[2]


def registered_storage():
    reference=json.loads((ROOT/'tests/v051/stand-reference.json').read_text())
    registry=(ROOT/reference['registry']).resolve()
    if not registry.is_relative_to(ROOT/'tests/v051/.private') or registry.is_symlink():raise RuntimeError('PREVIEW_STORAGE_IDENTITY')
    state=json.loads(registry.read_text())
    if state['purpose']!='v051_connector_isolated' or state['run_id']!=reference['run_id']:raise RuntimeError('PREVIEW_STORAGE_IDENTITY')
    ports=[state['resources'][name]['port'] for name in ('clickhouse','minio')]
    if any(type(port) is not int or not 1<=port<=65535 or port==5432 for port in ports):raise RuntimeError('PREVIEW_STORAGE_PORT')
    return state,Path(state['private_dir'])


def add_reference_sources(h,service):
    state,private=registered_storage();run=uuid4().hex;own=ROOT/'tests/v052/.private'/('preview_refs_'+run)
    own.mkdir(mode=0o700);registry=own/'registry.json';journal={'purpose':'v052_preview_reference_sources','run_id':run,
        'storage_run_id':state['run_id'],'objects':{},'protected_resources_touched':False}
    def save():registry.write_text(json.dumps(journal,indent=2)+'\n')
    save();ports=[state['resources'][name]['port'] for name in ('clickhouse','minio')]
    h.ca.write_bytes(h.ca.read_bytes()+Path(state['ca_file']).read_bytes())
    h.controller.policy[0]['ports']+=ports
    policy=NetworkPolicy((NetworkTarget('127.0.0.1',frozenset(ports),(ip_network('127.0.0.1/32'),)),))
    kwargs={'policy':policy,'ca_file':str(h.ca)}
    ch_config=ClickHouseConfig(host='127.0.0.1',port=ports[0]);ch_auth=PasswordAuth.model_validate_json((private/'ch-auth.json').read_text())
    s3_config=S3Config(host='127.0.0.1',port=ports[1],bucket='dfm-synthetic',prefixes=('runs/',));s3_auth=S3Auth.model_validate_json((private/'s3-auth.json').read_text())
    callbacks=[];references={}
    def connection(ident,config,auth,method):
        # Source credentials enter the existing Fernet service, never a public
        # DTO, pipeline binding, stdout or public preview-reference document.
        row=service.create_connection({'connector_id':ident,'connector_config_version':1,
            'name':'Synthetic preview '+ident+' '+run,'description':'Owned v052 reference Source; current preview key',
            'configuration':config.model_dump(mode='json'),'authentication_method':method,
            'credentials':{k:v.get_secret_value() if v is not None else None for k,v in auth.__dict__.items()},'read_enabled':True})
        h.source_ids.append(UUID(row['source_id']));return row
    def snapshot(row,obj,server_version):
        saved=service.publish_metadata(UUID(row['source_id']),row['revision'],{'format_version':2,'connector_id':obj['connector_id'],
            'server_version':server_version,'scope':[obj['path'][0][1]],'completeness':'visible_only','objects':[obj]})
        return {'id':row['source_id'],'connector':obj['connector_id'],'dataset':obj['name'],'snapshot':saved['id']}
    try:
        table='preview_ref_'+run
        with ClickHouseConnector(ch_config,ch_auth,**kwargs) as ch:
            ch.check();journal['objects']['clickhouse']={'database':ch_config.database,'table':table,'status':'create_intent'};save()
            ch.client.command('CREATE TABLE '+quote(ch_config.database)+'.'+quote(table)+' (id Int32,label String) ENGINE=MergeTree ORDER BY id')
            journal['objects']['clickhouse']['status']='created';save()
            def cleanup_ch():
                with ClickHouseConnector(ch_config,ch_auth,**kwargs) as owned:
                    owned.client.command('DROP TABLE '+quote(ch_config.database)+'.'+quote(table))
                journal['objects']['clickhouse']['status']='removed';save()
            callbacks.append(cleanup_ch)
            ch.client.insert(table,[(1,'alpha'),(2,'beta'),(3,'synthetic')],column_names=['id','label'],database=ch_config.database)
            row=connection('clickhouse',ch_config,ch_auth,'password')
            references['clickhouse']=snapshot(row,ch_object(row['source_id'],ch.metadata(table)),ch.client.server_version)
        key='runs/v052-preview/'+run+'/reference.parquet';local=own/'reference.parquet'
        with S3Connector(s3_config,s3_auth,**kwargs) as s3:
            s3.check()
            import pyarrow as pa
            from dataflow_manager.connectors.formats import write_batch
            batch=pa.RecordBatch.from_pylist([{'id':i,'label':label} for i,label in ((1,'alpha'),(2,'beta'),(3,'synthetic'))],schema=pa.schema([('id',pa.int32()),('label',pa.string())]))
            write_batch(local,batch,'parquet');journal['objects']['s3']={'bucket':s3_config.bucket,'key':key,'status':'create_intent'};save()
            try:s3.put_new(key,local,Operation(write_granted=True,confirmed=True,mode='create',format='parquet',privileges=frozenset({'put_object'}),conditional_create_verified=True))
            finally:local.unlink(missing_ok=True)
            journal['objects']['s3']['status']='created';save()
            def cleanup_s3():
                if key!='runs/v052-preview/'+run+'/reference.parquet':raise RuntimeError('PREVIEW_OBJECT_IDENTITY')
                with S3Connector(s3_config,s3_auth,**kwargs) as owned:
                    # Exact synthetic fixture key only; never prefix/bucket or
                    # production runtime cleanup of user-owned objects.
                    owned.client.delete_object(Bucket=s3_config.bucket,Key=key)
                journal['objects']['s3']['status']='removed';save()
            callbacks.append(cleanup_s3)
            row=connection('s3',s3_config,s3_auth,'access_key')
            references['s3']=snapshot(row,s3_object(row['source_id'],s3,{'name':key,'format':'parquet'}),'MinIO '+state['resources']['minio']['version'])
        return references,callbacks
    except BaseException:
        for callback in reversed(callbacks):
            try:callback()
            except Exception:pass
        raise
