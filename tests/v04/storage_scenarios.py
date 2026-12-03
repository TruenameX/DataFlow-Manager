"""Real storage/domain acceptance on the UUID-attested v04 stand only.

No infrastructure is created or stopped. Credentials and raw driver failures never
leave the private process. Fixture schemas/roles/rows are UUID-owned and removed.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
import time
from uuid import UUID,uuid4

import psycopg
from psycopg import sql
from cryptography.fernet import Fernet
from sqlalchemy import text

ROOT=Path(__file__).resolve().parents[2]
from dataflow_manager.db.config import load_database_config
from dataflow_manager.db.session import _create_intermediate_resources
from dataflow_manager.metadata.catalog import collect
from dataflow_manager.metadata.service import MetadataService
from dataflow_manager.pipelines.service import PipelineService
from dataflow_manager.security.crypto import CryptoService
from dataflow_manager.services.sources import SourceService,ServiceError


def require(value,code):
    if not value:
        raise RuntimeError(code)


def expected(code,operation):
    try:
        operation()
    except ServiceError as error:
        require(error.code==code,'ERROR_CLASSIFICATION')
    else:
        raise RuntimeError('EXPECTED_'+code)


def build_definition(source_binding,target_binding):
    columns=[c for c in source_binding['columns'] if not c['generated']]
    targets={c['name']:c for c in target_binding['columns']}
    return {'format_version':1,'nodes':[
        {'id':'source','type':'Source','label':'Input','config':{'binding':source_binding,'columns':[c['id'] for c in columns]}},
        {'id':'mapping','type':'Mapping','label':'Mapping','config':{'binding':target_binding,'fields':[
            {'target':targets[c['name']]['id'],'expression':{'kind':'attribute','id':'source:'+c['id']}}
            for c in columns if c['name'] in targets and not targets[c['name']]['generated']]}},
        {'id':'target','type':'Target','label':'Target','config':{'binding':target_binding,'mode':'append','conflict_keys':[],'update_columns':[]}},
    ],'edges':[
        {'id':'e1','source':'source','source_port':'out','target':'mapping','target_port':'in'},
        {'id':'e2','source':'mapping','source_port':'out','target':'target','target_port':'in'},
    ]}


def run():
    ref=json.loads((ROOT/'tests/v04/stand-reference.json').read_text())
    require(ref['run_id']=='1d18ad97a7b848ef961af13688d650af','ATTESTED_V04_RUN')
    registry=ROOT/ref['registry'];state=json.loads(registry.read_text());private=Path(state['private_dir'])
    require(private.is_relative_to(ROOT) and private.is_dir() and not private.is_symlink() and private.stat().st_mode&0o077==0,'PRIVATE_MODE')
    require(state['purpose']=='v04_pipeline_isolated' and state['metadata_revision']=='0004_pipelines' and state['host_port']!=5432,'STAND_PURPOSE')
    env={k:v for k,v in os.environ.items() if not k.startswith('PG')}
    env.update(DFM_DB_HOST='127.0.0.1',DFM_DB_PORT=str(state['host_port']),DFM_DB_NAME=state['database'],DFM_DB_USER=state['test_role'],
        DFM_TEST_RUN_ID=str(UUID(hex=state['run_id'])),DFM_TEST_STAND_REGISTRY=str(registry),
        DFM_TEST_APPROVED_CLIENT_PORT=str(state['host_port']),DFM_TEST_EXPECTED_SERVER_ADDRESS=state['server_address'])
    spec=importlib.util.spec_from_file_location('pipeline_stand_gate',ROOT/'tests/integration/isolated_pg18_gate.py')
    gate=importlib.util.module_from_spec(spec);spec.loader.exec_module(gate);gate.verify_stand(env)
    env.update(DFM_DB_PASSWORD=(private/'test_password').read_text().strip(),DFM_DB_POOL_SIZE='3',DFM_DB_MAX_OVERFLOW='1',
        DFM_DB_POOL_TIMEOUT='5',DFM_DB_CONNECT_TIMEOUT='3',DFM_DB_POOL_PRE_PING='true',DFM_DB_POOL_RECYCLE='1800',DFM_DB_ISOLATION_LEVEL='READ COMMITTED')
    engine,factory=_create_intermediate_resources(load_database_config(env))
    key=Fernet.generate_key().decode();crypto=CryptoService(key)
    sources=SourceService(factory,crypto);metadata=MetadataService(factory);pipelines=PipelineService(factory)
    suffix=uuid4().hex;schema='pipeline_'+suffix;reader='pipeline_reader_'+suffix;readerpw=uuid4().hex
    resources={'schemas':[schema],'roles':[reader],'pipeline_ids':[],'source_ids':[]}
    results={};report={'stand_run_id':state['run_id'],'server_version':180006,'results':results,'protected_resources_touched':False,
                       'fixture_resources':resources,'cleanup':'pending'}
    report_path=ROOT/'tests/v04/storage-results.json'
    def save():report_path.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
    def connect(user,password):
        return psycopg.connect(host='127.0.0.1',hostaddr='127.0.0.1',port=state['host_port'],dbname=state['database'],
            user=user,password=password,sslmode='verify-full',sslrootcert=state['metadata_ca'],sslcertmode='disable',
            require_auth='scram-sha-256',gssencmode='disable',passfile=os.devnull,connect_timeout=3,autocommit=True)
    control=None
    try:
        control=connect(state['admin_role'],(private/'admin_password').read_text().strip())
        require(control.info.server_version==180006,'SERVER_VERSION')
        control.execute("SET log_statement='none'");control.execute("SET log_min_error_statement='panic'")
        control.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE').format(sql.Identifier(reader),sql.Literal(readerpw)))
        control.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(state['database']),sql.Identifier(reader)))
        control.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        control.execute(sql.SQL('GRANT USAGE ON SCHEMA {} TO {}').format(sql.Identifier(schema),sql.Identifier(reader)))
        for name in ('Input Data','Target'):
            control.execute(sql.SQL('CREATE TABLE {}.{} ("Key A" integer NOT NULL,"keyB" integer NOT NULL,"Название" varchar(100) DEFAULT \'synthetic-sensitive-default\',PRIMARY KEY("Key A","keyB"))').format(sql.Identifier(schema),sql.Identifier(name)))
        control.execute(sql.SQL('COMMENT ON TABLE {}."Input Data" IS \'synthetic-sensitive-comment\'').format(sql.Identifier(schema)))
        control.execute(sql.SQL('GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}').format(sql.Identifier(schema),sql.Identifier(reader)))
        with connect(reader,readerpw) as connection:
            payload=collect(connection,[schema])
        require(len(payload['objects'])==2,'REAL_CATALOG_OBJECTS')
        source=sources.create({'name':'Storage '+suffix,'host':'127.0.0.1','port':state['host_port'],
            'database':state['database'],'username':reader,'password':readerpw})
        source_id=source.id;resources['source_ids'].append(str(source_id))
        snapshot=metadata.run('publish',source_id,source.updated_at,payload,write=True)
        indexes={o['name']:i for i,o in enumerate(payload['objects'])}
        left=pipelines.run('binding',source_id,UUID(snapshot['id']),indexes['Input Data'])
        right=pipelines.run('binding',source_id,UUID(snapshot['id']),indexes['Target'])
        require('synthetic-sensitive' not in json.dumps([left,right]),'CONFIDENTIAL_EXCERPT')
        require(right['unique_keys'][0]['columns']==['c1','c2'],'COMPOSITE_KEY_ORDER')
        results['real_collector_saved_bindings']='PASS';save()
        # Source credentials now cannot log in. All following design operations
        # use the app role and saved Metadata Repository, never the reader role.
        control.execute(sql.SQL('ALTER ROLE {} NOLOGIN').format(sql.Identifier(reader)))
        results['source_reader_disabled_before_design']='PASS';save()
        draft=pipelines.run('create',{'name':'Draft '+suffix},write=True);pid=UUID(draft['id']);resources['pipeline_ids'].append(str(pid))
        require(draft['validation']['state']=='INVALID','INVALID_DRAFT_ALLOWED')
        expected('pipeline_invalid',lambda:pipelines.run('save_version',pid,1,write=True))
        graph=build_definition(left,right)
        draft=pipelines.run('update',pid,{'expected_revision':1,'definition':graph},write=True)
        require(draft['validation']['structural_valid'],'BOUND_GRAPH_VALID')
        require(not any(i['severity']=='ERROR' for i in draft['validation']['issues']),'BOUND_NO_ERRORS')
        results['crud_invalid_draft_and_offline_design']='PASS';save()
        version1=pipelines.run('save_version',pid,draft['revision'],write=True)
        plan1=pipelines.run('plan',pid,1);preview1=pipelines.run('preview',pid,1)
        require(plan1['ready'] and not plan1['execution_supported'] and preview1['executed'] is False,'DECLARATIVE_PLAN')
        require(all(f['sql'].lstrip().startswith(('SELECT','WITH')) for f in preview1['fragments']),'SELECT_ONLY')
        require('synthetic-sensitive' not in json.dumps([plan1,preview1]),'SAFE_PLAN')
        # DB trigger enforces immutability even for administrative direct SQL.
        try:
            control.execute('UPDATE public.pipeline_versions SET name=name WHERE pipeline_id=%s AND number=1',(pid,))
        except psycopg.Error as error:
            require(error.sqlstate=='55000','IMMUTABLE_TRIGGER_CODE')
        else:
            raise RuntimeError('IMMUTABLE_TRIGGER_MISSING')
        results['immutable_versions_plan_preview']='PASS';save()
        fresh=pipelines.run('get',pid);rev=fresh['revision']
        def edit(name):
            try:
                pipelines.run('update',pid,{'expected_revision':rev,'name':name},write=True)
                return 'saved'
            except ServiceError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(edit,['Concurrent A '+suffix,'Concurrent B '+suffix]))
        require(sorted(outcomes)==['pipeline_conflict','saved'],'OPTIMISTIC_LOCK')
        expected('pipeline_conflict',lambda:pipelines.run('delete',pid,rev,write=True))
        fresh=pipelines.run('get',pid)
        version2=pipelines.run('save_version',pid,fresh['revision'],write=True)
        require(version2['number']==2 and len(pipelines.run('versions',pid))==2,'VERSION_HISTORY')
        comparison=pipelines.run('compare',pid,1,2)
        require(comparison['counts']['unchanged']==5,'COMPARE_IDENTITIES')
        fresh=pipelines.run('get',pid)
        restored=pipelines.run('restore',pid,fresh['revision'],1,write=True)
        require(restored['name']==version1['name'] and restored['latest_version']==2,'RESTORE_NEW_DRAFT')
        require(pipelines.run('plan',pid,1)==plan1,'IMMUTABLE_PLAN_AFTER_RESTORE')
        results['concurrency_history_restore_compare']='PASS';save()
        clone=pipelines.run('duplicate',pid,write=True);clone_id=UUID(clone['id']);resources['pipeline_ids'].append(str(clone_id))
        require(clone['latest_version']==0 and clone['definition']==restored['definition'],'DUPLICATE')
        exported=json.loads(pipelines.run('export',pid,'json')[0]);exported.pop('format_version');exported.pop('binding_policy')
        imported=pipelines.run('import',exported,write=True);imported_id=UUID(imported['id']);resources['pipeline_ids'].append(str(imported_id))
        require(imported['validation']['state']=='INVALID' and all(n['config']['binding'] is None for n in imported['definition']['nodes']),'IMPORT_UNTRUSTED_IDS_ERASED')
        remaps=[{'node_id':n['id'],**{k:n['config']['binding'][k] for k in ('source_id','snapshot_id','object_index')}} for n in graph['nodes']]
        remapped=pipelines.run('import',{**exported,'bindings':remaps},write=True);remapped_id=UUID(remapped['id']);resources['pipeline_ids'].append(str(remapped_id))
        require(remapped['validation']['structural_valid'],'EXPLICIT_IMPORT_REMAP')
        for format in ('json','markdown','svg'):
            data,_,_=pipelines.run('export',pid,format)
            require('synthetic-sensitive' not in data and readerpw not in data,'SAFE_EXPORT')
        results['duplicate_import_export']='PASS';save()
        metadata.run('delete',UUID(snapshot['id']),write=True)
        retained=pipelines.run('get',pid)
        require(any(i['code']=='SNAPSHOT_RETAINED' for i in retained['validation']['issues']),'RETAINED_EXCERPT_STATUS')
        require(pipelines.run('plan',pid,1)==plan1,'RETAINED_IMMUTABLE_PLAN')
        require(pipelines.run('update',pid,{'expected_revision':retained['revision'],'layout':{'nodes':{},'viewport':{'x':20,'y':20,'zoom':1.2}}},write=True)['definition']==restored['definition'],'RETAINED_EDIT')
        results['retention_frozen_structure']='PASS';save()
        # Source CHECK change while pipeline retains the old target structure.
        control.execute(sql.SQL('ALTER TABLE {}."Target" ADD CONSTRAINT target_positive CHECK("Key A">0)').format(sql.Identifier(schema)))
        control.execute(sql.SQL('ALTER ROLE {} LOGIN').format(sql.Identifier(reader)))
        with connect(reader,readerpw) as connection:
            changed_payload=collect(connection,[schema])
        control.execute(sql.SQL('ALTER ROLE {} NOLOGIN').format(sql.Identifier(reader)))
        changed_snapshot=metadata.run('publish',source_id,source.updated_at,changed_payload,write=True)
        changed=pipelines.run('get',pid)
        require(any(i['code']=='METADATA_CHANGED' and i.get('node_id')=='target' for i in changed['validation']['issues']),'CONSTRAINT_DRIFT')
        expected('pipeline_invalid',lambda:pipelines.run('save_version',pid,changed['revision'],write=True))
        require(pipelines.run('plan',pid,1)==plan1,'DRIFT_HISTORICAL_PLAN')
        results['metadata_constraint_drift']='PASS';save()
        # Explicit rebind accepts the new CHECK fingerprint. Hold version publish
        # after validation: a competing source PATCH must wait for FOR SHARE.
        changed_left=pipelines.run('binding',source_id,UUID(changed_snapshot['id']),indexes['Input Data'])
        changed_right=pipelines.run('binding',source_id,UUID(changed_snapshot['id']),indexes['Target'])
        rebound=pipelines.run('update',pid,{'expected_revision':changed['revision'],
            'definition':build_definition(changed_left,changed_right)},write=True)
        require(rebound['validation']['structural_valid'],'EXPLICIT_REBIND_VALID')
        from dataflow_manager.pipelines.repository import PipelineRepository
        original_save=PipelineRepository.save_version
        reached=threading.Event();release=threading.Event()
        def gated_save(repository,*args,**kwargs):
            reached.set()
            require(release.wait(5),'PUBLICATION_RACE_RELEASE')
            return original_save(repository,*args,**kwargs)
        PipelineRepository.save_version=gated_save
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                publish=pool.submit(pipelines.run,'save_version',pid,rebound['revision'],write=True)
                require(reached.wait(5),'PUBLICATION_RACE_REACHED')
                mutate=pool.submit(sources.update,source_id,{'name':'Changed '+suffix})
                time.sleep(.15)
                require(not mutate.done(),'SOURCE_PATCH_BLOCKED_DURING_PUBLISH')
                release.set()
                require(publish.result(timeout=5)['number']==3,'PUBLICATION_RACE_SAVED')
                mutate.result(timeout=5)
        finally:
            release.set()
            PipelineRepository.save_version=original_save
        results['source_patch_version_publication_race']='PASS';save()
        changed=pipelines.run('get',pid)
        require(any(i['code']=='SOURCE_REVISION_CHANGED' for i in changed['validation']['issues']),'SOURCE_REVISION')
        sources.delete(source_id);resources['source_ids'].remove(str(source_id))
        deleted=pipelines.run('get',pid)
        require(any(i['code']=='SOURCE_DELETED' for i in deleted['validation']['issues']),'SOURCE_DELETE')
        historical=pipelines.run('version',pid,1)
        require(historical['logical_plan']==plan1 and historical['current_validation']['state']=='INVALID','HISTORICAL_CURRENT_DISTINCT')
        expected('pipeline_invalid',lambda:pipelines.run('save_version',pid,deleted['revision'],write=True))
        require(pipelines.run('preview',pid,1)==preview1,'DELETED_SOURCE_PREVIEW')
        results['source_revision_delete_history']='PASS';save()
        # All fixture relations are empty: no design operation reads or writes records.
        for name in ('Input Data','Target'):
            require(control.execute(sql.SQL('SELECT NOT EXISTS(SELECT 1 FROM {}.{})').format(sql.Identifier(schema),sql.Identifier(name))).fetchone()[0],'NO_ETL_DATA_WRITES')
        results['no_execution_or_data_writes']='PASS';save()
        report['status']='PASS'
    finally:
        cleanup_ok=True
        for pid in list(resources['pipeline_ids']):
            try:
                item=pipelines.run('get',UUID(pid));pipelines.run('delete',UUID(pid),item['revision'],write=True)
            except Exception:cleanup_ok=False
        for sid in list(resources['source_ids']):
            try:sources.delete(UUID(sid))
            except Exception:cleanup_ok=False
        if control is not None:
            try:
                control.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(schema)))
                control.execute(sql.SQL('REVOKE CONNECT ON DATABASE {} FROM {}').format(sql.Identifier(state['database']),sql.Identifier(reader)))
                control.execute(sql.SQL('DROP ROLE IF EXISTS {}').format(sql.Identifier(reader)))
            except Exception:cleanup_ok=False
            control.close()
        engine.dispose()
        report['cleanup']='PASS' if cleanup_ok else 'FAILED'
        save()
        require(cleanup_ok,'FIXTURE_CLEANUP')
    return report


if __name__=='__main__':
    try:
        report=run()
        print('PASS storage scenarios',len(report['results']),'cleanup',report['cleanup'])
    except Exception as error:
        # No raw context, SQL, metadata values or connection parameters in stdout.
        print('STORAGE_FAILED',type(error).__name__,getattr(error,'sqlstate',None),file=sys.stderr)
        sys.exit(1)
