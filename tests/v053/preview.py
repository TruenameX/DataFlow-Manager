"""Installed same-origin synthetic preview and real Browser E2E coordinator."""
import asyncio,json,os,socket,subprocess,sys
from pathlib import Path
from urllib.request import urlopen
from uuid import UUID,uuid4
ROOT=Path(__file__).resolve().parents[2]


def public_reference(url,api_pid,harness_pid,profile,resources,reference_sources,fixture):
    sources={ident:{key:item[key] for key in ('id','connector','dataset','snapshot') if key in item} for ident,item in reference_sources.items()}
    sources.update({ident:{'id':item['id'],'connector':ident,'dataset':item['dataset'],**({'snapshot':item['snapshot']} if item.get('snapshot') else {})} for ident,item in resources.items()})
    return {'url':url,'purpose':'v053_synthetic_preview','api_pid':api_pid,'harness_pid':harness_pid,
        'pipeline_ids':{ident:item['pipeline'] for ident,item in resources.items()},'profile':profile,
        'selected_analytical_connectors':list(resources),'source_connector_types':sorted(sources),
        'sources':sources,'private_registry':str(fixture.relative_to(ROOT)),
        'profile_semantics':'selects fixtures and demo pipelines; never stops/restarts servers','synthetic_only':True,
        'protected_resources_touched':False}


