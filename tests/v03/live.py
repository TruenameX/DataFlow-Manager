"""Attested PG18/PG14 metadata integration and real-browser harness.

Only new v03 PG18 and UUID-owned fixture schemas/roles/rows are modified.
PG14 uses fresh TLS overrides, preserving retained configuration and data.
Raw diagnostics remain private; stdout and public report contain fixed facts.
"""
import asyncio
import hashlib
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from uuid import UUID,uuid4

import psycopg
from psycopg import sql
from cryptography.fernet import Fernet

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'));sys.path.insert(0,str(ROOT/'tests/v03'))
from fixtures import create,cleanup
from v02.browser_harness import wait_target_ready, TARGET, require
from dataflow_manager.metadata.catalog import collect
from dataflow_manager.metadata.runner import MetadataRunner,CollectionError
from dataflow_manager.security.crypto import CryptoService
from dataflow_manager.security.network_policy import load_network_policy


def command(args,**kw):
    result=subprocess.run(args,capture_output=True,timeout=kw.pop('timeout',30),**kw)
    require(result.returncode==0,'COMMAND_'+Path(args[0]).name)
    return result.stdout


def production_hashes():
    paths=list((ROOT/"src/dataflow_manager").rglob("*.py"))+list((ROOT/"frontend/src").rglob("*.ts"))+list((ROOT/"frontend/src").rglob("*.tsx"))+list((ROOT/"frontend/src").rglob("*.css"))
    return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def run():
    initial_hashes=production_hashes()
    os.umask(0o077)
    ref=json.loads((ROOT/'tests/v03/stand-reference.json').read_text())
    registry=ROOT/ref['registry'];state=json.loads(registry.read_text());private=Path(state['private_dir'])
    require(state['purpose']=='v03_metadata_isolated' and state['metadata_revision']=='0003_metadata_snapshots','V03_STAND')
    require(private.is_dir() and not private.is_symlink() and private.stat().st_mode&0o077==0,'PRIVATE_MODE')
    cid=state['container_id'];info=json.loads(command(['docker','inspect',cid]))[0]
    require(info['Id']==cid and info['Config']['Labels']['dfm.test.run']==state['run_id'],'CONTAINER_ID')
    if not info['State']['Running']:
        command(['docker','start',cid]);info=json.loads(command(['docker','inspect',cid]))[0]
        bindings=info['NetworkSettings']['Ports']['5432/tcp'];require(len(bindings)==1 and bindings[0]['HostIp']=='127.0.0.1','LOOPBACK')
        state['host_port']=int(bindings[0]['HostPort']);state['server_address']=info['NetworkSettings']['Networks'][state['network']]['IPAddress'];registry.write_text(json.dumps(state,indent=2)+'\n')
    require(state['host_port']!=5432,'PROTECTED_PORT')
    for _ in range(80):
        if subprocess.run(['docker','exec',cid,'pg_isready','-U',state['admin_role'],'-d',state['database']],capture_output=True).returncode==0:break
        time.sleep(.2)
    env={k:v for k,v in os.environ.items() if not k.startswith('PG')}
    env.update(DFM_DB_HOST='127.0.0.1',DFM_DB_PORT=str(state['host_port']),DFM_DB_NAME=state['database'],DFM_DB_USER=state['test_role'],
        DFM_TEST_RUN_ID=str(UUID(hex=state['run_id'])),DFM_TEST_STAND_REGISTRY=str(registry),DFM_TEST_APPROVED_CLIENT_PORT=str(state['host_port']),DFM_TEST_EXPECTED_SERVER_ADDRESS=state['server_address'])
    spec=importlib.util.spec_from_file_location('v03_gate',ROOT/'tests/integration/isolated_pg18_gate.py');gate=importlib.util.module_from_spec(spec);spec.loader.exec_module(gate);gate.verify_stand(env)
    # Fresh per-run TLS avoids making preview depend on yesterday's fixture
    # certificate. Only this attested new v03 container's test files are replaced.
    from e2e_concurrent_snapshot import write_ephemeral_tls
    tls=private/('metadata_live_tls_'+uuid4().hex)
    ca,cert,keyfile=write_ephemeral_tls(tls)
    for source,dest in [(cert,'/tmp/dfm_metadata_cert.pem'),(keyfile,'/tmp/dfm_metadata_key.pem')]:
        command(['docker','cp',str(source),cid+':'+dest])
        command(['docker','exec','--user','root',cid,'chown','postgres:postgres',dest])
        command(['docker','exec','--user','root',cid,'chmod','600',dest])
    command(['docker','exec',cid,'psql','-XAt','-v','ON_ERROR_STOP=1','-U',state['admin_role'],'-d',state['database'],'-c','SELECT pg_reload_conf()'])
    state['metadata_ca']=str(ca);registry.write_text(json.dumps(state,indent=2)+'\n')

    pw18=(private/'test_password').read_text().strip();adminpw=(private/'admin_password').read_text().strip()
    pw14=(TARGET/'synthetic_password').read_text().strip();reader14='meta_reader_'+uuid4().hex;readerpw=uuid4().hex
    target_state=json.loads((TARGET/'resources.json').read_text());host,port=target_state['endpoint'].split(':');port14=int(port)
    require(host=='127.0.0.1' and port14 not in (5432,state['host_port']) and target_state['server_version']=='14.17','TARGET_ID')
    require(subprocess.run(['/usr/local/bin/pg_ctl','-D',str(TARGET/'data'),'status'],capture_output=True).returncode==3,'TARGET_STOPPED')
    require(target_state['directory']==str(TARGET),'TARGET_DIRECTORY')
    for name,value in [('listen_addresses','127.0.0.1'),('port',str(port14)),('ssl','on'),('hba_file',str(TARGET/'data/pg_hba.conf')),('data_directory',str(TARGET/'data'))]:
        require(command(['/usr/local/bin/postgres','-D',str(TARGET/'data'),'-C',name]).decode().strip()==value,'TARGET_CONFIG_'+name)
    require((TARGET/'data/pg_hba.conf').read_text().splitlines()==['local all all trust','hostssl all all 127.0.0.1/32 scram-sha-256','hostnossl all all 127.0.0.1/32 reject'],'TARGET_HBA')

    target=api=listener=None;control14=control18=None;schemas14=[];schemas18=[];source_ids=[];suffix=uuid4().hex[:12]
    browser_name='Browser v03 '+suffix
    evidence={'run_id':state['run_id'],'results':{},'protected_resources_touched':False,'production_sha256':initial_hashes}
    out=ROOT/('tests/v03/preview-results.json' if any(a.startswith('--preview') for a in sys.argv) else 'tests/v03/live-results.json')
    def save():out.write_text(json.dumps(evidence,indent=2)+'\n')
    logpath=private/('metadata_live_'+uuid4().hex+'.log')
    from v02 import browser_harness as base
    base.SECRET_BYTES=tuple(v.encode() for v in [pw18,adminpw,pw14,readerpw])
    def request(method,path,body=None):return base.request(apiport,method,path,body)
    def job(source,schemas=None,discover=False):
        code,value=request('POST',f'/api/v1/sources/{source}/metadata/'+('schemas' if discover else 'collections'),None if discover else {'schemas':schemas})
        require(code==202,'JOB_ADMIT')
        deadline=time.monotonic()+65
        while time.monotonic()<deadline:
            code,current=request('GET','/api/v1/metadata/jobs/'+value['id']);require(code==200,'JOB_POLL')
            if current['status']!='running':return current
            time.sleep(.05)
        raise RuntimeError('JOB_DEADLINE')
    try:
        with logpath.open('wb') as log:
            target=subprocess.Popen(['/usr/local/bin/postgres','-D',str(TARGET/'data'),'-c','ssl_cert_file='+str(tls/'server.pem'),'-c','ssl_key_file='+str(tls/'server.key')],stdout=log,stderr=log,env=env)
            wait_target_ready(target,host,port14)
            def connect(port,database,user,password):
                return psycopg.connect(host='127.0.0.1',hostaddr='127.0.0.1',port=port,dbname=database,user=user,password=password,
                    sslmode='verify-full',sslrootcert=str(ca),sslcertmode='disable',require_auth='scram-sha-256',gssencmode='disable',passfile=os.devnull,connect_timeout=3,autocommit=True)
            control14=connect(port14,'postgres','spike003',pw14)
            control18=connect(state['host_port'],state['database'],state['admin_role'],adminpw)
            require(control14.info.server_version==140017 and control18.info.server_version==180006,'VERSION_ID')
            control14.execute("SET log_statement='none'")
            control14.execute("SET log_min_error_statement='panic'")
            control14.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE').format(sql.Identifier(reader14),sql.Literal(readerpw)))
            schemas14=create(control14,suffix,reader14);schemas18=create(control18,suffix,state['test_role'])
            evidence['results']['fixture_pg14_pg18']='PASS';save()
            for version,port,db,user,password,schemas in [(14,port14,'postgres',reader14,readerpw,schemas14),(18,state['host_port'],state['database'],state['test_role'],pw18,schemas18)]:
                with connect(port,db,user,password) as connection:
                    require(not connection.execute('SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname=current_user').fetchone()[0],'NONADMIN_READER')
                    result=collect(connection,schemas)
                    objects=result['objects'];parent=next(o for o in objects if o['schema']==schemas[0] and o['name']=='Parent Name')
                    require(parent['constraints'][0]['column_names']==['Key A','keyB'],'PK_ORDER')
                    child=next(o for o in objects if o['name']=='child');fk=next(c for c in child['constraints'] if c['type']=='f')
                    require(fk['column_names']==['a','b'] and fk['referenced_column_names']==['Key A','keyB'],'FK_ORDER')
                    require(any(o['name']=='A"B\\Z' for o in objects) and any(o['schema']==schemas[3] for o in objects),'IDENTIFIERS')
                    require(any(o['kind']=='materialized_view' for o in objects) and any(o.get('definition') for o in objects),'VIEWS')
                    require(any(o['kind']=='type' for o in objects) and any(o['kind']=='sequence' for o in objects),'TYPES_SEQUENCES')
                    require(not any(o['name']=='hidden' for o in objects),'PRIVILEGE_FILTER')
                    require([c['name'] for c in parent['columns']]==['Key A','keyB','title','mood'],'COLUMN_ORDER')
                    require(parent['columns'][0]['data_type']=='integer' and parent['columns'][2]['default']=="'fixture'::text",'TYPE_DEFAULT')
                    amount=next(c for c in child['columns'] if c['name']=='amount')
                    require(amount['data_type']==schemas[0]+'.positive' and not amount['nullable'],'CUSTOM_TYPE_NULLABLE')
                    generated=next(c for c in child['columns'] if c['name']=='generated')
                    require(generated['generated']=='s' and 'a' in generated['default'],'GENERATED_ATTRIBUTE')
                    identity=next(o for o in objects if o['schema']==schemas[1] and o['name']=='Parent Name')['columns'][0]
                    require(identity['identity']=='a' and identity['data_type']=='bigint','IDENTITY_ATTRIBUTE')
                    require({'f','u','c'}<={c['type'] for c in child['constraints']},'CONSTRAINT_KINDS')
                    require(any(i['name']=='ix_child_expr' and 'WHERE' in i['definition'] for i in child['indexes']),'INDEX_DEFINITION')
                    require(parent['comment']=='Synthetic sensitive comment','OBJECT_COMMENT')
                    require(next(o for o in objects if o['name']=='mood' and o['kind']=='type')['enum_labels']==['ready','=sensitive'],'ENUM_LABELS')
                    require(next(o for o in objects if o['name']=='counter')['sequence'][0]['increment']=='1','SEQUENCE_PARAMETERS')
                    require(next(o for o in objects if o['name']=='events')['partition_key'] is not None,'PARTITION_KEY')

                evidence['results']['collector_pg'+str(version)]='PASS';save()
            key=Fernet.generate_key().decode();base.SECRET_BYTES+=(key.encode(),)
            policy=private/('metadata_policy_'+uuid4().hex+'.toml')
            policy.write_text(f'version=1\n[[targets]]\nhost="127.0.0.1"\nports=[{port14},{state["host_port"]}]\ncidrs=["127.0.0.1/32"]\n')
            env.update(DFM_DB_PASSWORD=pw18,DFM_DB_POOL_SIZE='2',DFM_DB_MAX_OVERFLOW='1',DFM_DB_POOL_TIMEOUT='5',DFM_DB_CONNECT_TIMEOUT='3',DFM_DB_POOL_PRE_PING='true',DFM_DB_POOL_RECYCLE='1800',DFM_DB_ISOLATION_LEVEL='READ COMMITTED',DATAFLOW_FERNET_KEY=key,DATAFLOW_SOURCE_CA=str(ca),DATAFLOW_NETWORK_POLICY=str(policy))
            listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(20);apiport=listener.getsockname()[1]
            api=subprocess.Popen([sys.executable,'-m','uvicorn','dataflow_manager.main:app','--fd',str(listener.fileno()),'--log-level','warning'],pass_fds=(listener.fileno(),),env=env,stdout=log,stderr=log);listener.close();listener=None
            for _ in range(100):
                require(api.poll() is None,'API_EXIT')
                try:
                    if request('GET','/health')[0]==200:break
                except OSError:pass
                time.sleep(.05)
            else:raise RuntimeError('API_READY')
            for version,port,db,user,password,schemas in [(14,port14,'postgres',reader14,readerpw,schemas14),(18,state['host_port'],state['database'],state['test_role'],pw18,schemas18)]:
                code,value=request('POST','/api/v1/sources',{'name':'Metadata PG'+str(version)+' '+suffix,'host':'127.0.0.1','port':port,'database':db,'username':user,'password':password})
                require(code==201,'SOURCE_CREATE');source_ids.append(value['id'])
                discover=job(value['id'],discover=True);require(discover['status']=='succeeded','DISCOVER')
                if version==14:
                    from target_sql_log import has_sql_event
                    offset=logpath.stat().st_size
                    require(request('POST','/api/v1/sources/'+value['id']+'/check')==(200,{'status':'success'}),'CHECK_NO_SQL_SUCCESS')
                    with logpath.open('rb') as audit:audit.seek(offset);checklog=audit.read()
                    require(not has_sql_event(checklog),'CHECK_STILL_NO_SQL')
                    offset=logpath.stat().st_size
                collected=job(value['id'],schemas);require(collected['status']=='succeeded','HTTP_COLLECT_'+str(version));snap=collected['result']
                if version==14:
                    with logpath.open('rb') as audit:audit.seek(offset);cataloglog=audit.read()
                    require(b'BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY' in cataloglog,'READ_ONLY_TRANSACTION')
                    require(all(secret not in cataloglog for secret in base.SECRET_BYTES),'WORKER_SECRET_LOG')
                    require(not any(marker in cataloglog for marker in [b'ANALYZE ',b'INSERT INTO',b'UPDATE ',b'DELETE FROM']), 'CATALOG_FORBIDDEN_SQL')
                    require(b'FROM pg_catalog.pg_class' in cataloglog and b'FROM pg_catalog.pg_attribute' in cataloglog,'CATALOG_ONLY_AUDIT')
                    evidence['results']['read_only_catalog_audit_check_no_sql']='PASS'

                require(not snap['stale'] and snap['source_revision']==value['updated_at'],'FRESH_REVISION')
                code,found=request('GET',f'/api/v1/metadata/snapshots/{snap["id"]}/objects?search='+__import__('urllib.parse',fromlist=['quote']).quote('A"B\\Z'))
                require(code==200 and len(found)==1,'RAW_IDENTIFIER_SEARCH')
                if version==14:snapshot14=snap
                else:snapshot18=snap
                evidence['results']['http_worker_pg'+str(version)]='PASS';save()
            if any(a.startswith('--preview') for a in sys.argv):
                import http.client
                probe=http.client.HTTPConnection('127.0.0.1',apiport,timeout=5);probe.request('GET','/metadata');response=probe.getresponse();require(response.status==200 and b'<div id="root">' in response.read(),'PREVIEW_SPA');probe.close()
                print(f'PREVIEW http://127.0.0.1:{apiport}/metadata',flush=True)
                if '--preview-smoke' in sys.argv:
                    evidence['results']['preview_http_smoke']='PASS';save()
                    raise PreviewComplete()
                try:
                    while api.poll() is None:time.sleep(.5)
                except KeyboardInterrupt:
                    pass
                raise PreviewComplete()
            # Immutable trigger tested as the snapshot table owner, not merely a denied runtime grant.
            prep=(private/'prep_password').read_text().strip()
            with connect(state['host_port'],state['database'],state['preparation_role'],prep) as owner:
                try:owner.execute('UPDATE public.metadata_snapshots SET format_version=1 WHERE id=%s',(snapshot14['id'],))
                except psycopg.Error as error:require(error.sqlstate=='55000','IMMUTABLE_TRIGGER')
                else:raise RuntimeError('MUTABLE_SNAPSHOT')
            evidence['results']['immutable_snapshot']='PASS'
            # Changed test schema creates a new revision; previous snapshot remains immutable.
            control14.execute(sql.SQL('ALTER TABLE {}.child ADD COLUMN changed text').format(sql.Identifier(schemas14[0])))
            control14.execute(sql.SQL('DROP TABLE {}."Parent Name"').format(sql.Identifier(schemas14[1])))
            control14.execute(sql.SQL('CREATE TABLE {}.added (id integer)').format(sql.Identifier(schemas14[1])))
            control14.execute(sql.SQL('GRANT SELECT ON {}.added TO {}').format(sql.Identifier(schemas14[1]),sql.Identifier(reader14)))
            updated=job(source_ids[0],schemas14);require(updated['status']=='succeeded','REFRESH');snapshot_changed=updated['result']
            code,comparison=request('POST','/api/v1/metadata/compare',{'left':snapshot14['id'],'right':snapshot_changed['id']})
            require(code==200 and comparison['counts']['modified']>=1 and comparison['counts']['added']>=1 and comparison['counts']['removed']>=1,'SNAPSHOT_COMPARE')
            # Fail update after config changes; retained prior snapshot is stale and remains current.
            request('PATCH','/api/v1/sources/'+source_ids[0],{'password':'wrong-'+uuid4().hex})
            failed=job(source_ids[0],schemas14);require(failed['status']=='failed','FAILED_REFRESH')
            code,current=request('GET','/api/v1/sources/'+source_ids[0]+'/metadata/current')
            require(code==200 and current['id']==snapshot_changed['id'] and current['stale'],'PREVIOUS_SNAPSHOT')
            request('PATCH','/api/v1/sources/'+source_ids[0],{'password':readerpw})
            evidence['results']['comparison_failed_refresh_stale_previous']='PASS';save()
            # Deterministic service race: collect first, PATCH, then attempt real atomic publish.
            from dataflow_manager.db.config import load_database_config
            from dataflow_manager.db.session import _create_intermediate_resources
            from dataflow_manager.metadata.service import MetadataService
            from dataflow_manager.services.sources import ServiceError,SourceService
            engine,factory=_create_intermediate_resources(load_database_config(env))
            try:
                source=SourceService(factory,None).get(UUID(source_ids[0]));request('PATCH','/api/v1/sources/'+source_ids[0],{'name':'Metadata PG14 '+suffix+' edited'})
                try:MetadataService(factory).run('publish',UUID(source_ids[0]),source.updated_at,result,write=True)
                except ServiceError as error:require(error.code=='metadata_conflict','RACE_CONFLICT')
                else:raise RuntimeError('RACE_PUBLISHED')
            finally:engine.dispose()
            evidence['results']['config_publication_race']='PASS';save()
            # Hold catalog reads briefly so PATCH/DELETE happens while the
            # actual worker is running, then let its successful read finish.
            def race(source_id, mutate):
                control14.execute('BEGIN')
                try:
                    control14.execute('LOCK TABLE pg_catalog.pg_constraint IN ACCESS EXCLUSIVE MODE')
                    code,admitted=request('POST',f'/api/v1/sources/{source_id}/metadata/collections',{'schemas':schemas14})
                    require(code==202,'RACE_ADMISSION')
                    deadline=time.monotonic()+3
                    while time.monotonic()<deadline:
                        control14.execute('SELECT pg_catalog.pg_stat_clear_snapshot()')
                        if control14.execute("SELECT 1 FROM pg_catalog.pg_stat_activity WHERE usename=%s AND wait_event_type='Lock'",(reader14,)).fetchone():break
                        time.sleep(.01)
                    else:
                        _,observed=request('GET','/api/v1/metadata/jobs/'+admitted['id'])
                        evidence['race_probe']={'job_status':observed.get('status'),'job_error':observed.get('error'),
                            'activity':control14.execute("SELECT state,wait_event_type,wait_event FROM pg_catalog.pg_stat_activity WHERE usename=%s",(reader14,)).fetchall()}
                        save()
                        raise RuntimeError('RACE_WORKER_NOT_BLOCKED')
                    mutate(admitted)
                finally:control14.execute('COMMIT')
                deadline=time.monotonic()+5
                while time.monotonic()<deadline:
                    code,value=request('GET','/api/v1/metadata/jobs/'+admitted['id'])
                    require(code==200,'RACE_JOB_POLL')
                    if value['status']!='running':return value
                    time.sleep(.03)
                raise RuntimeError('RACE_JOB_TIMEOUT')
            conflict=race(source_ids[0],lambda _:request('PATCH','/api/v1/sources/'+source_ids[0],{'name':'Metadata PG14 '+suffix+' race'}))
            require(conflict['status']=='failed' and conflict.get('error')=='metadata_conflict','RUNNING_PATCH_PUBLICATION')
            code,temporary=request('POST','/api/v1/sources',{'name':'Metadata PG14 '+suffix+' delete','host':'127.0.0.1','port':port14,'database':'postgres','username':reader14,'password':readerpw})
            require(code==201,'RACE_DELETE_CREATE');source_ids.append(temporary['id'])
            deleted=race(temporary['id'],lambda _:request('DELETE','/api/v1/sources/'+temporary['id']))
            require(deleted['status']=='failed' and deleted.get('error')=='source_not_found','RUNNING_DELETE_PUBLICATION')
            evidence['results']['real_running_patch_delete_races']='PASS';save()
            def cancel_running(admitted):
                require(request('POST','/api/v1/sources/'+source_ids[0]+'/metadata/collections',{'schemas':schemas14})[0]==409,'DUPLICATE_COLLECTION_ADMITTED')
                code,cancelled=request('DELETE','/api/v1/metadata/jobs/'+admitted['id'])
                require(code==200 and cancelled['status']=='cancelled','REAL_CANCEL_OUTCOME')
                require(request('DELETE','/api/v1/metadata/jobs/'+admitted['id'])[1]['status']=='cancelled','REPEATED_CANCEL_OUTCOME')
            cancelled=race(source_ids[0],cancel_running)
            require(cancelled['status']=='cancelled','CANCEL_PUBLISHED')
            code,prior=request('GET','/api/v1/sources/'+source_ids[0]+'/metadata/current')
            require(code==200 and prior['id']==snapshot_changed['id'],'CANCEL_REPLACED_SNAPSHOT')
            deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                control14.execute('SELECT pg_catalog.pg_stat_clear_snapshot()')
                if not control14.execute('SELECT 1 FROM pg_catalog.pg_stat_activity WHERE usename=%s',(reader14,)).fetchone():break
                time.sleep(.05)
            else:raise RuntimeError('CANCEL_SOURCE_CONNECTION_RETAINED')
            evidence['results']['real_cancel_dedup_connection_cleanup']='PASS';save()
            quoted=__import__('urllib.parse',fromlist=['quote']).quote('A"B\\Z')
            code,hits=request('GET','/api/v1/metadata/search?search='+quoted)
            require(code==200 and any(v['name']=='A"B\\Z' for v in hits),'GLOBAL_QUOTED_SEARCH')
            code,hits=request('GET','/api/v1/metadata/search?search=Metadata')
            require(code==200 and any(v['kind']=='source' for v in hits),'GLOBAL_SOURCE_SEARCH')
            evidence['results']['global_repository_search']='PASS';save()


            # Actual statement lock timeout and shorter supervisor deadline on
            # the isolated PG14 catalogs, using the same nonadmin TLS worker.
            payload={'host':'127.0.0.1','port':port14,'database':'postgres','username':reader14,
                'token':CryptoService(key).encrypt(readerpw),'fernet_key':key,'ca_file':str(ca),
                'policy':[{'host':'127.0.0.1','ports':[port14],'cidrs':['127.0.0.1/32']}],
                'schemas':schemas14,'discover':False}
            async def limited(budget,cleanup_timeout):
                runner=MetadataRunner(budget=budget,cleanup_timeout=cleanup_timeout)
                started=time.monotonic()
                try:await runner.run(uuid4(),payload)
                except CollectionError as error:require(error.code=='timeout','DEADLINE_CATEGORY')
                else:raise RuntimeError('DEADLINE_NOT_ENFORCED')
                require(not runner.active and not runner.reapers,'DEADLINE_REAP')
                require(time.monotonic()-started<budget+.5,'DEADLINE_BOUND')
                await runner.shutdown()
            with control14.transaction():
                control14.execute('LOCK TABLE pg_catalog.pg_constraint IN ACCESS EXCLUSIVE MODE')
                asyncio.run(limited(5,1))
                asyncio.run(limited(.6,.2))
            evidence['results']['real_statement_timeout_deadline_cleanup']='PASS';save()
            # Bound actual catalog volume without creating thousands of objects:
            # a real persisted catalog comment exceeds the documented text bound.
            control14.execute(sql.SQL('COMMENT ON TABLE {}.child IS {}').format(sql.Identifier(schemas14[0]),sql.Literal('x'*16385)))
            limited_job=job(source_ids[0],schemas14)
            require(limited_job['status']=='failed' and limited_job.get('error')=='result_limit','CATALOG_VOLUME_BOUND')
            control14.execute(sql.SQL('COMMENT ON TABLE {}.child IS NULL').format(sql.Identifier(schemas14[0])))
            code,retained=request('GET','/api/v1/sources/'+source_ids[0]+'/metadata/current')
            require(code==200 and retained['id']==snapshot_changed['id'],'LIMIT_PRESERVES_CURRENT')
            evidence['results']['real_result_limit_previous_preserved']='PASS';save()
            # Exercise retention/delete/cascade with already-collected immutable
            # PG18 catalog data, avoiding twenty needless external collections.
            code,retention_source=request('POST','/api/v1/sources',{'name':'Metadata PG18 '+suffix+' retention','host':'127.0.0.1','port':state['host_port'],'database':state['database'],'username':state['test_role'],'password':pw18})
            require(code==201,'RETENTION_SOURCE');source_ids.append(retention_source['id'])
            engine,factory=_create_intermediate_resources(load_database_config(env))
            try:
                service=MetadataService(factory);retention_id=UUID(retention_source['id'])
                revision=SourceService(factory,None).get(retention_id).updated_at
                for _ in range(20):service.run('publish',retention_id,revision,result,write=True)
                require(len(service.run('history',retention_id))==20,'RETENTION_COUNT')
                try:service.run('publish',retention_id,revision,result,write=True)
                except ServiceError as error:require(error.code=='retention_limit','RETENTION_ERROR')
                else:raise RuntimeError('RETENTION_UNBOUNDED')
                history=service.run('history',retention_id);deleted_current=history[0]['id'];previous=history[1]['id']
                service.run('delete',UUID(deleted_current),write=True)
                history=service.run('history',retention_id)
                require(len(history)==19 and history[0]['id']==previous,'DELETE_CURRENT_FALLBACK')
                service.run('delete',UUID(history[-1]['id']),write=True)
                require(len(service.run('history',retention_id))==18,'DELETE_HISTORY')
                require(request('DELETE','/api/v1/sources/'+str(retention_id))[0]==204,'RETENTION_SOURCE_DELETE')
                require(control18.execute('SELECT count(*) FROM public.metadata_snapshots WHERE source_id=%s',(retention_id,)).fetchone()[0]==0,'SNAPSHOT_SOURCE_CASCADE')
            finally:engine.dispose()
            evidence['results']['repository_retention_history_delete_cascade']='PASS';save()
            # Browser uses existing real source snapshots and can collect through the UI.
            browser_env={**env,'DFM_E2E_URL':f'http://127.0.0.1:{apiport}','PLAYWRIGHT_BROWSERS_PATH':str(ROOT/'frontend/.browsers'),
                'DFM_METADATA_SOURCE':source_ids[0],'DFM_METADATA_SOURCE18':source_ids[1],'DFM_METADATA_SCHEMA':schemas14[0],
                'DFM_E2E_TARGET_PORT':str(port14),'DFM_E2E_TARGET_PASSWORD':pw14,'DFM_E2E_SOURCE_NAME':browser_name,'DFM_E2E_SKIP_SCREENSHOTS':'1',
                'DFM_METADATA_REPORT':str(private/'metadata-browser.private.json'),'DFM_METADATA_ARTIFACTS':str(private/'metadata-artifacts')}
            browser=subprocess.run([str(ROOT/'frontend/node_modules/.bin/node'),str(ROOT/'frontend/node_modules/@playwright/test/cli.js'),'test','--config','playwright.metadata.config.ts'],cwd=ROOT/'frontend',env=browser_env,capture_output=True,timeout=600)
            (private/('metadata_browser_'+uuid4().hex+'.log')).write_bytes(browser.stdout+browser.stderr)
            require(browser.returncode==0,'BROWSER_E2E')
            browser_report=json.loads((private/'metadata-browser.private.json').read_text())
            require(browser_report['stats']['expected']==2 and browser_report['stats']['skipped']==0 and browser_report['stats']['unexpected']==0,'BROWSER_SCOPE')
            evidence['results']['browser_e2e']='PASS'
            evidence['results']['browser_legacy_crud_check_regression']='PASS';save()
            # Real offline source: stop our PG14 child, repository endpoints still serve the saved structure.
            require((TARGET/'data/postmaster.pid').read_text().splitlines()[0]==str(target.pid),'STOP_OWNED_TARGET')
            command(['/usr/local/bin/pg_ctl','-D',str(TARGET/'data'),'stop','-m','fast','-w']);target.wait(5)
            code,offline=request('GET',f'/api/v1/metadata/snapshots/{snapshot_changed["id"]}/objects')
            require(code==200 and offline,'OFFLINE_REPOSITORY')
            failed=job(source_ids[0],schemas14);require(failed['status']=='failed','UNAVAILABLE_SOURCE')
            evidence['results']['offline_browsing_unavailable_update']='PASS';save()
            offline_browser=subprocess.run([str(ROOT/'frontend/node_modules/.bin/node'),str(ROOT/'frontend/tests/e2e/offline.mjs')],cwd=ROOT/'frontend',env=browser_env,capture_output=True,timeout=60)
            (private/('metadata_offline_browser_'+uuid4().hex+'.log')).write_bytes(offline_browser.stdout+offline_browser.stderr)
            require(offline_browser.returncode==0,'OFFLINE_BROWSER')
            evidence['results']['offline_real_browser']='PASS';save()

            # Restart only our target to remove the UUID fixture schemas and reader role.
            target=subprocess.Popen(['/usr/local/bin/postgres','-D',str(TARGET/'data'),'-c','ssl_cert_file='+str(tls/'server.pem'),'-c','ssl_key_file='+str(tls/'server.key')],stdout=log,stderr=log,env=env);wait_target_ready(target,host,port14)
            control14.close();control14=connect(port14,'postgres','spike003',pw14)
    finally:
        cleanup_errors=[]
        flags={'owned_schemas_removed':False,'owned_source_rows_removed':False,'api_stopped':False,'pg14':'unknown','pg18':'unknown'}
        def guarded(name,action):
            try:action()
            except Exception:cleanup_errors.append(name)
        if listener is not None:listener.close()
        def stop_api():
            if api is not None and api.poll() is None:
                api.terminate()
                try:api.wait(8)
                except subprocess.TimeoutExpired:api.kill();api.wait(5)
            flags['api_stopped']=api is None or api.poll() is not None
        guarded('api_stop',stop_api)
        def clean_sources_and_pg18():
            nonlocal control18
            if control18 is None or control18.closed:
                control18=psycopg.connect(host='127.0.0.1',port=state['host_port'],dbname=state['database'],user=state['admin_role'],password=adminpw,sslmode='verify-full',sslrootcert=str(ca),autocommit=True)
            ids=[UUID(v) for v in source_ids]
            browser_rows=control18.execute('SELECT id,name FROM public.data_sources WHERE name=ANY(%s)',([browser_name,browser_name+' edited'],)).fetchall()
            ids += [identifier for identifier,_ in browser_rows]
            rows=control18.execute('SELECT id,name FROM public.data_sources WHERE id=ANY(%s::uuid[])',(ids,)).fetchall()
            require(all((name.startswith('Metadata PG') and suffix in name) or name in (browser_name,browser_name+' edited') for _,name in rows),'OWNED_SOURCE_IDENTITY')
            control18.execute('DELETE FROM public.data_sources WHERE id=ANY(%s::uuid[])',(ids,))
            require(not control18.execute('SELECT id FROM public.data_sources WHERE id=ANY(%s::uuid[])',(ids,)).fetchall(),'SOURCE_ROWS_REMAIN')
            flags['owned_source_rows_removed']=True
            cleanup(control18,schemas18)
            require(not control18.execute('SELECT nspname FROM pg_catalog.pg_namespace WHERE nspname=ANY(%s)',(schemas18,)).fetchall(),'PG18_SCHEMAS_REMAIN')
            control18.close()
        guarded('pg18_fixture_cleanup',clean_sources_and_pg18)
        def clean_pg14():
            nonlocal control14,target
            if not schemas14 and control14 is None:
                return
            if target is None or target.poll() is not None:
                require(subprocess.run(['/usr/local/bin/pg_ctl','-D',str(TARGET/'data'),'status'],capture_output=True).returncode==3,'TARGET_RESTART_ID')
                with logpath.open('ab') as log:
                    target=subprocess.Popen(['/usr/local/bin/postgres','-D',str(TARGET/'data'),'-c','ssl_cert_file='+str(tls/'server.pem'),'-c','ssl_key_file='+str(tls/'server.key')],stdout=log,stderr=log,env=env)
                wait_target_ready(target,host,port14)
            if control14 is not None:control14.close()
            control14=psycopg.connect(host='127.0.0.1',port=port14,dbname='postgres',user='spike003',password=pw14,sslmode='verify-full',sslrootcert=str(ca),autocommit=True)
            control14.execute("SET log_statement='none'")
            cleanup(control14,schemas14)
            control14.execute(sql.SQL('DROP ROLE IF EXISTS {}').format(sql.Identifier(reader14)))
            require(not control14.execute('SELECT nspname FROM pg_catalog.pg_namespace WHERE nspname=ANY(%s)',(schemas14,)).fetchall(),'PG14_SCHEMAS_REMAIN')
            control14.close()
            flags['owned_schemas_removed']='pg18_fixture_cleanup' not in cleanup_errors
        guarded('pg14_fixture_cleanup',clean_pg14)
        def stop_target():
            if target is not None and target.poll() is None:
                require((TARGET/'data/postmaster.pid').read_text().splitlines()[0]==str(target.pid),'TARGET_CLEANUP_ID')
                command(['/usr/local/bin/pg_ctl','-D',str(TARGET/'data'),'stop','-m','fast','-w']);target.wait(5)
            require(subprocess.run(['/usr/local/bin/pg_ctl','-D',str(TARGET/'data'),'status'],capture_output=True).returncode==3,'TARGET_NOT_STOPPED')
            flags['pg14']='stopped'
        guarded('pg14_stop',stop_target)
        def stop_stand():
            info=json.loads(command(['docker','inspect',cid]))[0]
            require(info['Id']==cid and info['Config']['Labels']['dfm.test.run']==state['run_id'],'FINAL_CONTAINER_ID')
            command(['docker','stop','--time','15',cid])
            require(json.loads(command(['docker','inspect',cid]))[0]['State']['Status']=='exited','PG18_NOT_STOPPED')
            flags['pg18']='exited'
        guarded('pg18_stop',stop_stand)
        evidence['cleanup']=flags
        evidence['cleanup_errors']=cleanup_errors
        save()
        require(not cleanup_errors,'CLEANUP_FAILED')
        require(initial_hashes==production_hashes(),'PRODUCTION_CHANGED_DURING_RUN')
    print('PASS v03 real PostgreSQL14/18 metadata + browser E2E; isolated cleanup')

