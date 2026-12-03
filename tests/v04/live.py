"""Real PG18 metadata → offline-source pipeline browser/preview harness.

Only the attested v04 UUID stand and newly created UUID database/role/rows are
used. Source database is disabled after explicit collection; service DB stays
online. Private credentials/logs never become public evidence.
"""
import importlib.util
import hashlib
import fcntl
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from v02 import browser_harness as base
require = base.require


def production_hashes():
    paths=list((ROOT/'src/dataflow_manager').rglob('*.py'))
    for extension in ('*.ts','*.tsx','*.css'):
        paths.extend((ROOT/'frontend/src').rglob(extension))
    return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def run():
    os.umask(0o077)
    ref = json.loads((ROOT/'tests/v04/stand-reference.json').read_text())
    registry = ROOT/ref['registry']
    state = json.loads(registry.read_text())
    require(state['purpose']=='v04_pipeline_isolated' and state['metadata_revision']=='0004_pipelines', 'STAND_PURPOSE')
    private = Path(state['private_dir'])
    require(private.is_dir() and private.stat().st_mode & 0o077 == 0, 'PRIVATE_MODE')
    lock=(private/'pipeline_live.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    info = json.loads(subprocess.check_output(['docker','inspect',state['container_id']]))[0]
    require(info['Id']==state['container_id'] and info['Config']['Labels']['dfm.test.run']==state['run_id'], 'CONTAINER_ID')
    if not info['State']['Running']:
        subprocess.run(['docker','start',state['container_id']],check=True,capture_output=True,timeout=30)
        info=json.loads(subprocess.check_output(['docker','inspect',state['container_id']]))[0]
        ports=info['NetworkSettings']['Ports']['5432/tcp']
        require(len(ports)==1 and ports[0]['HostIp']=='127.0.0.1','LOOPBACK_BINDING')
        state['host_port']=int(ports[0]['HostPort'])
        state['server_address']=info['NetworkSettings']['Networks'][state['network']]['IPAddress']
        registry.write_text(json.dumps(state,indent=2)+'\n')
        for _ in range(100):
            ready=subprocess.run(['docker','exec',state['container_id'],'pg_isready','-U',state['admin_role'],'-d',state['database']],capture_output=True,timeout=3)
            if ready.returncode==0:break
            time.sleep(.1)
        else:raise RuntimeError('STAND_READY')
    require(info['State']['Running'] and state['host_port']!=5432, 'OWNED_RUNNING_STAND')
    env = {k:v for k,v in os.environ.items() if not k.startswith('PG')}
    env.update(DFM_DB_HOST='127.0.0.1',DFM_DB_PORT=str(state['host_port']),DFM_DB_NAME=state['database'],DFM_DB_USER=state['test_role'],
        DFM_TEST_RUN_ID=str(UUID(hex=state['run_id'])),DFM_TEST_STAND_REGISTRY=str(registry),DFM_TEST_APPROVED_CLIENT_PORT=str(state['host_port']),DFM_TEST_EXPECTED_SERVER_ADDRESS=state['server_address'])
    spec=importlib.util.spec_from_file_location('pipeline_gate',ROOT/'tests/integration/isolated_pg18_gate.py')
    gate=importlib.util.module_from_spec(spec);spec.loader.exec_module(gate);gate.verify_stand(env)
    # Preview remains usable after a day: renew synthetic TLS only on this
    # attested v04 UUID stand, preserving all earlier release resources.
    from e2e_concurrent_snapshot import write_ephemeral_tls
    ca,cert,keyfile=write_ephemeral_tls(private/('pipeline_tls_'+uuid4().hex))
    for source,dest in ((cert,'/tmp/dfm_metadata_cert.pem'),(keyfile,'/tmp/dfm_metadata_key.pem')):
        for args in (['docker','cp',str(source),state['container_id']+':'+dest],
                     ['docker','exec','--user','root',state['container_id'],'chown','postgres:postgres',dest],
                     ['docker','exec','--user','root',state['container_id'],'chmod','600',dest]):
            require(subprocess.run(args,capture_output=True,timeout=15).returncode==0,'OWNED_TLS_SETUP')
    require(subprocess.run(['docker','exec',state['container_id'],'psql','-XAt','-v','ON_ERROR_STOP=1','-U',state['admin_role'],'-d',state['database'],'-c','SELECT pg_reload_conf()'],capture_output=True,timeout=15).returncode==0,'OWNED_TLS_RELOAD')
    state['metadata_ca']=str(ca);registry.write_text(json.dumps(state,indent=2)+'\n')
    password=(private/'test_password').read_text().strip()
    admin_password=(private/'admin_password').read_text().strip()
    reader_password=uuid4().hex; key=Fernet.generate_key().decode()
    base.SECRET_BYTES=tuple(x.encode() for x in (password,admin_password,reader_password,key))
    suffix=uuid4().hex[:12];database='pipeline_source_'+suffix;role='pipeline_reader_'+suffix
    name='Pipeline Browser '+suffix
    report={'run_id':state['run_id'],'results':{},'protected_resources_touched':False,'production_sha256':production_hashes()}
    preview=any(a.startswith('--preview') for a in sys.argv)
    out=ROOT/('tests/v04/preview-results.json' if preview else 'tests/v04/live-results.json')
    def save():out.write_text(json.dumps(report,indent=2)+'\n')
    def connect(db,user,pw):
        return psycopg.connect(host='127.0.0.1',hostaddr='127.0.0.1',port=state['host_port'],dbname=db,user=user,password=pw,
            sslmode='verify-full',sslrootcert=state['metadata_ca'],sslcertmode='disable',require_auth='scram-sha-256',
            gssencmode='disable',passfile=os.devnull,connect_timeout=3,autocommit=True)
    control=api=listener=None;source_ids=[];pipeline_ids=[];created_db=created_role=False
    logpath=private/('pipeline_api_'+suffix+'.log')
    try:
        control=connect(state['database'],state['admin_role'],admin_password)
        require(control.info.server_version==180006,'PG18_IDENTITY')
        control.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE').format(sql.Identifier(role),sql.Literal(reader_password)));created_role=True
        control.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)));created_db=True
        with connect(database,state['admin_role'],admin_password) as target:
            target.execute('CREATE SCHEMA pipeline_demo')
            target.execute('CREATE TABLE pipeline_demo.orders (id integer PRIMARY KEY, customer_id integer NOT NULL, amount numeric(12,2) NOT NULL, region varchar(20), created_at timestamp with time zone NOT NULL DEFAULT now())')
            target.execute('CREATE TABLE pipeline_demo.customers (id integer PRIMARY KEY, name varchar(50) NOT NULL)')
            target.execute('CREATE TABLE pipeline_demo.totals (customer_id integer PRIMARY KEY, total numeric(18,2) NOT NULL, count bigint NOT NULL, region varchar(20))')
            target.execute(sql.SQL('GRANT USAGE ON SCHEMA pipeline_demo TO {}').format(sql.Identifier(role)))
            target.execute(sql.SQL('GRANT SELECT ON ALL TABLES IN SCHEMA pipeline_demo TO {}').format(sql.Identifier(role)))
        policy=private/('pipeline_policy_'+suffix+'.toml')
        policy.write_text(f'version=1\n[[targets]]\nhost="127.0.0.1"\nports=[{state["host_port"]}]\ncidrs=["127.0.0.1/32"]\n')
        env.update(DFM_DB_PASSWORD=password,DFM_DB_POOL_SIZE='2',DFM_DB_MAX_OVERFLOW='1',DFM_DB_POOL_TIMEOUT='5',DFM_DB_CONNECT_TIMEOUT='3',DFM_DB_POOL_PRE_PING='true',DFM_DB_POOL_RECYCLE='1800',DFM_DB_ISOLATION_LEVEL='READ COMMITTED',DATAFLOW_FERNET_KEY=key,DATAFLOW_SOURCE_CA=state['metadata_ca'],DATAFLOW_NETWORK_POLICY=str(policy))
        listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(20);port=listener.getsockname()[1]
        with logpath.open('wb') as log:
            api=subprocess.Popen([sys.executable,'-m','uvicorn','dataflow_manager.main:app','--fd',str(listener.fileno()),'--log-level','warning'],pass_fds=(listener.fileno(),),env=env,stdout=log,stderr=log)
        listener.close();listener=None
        def request(method,path,body=None):return base.request(port,method,path,body)
        for _ in range(100):
            require(api.poll() is None,'API_EXIT')
            try:
                if request('GET','/health')[0]==200:break
            except OSError:pass
            time.sleep(.05)
        else:raise RuntimeError('API_READY')
        # Two registered connections backed by one owned, independently disabled
        # fixture database. No source connections are needed after collection.
        bindings={};objects={}
        for label in ('Orders','Customers'):
            code,source=request('POST','/api/v1/sources',{'name':name+' '+label,'host':'127.0.0.1','port':state['host_port'],'database':database,'username':role,'password':reader_password})
            require(code==201,'SOURCE_CREATE');source_ids.append(source['id'])
            code,job=request('POST',f'/api/v1/sources/{source["id"]}/metadata/collections',{'schemas':['pipeline_demo']});require(code==202,'COLLECTION_START')
            deadline=time.monotonic()+65
            while time.monotonic()<deadline:
                code,current=request('GET','/api/v1/metadata/jobs/'+job['id']);require(code==200,'JOB_GET')
                if current['status']!='running':break
                time.sleep(.05)
            require(current['status']=='succeeded','COLLECTION_SUCCESS')
            snapshot=current['result']['id']
            code,listing=request('GET',f'/api/v1/metadata/snapshots/{snapshot}/objects?limit=100');require(code==200,'OBJECTS')
            objects[label]=listing
            for item in listing:
                if item['name'] not in ('orders','customers','totals'):continue
                code,binding=request('POST','/api/v1/pipelines/bindings',{'source_id':source['id'],'snapshot_id':snapshot,'object_index':item['id']})
                require(code==200,'BINDING');bindings[label+':'+item['name']]=binding
        report['results']['real_pg18_metadata_collection']='PASS';save()
        browser_base={k:v for k,v in os.environ.items() if not k.startswith(('PG','DFM_','DATAFLOW_'))}
        browser_env={**browser_base,'DFM_E2E_URL':f'http://127.0.0.1:{port}','PLAYWRIGHT_BROWSERS_PATH':str(ROOT/'frontend/.browsers'),
            'DFM_PIPELINE_NAME':name,'DFM_SOURCE_PORT':str(state['host_port']),'DFM_SOURCE_DATABASE':database,
            'DFM_SOURCE_USER':role,'DFM_SOURCE_PASSWORD':reader_password,
            'DFM_PIPELINE_REPORT':str(private/'pipeline-legacy-browser.json'),'DFM_PIPELINE_ARTIFACTS':str(private/'pipeline-legacy-artifacts')}
        if not preview:
            legacy=subprocess.run([str(ROOT/'frontend/node_modules/.bin/node'),str(ROOT/'frontend/node_modules/@playwright/test/cli.js'),'test','--config','playwright.pipeline.config.ts','--grep','legacy source'],cwd=ROOT/'frontend',env=browser_env,capture_output=True,timeout=120)
            (private/('pipeline_legacy_'+suffix+'.log')).write_bytes(legacy.stdout+legacy.stderr)
            require(legacy.returncode==0,'BROWSER_LEGACY_REGRESSION')
            report['results']['legacy_browser_crud_check']='PASS';save()
        control.execute(sql.SQL('ALTER DATABASE {} ALLOW_CONNECTIONS false').format(sql.Identifier(database)))
        require(control.execute('SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE datname=%s',(database,)).fetchone()[0]==0,'SOURCE_CONNECTION_CLEANUP')
        try:
            with connect(database,role,reader_password):pass
        except psycopg.OperationalError:pass
        else:raise RuntimeError('OFFLINE_SOURCE_PROBE')
        report['results']['source_database_disabled_before_design']='PASS';save()
        from sample import create_sample
        sample=create_sample(request,bindings,name+' · Sales model')
        pipeline_ids.append(sample['id'])
        (ROOT/'tests/v04/sample-pipeline.json').write_text(json.dumps({'name':'Sales model','definition':sample['definition'],'layout':sample['layout']},ensure_ascii=False,indent=2)+'\n')
        report['results']['offline_saved_pipeline_and_version']='PASS';save()
        url=f'http://127.0.0.1:{port}'
        print('PREVIEW_URL '+url+'/pipelines/'+sample['id'],flush=True)
        if preview:
            if '--preview-smoke' not in sys.argv:
                while True:time.sleep(.5)
            report['results']['preview_http_smoke']='PASS'
        else:
            browser_env={**browser_base,'DFM_E2E_URL':url,'PLAYWRIGHT_BROWSERS_PATH':str(ROOT/'frontend/.browsers'),
                'DFM_PIPELINE_ID':sample['id'],'DFM_PIPELINE_BINDINGS':json.dumps(bindings),'DFM_PIPELINE_NAME':name,
                'DFM_PIPELINE_REPORT':str(private/'pipeline-browser.json'),'DFM_PIPELINE_ARTIFACTS':str(private/'pipeline-browser-artifacts')}
            browser=subprocess.run([str(ROOT/'frontend/node_modules/.bin/node'),str(ROOT/'frontend/node_modules/@playwright/test/cli.js'),'test','--config','playwright.pipeline.config.ts','--grep','real saved'],cwd=ROOT/'frontend',env=browser_env,capture_output=True,timeout=600)
            (private/('pipeline_browser_'+suffix+'.log')).write_bytes(browser.stdout+browser.stderr)
            require(browser.returncode==0,'BROWSER_E2E')
            stats=json.loads((private/'pipeline-browser.json').read_text())['stats']
            require(stats['unexpected']==0 and stats['skipped']==0 and stats['expected']>=1,'BROWSER_SCOPE')
            report['browser_stats']=stats;report['results']['real_browser_e2e_offline_source']='PASS'
        require(control.execute('SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE datname=%s',(database,)).fetchone()[0]==0,'DESIGN_NO_SOURCE_CONNECTIONS')
        report['results']['no_source_sessions_after_design']='PASS';save()
        require(report['production_sha256']==production_hashes(),'PRODUCTION_CHANGED_DURING_RUN')
    except KeyboardInterrupt:
        report['preview_stopped']=True
    finally:
        errors=[];flags={}
        def cleanup(name,action):
            try:action();flags[name]=True
            except Exception:errors.append(name);flags[name]=False
        if api:
            def stop_api():
                api.terminate();api.wait(timeout=15)
            cleanup('api_stopped',stop_api)
        if listener:listener.close()
        if control:
            def clear_rows():
                rows=control.execute('SELECT id FROM public.pipelines WHERE name LIKE %s',(name+'%',)).fetchall()
                for (identifier,) in rows:control.execute('DELETE FROM public.pipelines WHERE id=%s',(identifier,))
                # Sources created by browser are identified by this run's UUID
                # name prefix in addition to the precollected source IDs.
                rows=control.execute('SELECT id FROM public.data_sources WHERE name LIKE %s',(name+'%',)).fetchall()
                for (identifier,) in rows:control.execute('DELETE FROM public.data_sources WHERE id=%s',(identifier,))
            cleanup('owned_rows_removed',clear_rows)
            if created_db:cleanup('owned_source_database_removed',lambda:control.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(database))))
            if created_role:cleanup('owned_reader_removed',lambda:control.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role))))
            control.close()
        report['cleanup']=flags;report['cleanup_errors']=errors;save()
        require(not errors,'CLEANUP_FAILED')
    print('PASS v04 isolated offline-source browser/preview lifecycle',flush=True)


if __name__=='__main__':
    try:run()
    except Exception as error:
        # Fixed test failure codes only. No raw psycopg/HTTP diagnostics.
        print('LIVE_FAILED '+(str(error) if isinstance(error,RuntimeError) else type(error).__name__),file=sys.stderr)
        sys.exit(1)
