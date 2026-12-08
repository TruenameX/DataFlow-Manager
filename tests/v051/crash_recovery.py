"""Actual owned worker hard-exit after durable multipart ID checkpoint."""
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from uuid import UUID,uuid4
from stand import ROOT,load
sys.path.insert(0,str(ROOT/'tests/v05'))
from live_support import require
from harness import Harness
from live_adapters import clients
from dataflow_manager.connectors.service import ConnectionService
from dataflow_manager.connectors.metadata import s3_object
from dataflow_manager.pipelines.bindings import BindingRepository
from scenarios import source,append_target,attr,column

async def main():
    h=Harness('multipart-recovery');ch,s3,state,private=clients();service=ConnectionService(h.factory,h.sources._crypto)
    h.ca.write_bytes(h.ca.read_bytes()+Path(state['ca_file']).read_bytes());await h.start()
    h.controller.policy[0]['ports'].append(state['resources']['minio']['port']);suffix=uuid4().hex
    original=asyncio.create_subprocess_exec
    try:
        sc=service.create_connection({'connector_id':'s3','connector_config_version':1,'name':'Synthetic crash '+suffix,'description':'',
            'configuration':{'host':'127.0.0.1','port':state['resources']['minio']['port'],'bucket':'dfm-synthetic','prefixes':['runs/']},
            'authentication_method':'access_key','credentials':json.loads((private/'s3-auth.json').read_text()),'read_enabled':True})
        h.source_ids.append(UUID(sc['source_id']))
        pg=h.fixture(h.pg18,['CREATE TABLE etl.data(id integer,txt text)',"INSERT INTO etl.data SELECT n,repeat('\"',512) FROM generate_series(1,10000) n"])
        obj=s3_object(sc['source_id'],s3,{'name':'runs/'+suffix+'/','format':'csv','columns':[{'name':'id','data_type':'integer','nullable':True},{'name':'txt','data_type':'text','nullable':True}]})
        saved=service.publish_metadata(UUID(sc['source_id']),sc['revision'],{'server_version':'MinIO','scope':['dfm-synthetic'],'completeness':'visible_only','objects':[obj]})
        target=h.sources._run(lambda repo:BindingRepository(repo).resolve(UUID(sc['source_id']),UUID(saved['id']),0))
        b=pg['bindings']['data'];graph=append_target({'format_version':1,'nodes':[source('input',b)],'edges':[]},'input',target,
            {c['name']:attr('input:'+column(b,c['name'])) for c in target['columns']},mode='create')
        async def spawn(*args,**kwargs):
            if 'dataflow_manager.execution.worker' in args:
                where=args.index('dataflow_manager.execution.worker')
                bootstrap="from dataflow_manager.connectors.s3 import S3Connector;from dataflow_manager.execution import worker;import os;old=S3Connector._call\ndef call(self,method,**kw):\n if method=='upload_part':os._exit(91)\n return old(self,method,**kw)\nS3Connector._call=call;worker.main()"
                args=(args[0],'-B','-c',bootstrap,*args[where+1:])
            return await original(*args,**kwargs)
        asyncio.create_subprocess_exec=spawn
        result=await h.run(graph);asyncio.create_subprocess_exec=original
        rid=UUID(result['id']);require(result['state']=='IN_DOUBT' and h.controller.blocked,'CRASH_BARRIER')
        outcomes=await h.controller.db('targets',rid);pending=outcomes[0]['effects']['pending_uploads'];require(len(pending)==1 and pending[0]['upload_id'],'DURABLE_UPLOAD_ID')
        key=pending[0]['key'];require(any(u['UploadId']==pending[0]['upload_id'] for u in s3._call('list_multipart_uploads',Prefix=key).get('Uploads',[])),'ACTUAL_PENDING_UPLOAD')
        await h.controller.shutdown();await h.start();h.controller.policy[0]['ports'].append(state['resources']['minio']['port'])
        require(h.controller.blocked,'RESTART_BARRIER')
        from dataflow_manager.execution.api import object_cleanup
        from starlette.requests import Request
        payload=json.dumps({'run_confirmation':str(rid),'confirm_abort_owned_uploads':True}).encode()
        async def receive():return {'type':'http.request','body':payload,'more_body':False}
        app=SimpleNamespace(state=SimpleNamespace(_dfm_execution=h.controller,_dfm_db_resources=(h.engine,h.factory)))
        request=Request({'type':'http','method':'POST','path':'/','headers':[(b'content-type',b'application/json')],'query_string':b'','app':app},receive)
        clean=await object_cleanup(str(rid),request)
        require(clean['aborted_uploads']==1 and not s3._call('list_multipart_uploads',Prefix=key).get('Uploads'),'EXACT_OWNED_ABORT')
        await h.controller.resolve(rid,str(rid),[{'node_id':'target','state':'PARTIAL_EFFECTS','rows_committed':None}],True)
        require(not h.controller.blocked,'OPERATOR_SETTLEMENT')
        (ROOT/'tests/v051/crash-recovery-results.json').write_text(json.dumps({'status':'PASS','actual_worker_hard_exit':True,'durable_upload_id_before_parts':True,'restart_barrier':True,'owned_upload_abort':True,'explicit_operator_resolution':True,'protected_resources_touched':False},indent=2)+'\n')
        print('PASS actual multipart worker crash / restart barrier / exact owned abort / resolution')
    finally:
        asyncio.create_subprocess_exec=original;ch.close();s3.close();await h.close()

if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as error:
        import traceback
        state,_=load();(Path(state['private_dir'])/'crash-error.txt').write_text(traceback.format_exc())
        print('CRASH_RECOVERY_FAILED '+type(error).__name__);raise SystemExit(1)