async def serve(h,resources,verifiers,*,preview=False,profile='all',reference_sources=None):
    reference_sources=reference_sources or {}
    own=ROOT/'tests/v053/.private'/('preview_'+uuid4().hex);own.mkdir(mode=0o700)
    key=own/'fernet_key';key.write_text(h.key);key.chmod(0o600)
    policy=own/'policy.toml'
    ports=list(h.controller.policy[0]['ports']) if h.controller else [h.pg14.port,h.pg18.port]+[c['configuration'][key] for c in resources.values() for key in ('port','load_port') if key in c['configuration']]
    if preview and {'clickhouse','s3'}<=reference_sources.keys():
        from preview_sources import registered_storage
        state,_=registered_storage();ports += [state['resources'][name]['port'] for name in ('clickhouse','minio')]
    policy.write_text('version=1\n[[targets]]\nhost="127.0.0.1"\nports='+json.dumps(sorted(set(ports)))+'\ncidrs=["127.0.0.1/32"]\n')
    env={'PATH':os.defpath,'PYTHONUTF8':'1','DFM_DB_HOST':'127.0.0.1','DFM_DB_PORT':str(h.pg18.port),'DFM_DB_NAME':h.pg18.database,
        'DFM_DB_USER':h.pg18.state['test_role'],'DFM_DB_PASSWORD_FILE':str(h.pg18.private/'test_password'),
        'DFM_DB_POOL_SIZE':'3','DFM_DB_MAX_OVERFLOW':'1','DFM_DB_POOL_TIMEOUT':'5','DFM_DB_CONNECT_TIMEOUT':'3',
        'DFM_DB_POOL_PRE_PING':'true','DFM_DB_POOL_RECYCLE':'1800','DFM_DB_ISOLATION_LEVEL':'READ COMMITTED',
        'DATAFLOW_FERNET_KEY_FILE':str(key),'DATAFLOW_NETWORK_POLICY':str(policy),'DATAFLOW_SOURCE_CA':str(h.ca),
        'DATAFLOW_EXECUTION_ENABLED':'true','DATAFLOW_EXECUTION_ROOT':str(own/'worker')}
    listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(20);port=listener.getsockname()[1]
    python=str(ROOT/'.release_install_verify/v053env/bin/python') if '--installed' in sys.argv else sys.executable
    with (own/'api.log').open('wb') as log:
        api=subprocess.Popen([python,'-m','uvicorn','dataflow_manager.main:app','--fd',str(listener.fileno()),'--log-level','warning'],pass_fds=(listener.fileno(),),env=env,stdout=log,stderr=log)
    listener.close();url=f'http://127.0.0.1:{port}';target=own/'browser-targets.json';fixture=own/'fixture.json'
    fixture.write_text(json.dumps({'connections':resources,'result':str(target)}));fixture.chmod(0o600)
    try:
        for _ in range(150):
            if api.poll() is not None:raise RuntimeError('V053_API_EXITED')
            try:
                with urlopen(url+'/api/v1/execution/capabilities',timeout=1) as response:
                    if json.load(response)['enabled']:break
            except Exception:pass
            await asyncio.sleep(.2)
        else:raise RuntimeError('V053_API_NOT_READY')
        print('PREVIEW_URL '+url+'/connectors',flush=True);print('DEMO_PIPELINES '+url+'/pipelines',flush=True)
        if preview:
            reference=public_reference(url,api.pid,os.getpid(),profile,resources,reference_sources,fixture)
            (ROOT/'tests/v053/preview-reference.json').write_text(json.dumps(reference,indent=2)+'\n')
            print('PREVIEW_PROFILE '+profile+'; Source connectors: '+', '.join(reference['source_connector_types']),flush=True)
            from preview_readiness import check
            ready=await asyncio.to_thread(check,reference)
            (ROOT/'tests/v053/preview-readiness.json').write_text(json.dumps(ready,indent=2)+'\n')
            print('PREVIEW_READY '+str(len(ready['sources']))+' Source types / '+str(len(ready['pipelines']))+' version2 demos',flush=True)
            while True:await asyncio.sleep(.5)
        else:
            report=own/'browser.json'
            browser_env={'PATH':os.defpath,'PLAYWRIGHT_BROWSERS_PATH':str(ROOT/'frontend/.browsers'),'DFM_E2E_URL':url,'DFM_ANALYTICAL_FIXTURE':str(fixture),'DFM_ANALYTICAL_REPORT':str(report),'DFM_ANALYTICAL_ARTIFACTS':str(own/'artifacts'),'DFM_ANALYTICAL_SCREENSHOTS':str(ROOT/'tests/v053/screenshots'/profile)}
            result=await asyncio.to_thread(subprocess.run,[str(ROOT/'frontend/node_modules/.bin/node'),str(ROOT/'frontend/node_modules/@playwright/test/cli.js'),'test','--config','playwright.analytical.config.ts'],cwd=ROOT/'frontend',env=browser_env,capture_output=True,timeout=900)
            (own/'browser.log').write_bytes(result.stdout+result.stderr)
            stats=json.loads(report.read_text())['stats'];output={'stats':stats,'installed_wheel_runtime':'--installed' in sys.argv,'synthetic_only':True,'protected_resources_touched':False}
            if result.returncode:raise RuntimeError('V053_BROWSER_FAILED')
            records=json.loads(target.read_text());verified=[]
            from cross_platform import EXPECTED
            for ident,record in records.items():
                h.run_ids.append(UUID(record['run']));h.source_ids.append(UUID(record['source']))
                expected=EXPECTED
                assert sorted(verifiers[ident]())==expected
                verified.append(ident)
            assert set(verified)==set(resources);output['exact_target_values_verified']=verified
            aggregate=ROOT/'tests/v053/browser-results.json'
            combined=json.loads(aggregate.read_text()) if aggregate.exists() else {'profiles':{}}
            combined['profiles'][profile]=output
            combined.update(synthetic_only=True,protected_resources_touched=False)
            aggregate.write_text(json.dumps(combined,indent=2)+'\n')
            print('PASS installed analytical Browser / exact native target '+profile+'',flush=True)
    finally:
        api.terminate()
        try:await asyncio.to_thread(api.wait,15)
        except subprocess.TimeoutExpired:api.kill();await asyncio.to_thread(api.wait)
        # Capture API-created runs and Source IDs after failures too, without
        # deleting any pre-existing source or history from another fixture.
        with h.pg18.connect(h.pg18.database) as connection:
            for pid in h.pipeline_ids:
                h.run_ids += [r[0] for r in connection.execute('SELECT id FROM public.execution_runs WHERE pipeline_id=%s',(pid,)).fetchall() if r[0] not in h.run_ids]
            for ident,item in resources.items():
                h.source_ids += [r[0] for r in connection.execute('SELECT id FROM public.data_sources WHERE name=%s',('Browser '+ident+' '+item['pipeline'],)).fetchall() if r[0] not in h.source_ids]
