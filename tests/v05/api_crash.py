"""Kill/restart only our API while its real Source query is running."""
import asyncio
import json
import os
import socket
import subprocess
import sys
from uuid import UUID,uuid4
from urllib.request import Request,urlopen

from live_support import Harness,require
from faults import simple


async def main():
    h=Harness('api-crash');api=None
    try:
        src=h.fixture(h.pg14,["CREATE VIEW etl.data AS SELECT 1::integer AS id,'synthetic'::text AS label FROM pg_sleep(10)"])
        dst=h.fixture(h.pg18,['CREATE TABLE etl.data(id integer PRIMARY KEY,label text)'],write=True)
        definition=simple(src['bindings']['data'],dst['bindings']['data'])
        draft=h.pipelines.run('create',{'name':'Crash recovery '+uuid4().hex,'definition':definition},write=True)
        pid=UUID(draft['id']);h.pipeline_ids.append(pid);h.pipelines.run('save_version',pid,draft['revision'],write=True)
        private=h.pg18.private/('api_crash_'+uuid4().hex);private.mkdir(mode=0o700)
        key=private/'fernet';key.write_text(h.key)
        policy=private/'policy.toml';policy.write_text(f'version=1\n[[targets]]\nhost="127.0.0.1"\nports=[{h.pg14.port},{h.pg18.port}]\ncidrs=["127.0.0.1/32"]\n')
        env={'PATH':os.defpath,'PYTHONUTF8':'1','DFM_DB_HOST':'127.0.0.1','DFM_DB_PORT':str(h.pg18.port),'DFM_DB_NAME':h.pg18.database,
            'DFM_DB_USER':h.pg18.state['test_role'],'DFM_DB_PASSWORD_FILE':str(h.pg18.private/'test_password'),'DFM_DB_POOL_SIZE':'3','DFM_DB_MAX_OVERFLOW':'1',
            'DFM_DB_POOL_TIMEOUT':'5','DFM_DB_CONNECT_TIMEOUT':'3','DFM_DB_POOL_PRE_PING':'true','DFM_DB_POOL_RECYCLE':'1800','DFM_DB_ISOLATION_LEVEL':'READ COMMITTED',
            'DATAFLOW_FERNET_KEY_FILE':str(key),'DATAFLOW_NETWORK_POLICY':str(policy),'DATAFLOW_SOURCE_CA':str(h.ca),
            'DATAFLOW_EXECUTION_ENABLED':'true','DATAFLOW_EXECUTION_ROOT':str(private/'worker')}
        url=None
        def request(path,body=None):
            value=None if body is None else json.dumps(body).encode()
            with urlopen(Request(url+'/api/v1/execution'+path,data=value,headers={} if body is None else {'Content-Type':'application/json'}),timeout=10) as response:
                return json.load(response)
        async def start_api():
            nonlocal api,url
            listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(20)
            url=f'http://127.0.0.1:{listener.getsockname()[1]}'
            with (private/('api_'+uuid4().hex+'.log')).open('wb') as log:
                api=subprocess.Popen([sys.executable,'-m','uvicorn','dataflow_manager.main:app','--fd',str(listener.fileno()),'--log-level','warning'],
                    pass_fds=(listener.fileno(),),env=env,stdout=log,stderr=log)
            listener.close()
            for _ in range(100):
                require(api.poll() is None,'API_EARLY_EXIT')
                try:
                    cap=await asyncio.to_thread(request,'/capabilities')
                    if cap['enabled']:return
                except Exception:pass
                await asyncio.sleep(.1)
            raise RuntimeError('API_NOT_READY')
        async def wait(path,predicate):
            for _ in range(400):
                result=await asyncio.to_thread(request,path)
                if predicate(result):return result
                await asyncio.sleep(.1)
            raise RuntimeError('HTTP_STATE_DEADLINE')
        await start_api()
        binding=dst['bindings']['data']
        await asyncio.to_thread(request,'/permissions',{**{k:binding[k] for k in ('source_id','snapshot_id','object_index')},'modes':['append'],'confirm_destination':True})
        prepared=await asyncio.to_thread(request,'/preparations',{'pipeline_id':str(pid),'version':1,'limits':{'deadline_seconds':120,'disk_mb':256}})
        rid=UUID(prepared['id']);h.run_ids.append(rid)
        await wait('/runs/'+str(rid),lambda r:r['state']=='READY')
        key_id=str(uuid4());body={'idempotency_key':key_id,'confirmed_targets':['target'],'acknowledge_effects':True}
        await asyncio.to_thread(request,f'/runs/{rid}/start',body)
        await wait(f'/runs/{rid}/nodes',lambda rows:any(r['state']=='RUNNING' for r in rows))
        api.kill();await asyncio.to_thread(api.wait);api=None
        # A session lock must actually be gone before claiming new ownership.
        for _ in range(100):
            with h.pg18.connect(h.pg18.database) as admin:
                held=admin.execute("SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND classid=4474445 AND objid=5 AND granted)").fetchone()[0]
            if not held:break
            await asyncio.sleep(.1)
        require(not held,'OLD_OWNER_LEASE_RELEASE')
        await start_api()
        recovered=await wait('/runs/'+str(rid),lambda r:r['state'] in ('FAILED','RECOVERY_REQUIRED','IN_DOUBT'))
        h.report['recovered']={k:recovered[k] for k in ('state','error_code','cleanup_confirmed')};h.save()
        require(recovered['state']=='FAILED' and recovered['cleanup_confirmed'],'OWNED_RECOVERY_CONFIRMED')
        require(h.rows(dst,'SELECT id,label FROM etl.data')==[],'CRASH_NO_WRITES')
        replay=await asyncio.to_thread(request,f'/runs/{rid}/start',body)
        require(replay['id']==str(rid) and replay['state']=='FAILED','NO_AUTOMATIC_OR_IDEMPOTENT_RETRY')
        h.passed('actual_api_sigkill_restart_durable_history_and_owned_cleanup',no_automatic_retry=True)
        prepared=await asyncio.to_thread(request,'/preparations',{'pipeline_id':str(pid),'version':1,'limits':{'deadline_seconds':120,'disk_mb':256}})
        second=UUID(prepared['id']);h.run_ids.append(second)
        await wait('/runs/'+str(second),lambda r:r['state']=='READY')
        await asyncio.to_thread(request,f'/runs/{second}/start',{'idempotency_key':str(uuid4()),'confirmed_targets':['target'],'acknowledge_effects':True})
        done=await wait('/runs/'+str(second),lambda r:r['state'] in ('SUCCEEDED','FAILED','IN_DOUBT'))
        require(done['state']=='SUCCEEDED','RECOVERY_NEW_EXPLICIT_RUN')
        require(h.rows(dst,'SELECT id,label FROM etl.data')==[(1,'synthetic')],'RECOVERY_EXACT_NEW_RESULT')
        h.passed('new_explicit_etl_after_confirmed_recovery')
    finally:
        if api is not None:
            api.terminate()
            try:await asyncio.to_thread(api.wait,15)
            except subprocess.TimeoutExpired:api.kill();await asyncio.to_thread(api.wait)
        await h.close()
    print('PASS actual API crash/restart, durable history, no retry and explicit new ETL')


if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as error:
        print('API_CRASH_FAILED '+(str(error) if isinstance(error,RuntimeError) else type(error).__name__),file=sys.stderr);sys.exit(1)
