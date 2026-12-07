"""Real HTTP/browser ETL or owner preview, entirely synthetic UUID fixtures."""
import asyncio
import json
import os
import socket
import subprocess
import sys
from uuid import UUID,uuid4
from urllib.request import urlopen
from psycopg import sql

from live_support import Harness,ROOT,require
from scenarios import INPUT,all_nodes,column


async def main():
    require((ROOT/'src/dataflow_manager/static/index.html').read_bytes()==(ROOT/'frontend/dist/index.html').read_bytes(),'STALE_STATIC_BUILD')
    from refresh_tls import refresh
    await asyncio.to_thread(refresh)
    preview='--preview' in sys.argv
    h=Harness('preview' if preview else 'browser');api=None;listener=None;preview_registry=None
    try:
        left=h.fixture(h.pg14,INPUT);right=h.fixture(h.pg18,INPUT)
        target=h.fixture(h.pg18,['CREATE TABLE etl.result(category text PRIMARY KEY,total bigint,n bigint)'],write=True)
        definition=all_nodes(left['bindings']['a'],right['bindings']['b'],target['bindings']['result'])
        t=next(n for n in definition['nodes'] if n['type']=='Target')
        t['config'].update(mode='upsert',conflict_keys=[column(target['bindings']['result'],'category')],
            update_columns=[column(target['bindings']['result'],n) for n in ('total','n')])
        draft=h.pipelines.run('create',{'name':'Synthetic sales ETL','description':'PG14 + PG18 → synthetic TargetDB; expected x/16/4 and y/12/2','definition':definition},write=True)
        pid=UUID(draft['id']);h.pipeline_ids.append(pid)
        h.pipelines.run('save_version',pid,draft['revision'],write=True)
        suffix=uuid4().hex;private=h.pg18.private/('browser_'+suffix);private.mkdir(mode=0o700)
        if preview or '--installed' in sys.argv:
            marker='DFM v05 synthetic preview '+suffix
            with h.pg18.connect(h.pg18.database) as admin:admin.execute(sql.SQL('COMMENT ON DATABASE {} IS {}').format(sql.Identifier(target['database']),sql.Literal(marker)))
            preview_registry=private/'preview.json'
            preview_registry.write_text(json.dumps({'purpose':'v05_synthetic_preview','marker':marker,'stand_run':h.pg18.state['run_id'],'database':target['database'],'active':True},indent=2)+'\n')
            (ROOT/'tests/v05/preview-reference.json').write_text(json.dumps({'registry':str(preview_registry.relative_to(ROOT)),'stand_run':h.pg18.state['run_id']},indent=2)+'\n')
        key_file=private/'fernet_key';key_file.write_text(h.key)
        browser_source=private/'synthetic_source.json'
        browser_source.write_text(json.dumps({'port':h.pg14.port,'database':left['database'],'username':left['role'],'password':left['password']}))
        policy=private/'policy.toml'
        policy.write_text(f'version=1\n[[targets]]\nhost="127.0.0.1"\nports=[{h.pg14.port},{h.pg18.port}]\ncidrs=["127.0.0.1/32"]\n')
        state=h.pg18.state
        env={'PATH':os.defpath,'PYTHONUTF8':'1','DFM_DB_HOST':'127.0.0.1','DFM_DB_PORT':str(h.pg18.port),'DFM_DB_NAME':h.pg18.database,
            'DFM_DB_USER':state['test_role'],'DFM_DB_PASSWORD_FILE':str(h.pg18.private/'test_password'),'DFM_DB_POOL_SIZE':'3','DFM_DB_MAX_OVERFLOW':'1',
            'DFM_DB_POOL_TIMEOUT':'5','DFM_DB_CONNECT_TIMEOUT':'3','DFM_DB_POOL_PRE_PING':'true','DFM_DB_POOL_RECYCLE':'1800','DFM_DB_ISOLATION_LEVEL':'READ COMMITTED',
            'DATAFLOW_FERNET_KEY_FILE':str(key_file),'DATAFLOW_NETWORK_POLICY':str(policy),'DATAFLOW_SOURCE_CA':str(h.ca),
            'DATAFLOW_EXECUTION_ENABLED':'true','DATAFLOW_EXECUTION_ROOT':str(private/'worker')}
        listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(20);port=listener.getsockname()[1]
        api_python=str(ROOT/'.release_install_verify/v05env/bin/python') if '--installed' in sys.argv else sys.executable
        require(os.path.isfile(api_python),'INSTALLED_RUNTIME_MISSING')
        with (private/'api.log').open('wb') as log:
            api=subprocess.Popen([api_python,'-m','uvicorn','dataflow_manager.main:app','--fd',str(listener.fileno()),'--log-level','warning'],
                pass_fds=(listener.fileno(),),env=env,stdout=log,stderr=log)
        listener.close();listener=None
        url=f'http://127.0.0.1:{port}'
        if preview_registry is not None:
            record=json.loads(preview_registry.read_text());record.update(api_pid=api.pid,harness_pid=os.getpid(),api_url=url);preview_registry.write_text(json.dumps(record,indent=2)+'\n')
        for _ in range(150):
            require(api.poll() is None,'API_EARLY_EXIT')
            try:
                with urlopen(url+'/api/v1/execution/capabilities',timeout=1) as response:cap=json.load(response)
                if cap['enabled']:break
            except Exception:pass
            await asyncio.sleep(.2)
        else:raise RuntimeError('EXECUTION_STARTUP')
        h.report['api_profile']='same_origin_loopback_enabled';h.report['installed_wheel_runtime']='--installed' in sys.argv;h.report['fixture_pipeline_id']=str(pid);h.save()
        print('PREVIEW_URL '+url+'/pipelines/'+str(pid),flush=True)
        print('EXPECTED_TARGET etl.result: (x,16,4), (y,12,2); explicit Target grant and Start required',flush=True)
        if preview:print('VERIFY_COMMAND uv --cache-dir .uv-cache run python tests/v05/verify_preview.py',flush=True)
        if '--installed' in sys.argv:
            verified=await asyncio.to_thread(subprocess.run,[sys.executable,str(ROOT/'tests/v05/verify_preview.py')],capture_output=True,timeout=15)
            require(verified.returncode==0 and b'Target is empty.' in verified.stdout,'RUNBOOK_EMPTY_TARGET_VERIFIER')
        if preview:
            if '--smoke' not in sys.argv:
                while True:await asyncio.sleep(.5)
            h.passed('preview_http_startup')
        else:
            browser_env={'PATH':os.defpath,'PLAYWRIGHT_BROWSERS_PATH':str(ROOT/'frontend/.browsers'),'DFM_E2E_URL':url,
                'DFM_EXECUTION_PIPELINE':str(pid),'DFM_EXECUTION_REPORT':str(private/'browser.json'),
                'DFM_EXECUTION_ARTIFACTS':str(private/'artifacts'),'DFM_EXECUTION_SCREENSHOTS':str(ROOT/'tests/v05/screenshots')}
            browser_env['DFM_EXECUTION_SOURCE_FILE']=str(browser_source)
            result=await asyncio.to_thread(subprocess.run,[str(ROOT/'frontend/node_modules/.bin/node'),str(ROOT/'frontend/node_modules/@playwright/test/cli.js'),
                'test','--config','playwright.execution.config.ts'],cwd=ROOT/'frontend',env=browser_env,capture_output=True,timeout=600)
            (private/'browser.log').write_bytes(result.stdout+result.stderr)
            require(result.returncode==0,'BROWSER_E2E')
            stats=json.loads((private/'browser.json').read_text())['stats']
            require(stats['unexpected']==0 and stats['skipped']==0 and stats['expected']==2,'BROWSER_SCOPE')
            h.report['browser_stats']=stats
            require(h.rows(target,'SELECT category,total,n FROM etl.result ORDER BY category')==[('x',16,4),('y',12,2)],'BROWSER_ACTUAL_TARGET_VALUES')
            h.passed('real_browser_full_etl_and_exact_target_values')
            with urlopen(url+'/api/v1/execution/runs?limit=100',timeout=5) as response:catalog=json.load(response)
            completed=next(r for r in catalog if r['pipeline_id']==str(pid) and r['state']=='SUCCEEDED')
            details={}
            for name in ('plan','nodes','targets','metrics','events'):
                with urlopen(url+'/api/v1/execution/runs/'+completed['id']+'/'+name,timeout=5) as response:details[name]=json.load(response)
            (ROOT/'tests/v05/example-execution.json').write_text(json.dumps({'pipeline_definition':definition,'run':completed,**details,
                'synthetic_target_actual_rows':[['x',16,4],['y',12,2]],'independent_expected_values_match':True},ensure_ascii=False,indent=2)+'\n')
            if '--installed' in sys.argv:
                verified=await asyncio.to_thread(subprocess.run,[sys.executable,str(ROOT/'tests/v05/verify_preview.py')],capture_output=True,timeout=15)
                require(verified.returncode==0 and b'PASS actual synthetic TargetDB rows:' in verified.stdout,'RUNBOOK_EXACT_TARGET_VERIFIER')
                h.passed('installed_runbook_empty_then_exact_result_cli')
    finally:
        if api is not None:
            api.terminate()
            try:await asyncio.to_thread(api.wait,15)
            except subprocess.TimeoutExpired:api.kill();await asyncio.to_thread(api.wait)
        if listener is not None:listener.close()
        # Include only runs referring to this fixture's registered pipeline.
        with h.pg18.connect(h.pg18.database) as admin:
            for pid in h.pipeline_ids:
                h.run_ids += [r[0] for r in admin.execute('SELECT id FROM public.execution_runs WHERE pipeline_id=%s',(pid,)).fetchall()]
        await h.close()
        if preview_registry is not None:
            record=json.loads(preview_registry.read_text());record['active']=False;preview_registry.write_text(json.dumps(record,indent=2)+'\n')
    print('PASS isolated v05 live/preview cleanup',flush=True)


if __name__=='__main__':
    try:asyncio.run(main())
    except KeyboardInterrupt:print('Preview stopped; owned fixtures cleanup completed')
    except Exception as error:
        print('LIVE_FAILED '+(str(error) if isinstance(error,RuntimeError) else type(error).__name__),file=sys.stderr);sys.exit(1)