class PreviewComplete(Exception):
    pass


def main():
    reference=json.loads((ROOT/'tests/v03/stand-reference.json').read_text())
    state=json.loads((ROOT/reference['registry']).read_text())
    private=Path(state['private_dir'])
    require(private.parent==ROOT/'tests/integration' and private.name=='.pg18_'+state['run_id'] and not private.is_symlink() and private.stat().st_mode&0o077==0,'LOCK_PRIVATE_DIR')
    lock=open(private/'metadata_live.lock','a')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise RuntimeError('LIVE_RESOURCE_IN_USE') from None
    try:
        run()
    finally:
        # Covers preflight failures after Dockerstart but before the inner try.
        reference=json.loads((ROOT/'tests/v03/stand-reference.json').read_text())
        path=ROOT/reference['registry']
        require(path.parent==ROOT/'tests/integration','REGISTRY_PATH')
        state=json.loads(path.read_text())
        require(state.get('purpose')=='v03_metadata_isolated' and state['container_id']==reference['container_id'],'OUTER_STAND_ID')
        info=json.loads(command(['docker','inspect',state['container_id']]))[0]
        require(info['Id']==state['container_id'] and info['Config']['Labels'].get('dfm.test.run')==state['run_id'],'OUTER_CONTAINER_ID')
        if info['State']['Running']:
            command(['docker','stop','--time','15',state['container_id']])
        final=json.loads(command(['docker','inspect',state['container_id']]))[0]['State']['Status']
        (ROOT/'tests/v03/stand-final-state.json').write_text(json.dumps({'container_id':state['container_id'],'status':final,'protected_resources_touched':False},indent=2)+'\n')
        require(final=='exited','OUTER_STAND_STOP')
        lock.close()

if __name__=='__main__':
    try:main()
    except PreviewComplete:
        print('PASS preview stopped; isolated cleanup completed')
    except Exception as error:
        trace=error.__traceback__;line=0
        while trace:
            if trace.tb_frame.f_code.co_filename==__file__:line=trace.tb_lineno
            trace=trace.tb_next
        print('V03_LIVE_FAILED',type(error).__name__,line,str(error) if isinstance(error,RuntimeError) else '',file=sys.stderr);sys.exit(1)
