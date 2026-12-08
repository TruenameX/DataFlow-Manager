"""Synthetic v051 API/browser preview with three real registered connectors."""
import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from urllib.request import urlopen
from uuid import UUID,uuid4
from stand import ROOT


async def serve(h,private,fixture,*,preview=False):
    own=private/('preview_'+uuid4().hex);own.mkdir(mode=0o700)
    key=own/'fernet_key';key.write_text(h.key);key.chmod(0o600)
    policy=own/'policy.toml'
    ports=h.controller.policy[0]['ports'] if h.controller else [h.pg14.port,h.pg18.port]
    # Include only attested connector resource ports.
    from stand import load
    state,_=load();ports+= [state['resources'][k]['port'] for k in ('clickhouse','minio')]
    policy.write_text('version=1\n[[targets]]\nhost="127.0.0.1"\nports='+json.dumps(sorted(set(ports)))+'\ncidrs=["127.0.0.1/32"]\n')
    env={'PATH':os.defpath,'PYTHONUTF8':'1','DFM_DB_HOST':'127.0.0.1','DFM_DB_PORT':str(h.pg18.port),'DFM_DB_NAME':h.pg18.database,
        'DFM_DB_USER':h.pg18.state['test_role'],'DFM_DB_PASSWORD_FILE':str(h.pg18.private/'test_password'),
        'DFM_DB_POOL_SIZE':'3','DFM_DB_MAX_OVERFLOW':'1','DFM_DB_POOL_TIMEOUT':'5','DFM_DB_CONNECT_TIMEOUT':'3',
        'DFM_DB_POOL_PRE_PING':'true','DFM_DB_POOL_RECYCLE':'1800','DFM_DB_ISOLATION_LEVEL':'READ COMMITTED',
        'DATAFLOW_FERNET_KEY_FILE':str(key),'DATAFLOW_NETWORK_POLICY':str(policy),'DATAFLOW_SOURCE_CA':str(h.ca),
        'DATAFLOW_EXECUTION_ENABLED':'true','DATAFLOW_EXECUTION_ROOT':str(own/'worker')}
    listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(20);port=listener.getsockname()[1]
    python=str(ROOT/'.release_install_verify/v051env/bin/python') if '--installed' in sys.argv else sys.executable
    with (own/'api.log').open('wb') as log:
        api=subprocess.Popen([python,'-m','uvicorn','dataflow_manager.main:app','--fd',str(listener.fileno()),'--log-level','warning'],
            pass_fds=(listener.fileno(),),env=env,stdout=log,stderr=log)
    listener.close();url=f'http://127.0.0.1:{port}'
    try:
        for _ in range(150):
            if api.poll() is not None:raise RuntimeError('V051_API_EXITED')
            try:
                with urlopen(url+'/api/v1/execution/capabilities',timeout=1) as response:
                    if json.load(response)['enabled']:break
            except Exception:pass
            await asyncio.sleep(.2)
        else:raise RuntimeError('V051_API_NOT_READY')
        fixture_path=own/'browser-fixture.json';fixture_path.write_text(json.dumps(fixture))
        print('PREVIEW_URL '+url+'/connectors',flush=True)
        print('DEMO_PIPELINES '+url+'/pipelines',flush=True)
        if preview:
            (ROOT/'tests/v051/preview-reference.json').write_text(json.dumps({'url':url,'purpose':'v051_synthetic_preview',
                'api_pid':api.pid,'harness_pid':os.getpid(),'pipeline_ids':[str(i) for i in h.pipeline_ids],'connectors':['postgresql','clickhouse','s3'],
                'private_registry':str(fixture_path.relative_to(ROOT))},indent=2)+'\n')
            while True:await asyncio.sleep(.5)
        else:
            report=own/'browser.json'
            browser_env={'PATH':os.defpath,'PLAYWRIGHT_BROWSERS_PATH':str(ROOT/'frontend/.browsers'),'DFM_E2E_URL':url,
                'DFM_CONNECTOR_FIXTURE':str(fixture_path),'DFM_CONNECTOR_REPORT':str(report),
                'DFM_CONNECTOR_ARTIFACTS':str(own/'artifacts'),'DFM_CONNECTOR_SCREENSHOTS':str(ROOT/'tests/v051/screenshots')}
            result=await asyncio.to_thread(subprocess.run,[str(ROOT/'frontend/node_modules/.bin/node'),str(ROOT/'frontend/node_modules/@playwright/test/cli.js'),
                'test','--config','playwright.connectors.config.ts'],cwd=ROOT/'frontend',env=browser_env,capture_output=True,timeout=600)
            (own/'browser.log').write_bytes(result.stdout+result.stderr)
            stats=json.loads(report.read_text())['stats']
            output={'stats':stats,'installed_wheel_runtime':'--installed' in sys.argv,'synthetic_only':True,'protected_resources_touched':False}
            if result.returncode:raise RuntimeError('V051_BROWSER_FAILED')
            actual=json.loads(Path(fixture['result']).read_text());h.run_ids.append(UUID(actual['run']))
            # Independent result inspection follows the published object,
            # rather than treating SUCCEEDED/counts as proof of correctness.
            from live_adapters import clients
            from dataflow_manager.connectors.metadata import s3_object,file_schema
            from dataflow_manager.connectors.formats import read_batches
            ch,s3,_,_=clients()
            try:
                key=actual['targets'][0]['effects']['published_objects'][0];path=own/'verified.parquet';s3.download(key,path)
                obj=s3_object(fixture['connections'][2]['id'],s3,{'name':key,'format':'parquet'})
                rows=[tuple(row[c['name']] for c in obj['columns']) for batch in read_batches(path,'parquet',file_schema(obj['columns'])) for row in batch.to_pylist()]
                assert sorted(rows)==[('x',16,4),('y',12,2)]
                path.unlink();output['exact_published_values_verified']=True
            finally:ch.close();s3.close()
            (ROOT/'tests/v051/browser-results.json').write_text(json.dumps(output,indent=2)+'\n')
            print('PASS v051 browser and exact published values',flush=True)
    finally:
        api.terminate()
        try:await asyncio.to_thread(api.wait,15)
        except subprocess.TimeoutExpired:api.kill();await asyncio.to_thread(api.wait)
        # Include runs created through the browser even after a failed test.
        with h.pg18.connect(h.pg18.database) as connection:
            for pid in h.pipeline_ids:
                h.run_ids += [r[0] for r in connection.execute('SELECT id FROM public.execution_runs WHERE pipeline_id=%s',(pid,)).fetchall() if r[0] not in h.run_ids]
