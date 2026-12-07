"""Owned synthetic PG14/18 fixtures; secrets never leave ignored private files."""
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import sys
from uuid import UUID,uuid4

import psycopg
from psycopg import sql
from cryptography.fernet import Fernet

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'))
from dataflow_manager.db.config import load_database_config
from dataflow_manager.db.session import _create_intermediate_resources
from dataflow_manager.security.crypto import CryptoService
from dataflow_manager.services.sources import SourceService
from dataflow_manager.metadata.catalog import collect
from dataflow_manager.metadata.service import MetadataService
from dataflow_manager.pipelines.service import PipelineService
from dataflow_manager.execution.controller import ExecutionController


def require(value,code):
    if not value:raise RuntimeError(code)


class Stand:
    def __init__(self,version):
        reference=json.loads((ROOT/('tests/v05/pg14-reference.json' if version==14 else 'tests/v05/stand-reference.json')).read_text())
        self.registry=ROOT/reference['registry'];self.state=json.loads(self.registry.read_text());self.private=Path(self.state['private_dir'])
        self.version=version;self.port=self.state['host_port'];self.admin=self.state['admin_role']
        self.database=self.state['database'];self.ca=self.state['ca_file' if version==14 else 'metadata_ca']
        require(self.state['purpose']=='v05_execution_isolated' and self.port!=5432 and self.state['run_id']==reference['run_id'],'STAND_IDENTITY')
        require(self.private.parent==ROOT/'tests/integration' and self.private.name==f'.pg{version}_'+self.state['run_id'],'PRIVATE_IDENTITY')
        if version==14:
            with self.connect(self.database) as conn:
                require(conn.info.server_version//10000==14,'PG14_VERSION')
                require(conn.execute('SELECT system_identifier::text FROM pg_control_system()').fetchone()[0]==self.state['system_identifier'],'PG14_SYSTEM_IDENTITY')

    def connect(self,database,user=None,password=None):
        return psycopg.connect(host='127.0.0.1',hostaddr='127.0.0.1',port=self.port,dbname=database,user=user or self.admin,
            password=password if password is not None else (self.private/'admin_password').read_text().strip(),
            sslmode='verify-full',sslrootcert=self.ca,sslcertmode='disable',require_auth='scram-sha-256',gssencmode='disable',
            passfile=os.devnull,connect_timeout=3,autocommit=True)


class Harness:
    def __init__(self,name='scenarios'):
        os.umask(0o077)
        self.pg18=Stand(18);self.pg14=Stand(14);self.name=name
        state=self.pg18.state
        env={k:v for k,v in os.environ.items() if not k.startswith('PG')}
        env.update(DFM_DB_HOST='127.0.0.1',DFM_DB_PORT=str(self.pg18.port),DFM_DB_NAME=state['database'],DFM_DB_USER=state['test_role'],
            DFM_TEST_RUN_ID=str(UUID(hex=state['run_id'])),DFM_TEST_STAND_REGISTRY=str(self.pg18.registry),
            DFM_TEST_APPROVED_CLIENT_PORT=str(self.pg18.port),DFM_TEST_EXPECTED_SERVER_ADDRESS=state['server_address'])
        spec=importlib.util.spec_from_file_location('execution_gate',ROOT/'tests/integration/isolated_pg18_gate.py')
        gate=importlib.util.module_from_spec(spec);spec.loader.exec_module(gate);gate.verify_stand(env)
        env.update(DFM_DB_PASSWORD=(self.pg18.private/'test_password').read_text().strip(),DFM_DB_POOL_SIZE='3',DFM_DB_MAX_OVERFLOW='1',
            DFM_DB_POOL_TIMEOUT='5',DFM_DB_CONNECT_TIMEOUT='3',DFM_DB_POOL_PRE_PING='true',DFM_DB_POOL_RECYCLE='1800',DFM_DB_ISOLATION_LEVEL='READ COMMITTED')
        self.engine,self.factory=_create_intermediate_resources(load_database_config(env))
        self.key=Fernet.generate_key().decode();self.sources=SourceService(self.factory,CryptoService(self.key))
        self.metadata=MetadataService(self.factory);self.pipelines=PipelineService(self.factory)
        self.fixtures=[];self.source_ids=[];self.pipeline_ids=[];self.run_ids=[];self.controller=None
        self.ca=self.pg18.private/'execution_ca_bundle.pem'
        self.ca.write_bytes(Path(self.pg18.ca).read_bytes()+Path(self.pg14.ca).read_bytes())
        self.report={'protected_resources_touched':False,'pg18_run':state['run_id'],'pg14_run':self.pg14.state['run_id'],'results':{}}

    async def start(self):
        self.controller=ExecutionController(self.engine,self.factory,root=self.pg18.private/('execution_'+self.name),key=self.key,
            policy=[{'host':'127.0.0.1','ports':[self.pg14.port,self.pg18.port],'cidrs':['127.0.0.1/32']}],ca_file=str(self.ca),
            service_guard={'host':'127.0.0.1','port':self.pg18.port,'database':self.pg18.database})
        await self.controller.start();return self

    def fixture(self,stand,statements,*,write=False):
        suffix=uuid4().hex[:16];database='e05_db_'+suffix;role='e05_role_'+suffix;password=uuid4().hex
        fixture={'stand':stand,'database':database,'role':role,'password':password,'db_created':False,'role_created':False}
        self.fixtures.append(fixture)
        with stand.connect(stand.database) as admin:
            admin.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE').format(sql.Identifier(role),sql.Literal(password)));fixture['role_created']=True
            self.save()
            admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C'").format(sql.Identifier(database)));fixture['db_created']=True
            self.save()
        with stand.connect(database) as admin:
            admin.execute('CREATE SCHEMA etl')
            for statement in statements:admin.execute(statement)
            admin.execute(sql.SQL('GRANT USAGE ON SCHEMA etl TO {}').format(sql.Identifier(role)))
            admin.execute(sql.SQL('GRANT '+('SELECT,INSERT,UPDATE' if write else 'SELECT')+' ON ALL TABLES IN SCHEMA etl TO {}').format(sql.Identifier(role)))
        self.refresh_binding(fixture,new=True)
        return fixture

    def refresh_binding(self,fixture,*,new=False):
        stand=fixture['stand']
        if new:
            source=self.sources.create({'name':'Synthetic '+uuid4().hex,'host':'127.0.0.1','port':stand.port,'database':fixture['database'],
                'username':fixture['role'],'password':fixture['password']})
            self.source_ids.append(source.id);fixture['source_id']=source.id
        source=self.sources.get(fixture['source_id'])
        with stand.connect(fixture['database'],fixture['role'],fixture['password']) as conn:catalog=collect(conn,['etl'])
        snapshot=self.metadata.run('publish',source.id,source.updated_at,catalog,write=True)
        fixture['bindings']={obj['name']:self.pipelines.run('binding',source.id,UUID(snapshot['id']),i)
            for i,obj in enumerate(catalog['objects']) if obj['kind'] in ('table','view','partitioned_table','materialized_view')}

    def rows(self,fixture,query):
        with fixture['stand'].connect(fixture['database']) as conn:
            conn.execute('BEGIN READ ONLY')
            values=conn.execute(query).fetchall();conn.execute('ROLLBACK');return values

    async def wait(self,identifier,states,budget=180):
        for _ in range(budget*10):
            result=await self.controller.db('read',identifier)
            if result['state'] in states:return result
            if self.controller.blocked and self.controller.current!=identifier:raise RuntimeError('ADMISSION_BARRIER')
            await asyncio.sleep(.1)
        raise RuntimeError('RUN_DEADLINE')

    async def run(self,graph,*,strategy='auto',limits=None,start=True,grant=True):
        draft=self.pipelines.run('create',{'name':'Synthetic '+uuid4().hex,'definition':graph},write=True)
        pid=UUID(draft['id']);self.pipeline_ids.append(pid)
        self.pipelines.run('save_version',pid,draft['revision'],write=True)
        if grant:
            for target in graph['nodes']:
                if target['type']!='Target':continue
                b=target['config']['binding']
                await self.controller.db('grant',{k:b[k] for k in ('source_id','snapshot_id','object_index')},[target['config']['mode']],write=True)
        prepared=await self.controller.prepare(pid,1,limits or {'deadline_seconds':120,'disk_mb':256},strategy)
        rid=UUID(prepared['id']);self.run_ids.append(rid)
        ready=await self.wait(rid,{'READY','FAILED','CANCELLED'})
        if ready['state']!='READY' or not start:return ready
        await self.controller.launch(rid,uuid4(),[t['id'] for t in graph['nodes'] if t['type']=='Target'],True)
        return await self.wait(rid,{'SUCCEEDED','FAILED','CANCELLED','PARTIAL','IN_DOUBT'})

    def passed(self,name,**details):
        self.report['results'][name]={'status':'PASS',**details};self.save()

    def save(self):
        self.report['source_ids']=[str(value) for value in self.source_ids]
        self.report['pipeline_ids']=[str(value) for value in self.pipeline_ids]
        self.report['run_ids']=[str(value) for value in self.run_ids]
        self.report['fixtures']=[{'server_run':f['stand'].state['run_id'],'version':f['stand'].version,'database':f['database'],'role':f['role'],
            'database_exists':f['db_created'],'role_exists':f['role_created']} for f in self.fixtures]
        (ROOT/'tests/v05'/(self.name+'-results.json')).write_text(json.dumps(self.report,indent=2)+'\n')

    async def close(self):
        errors=[]
        async def shutdown():
            if self.controller is not None:await self.controller.shutdown()
        try:await shutdown()
        except Exception:errors.append('controller_shutdown')
        def guarded(name,action):
            try:action()
            except Exception:errors.append(name)
        with self.pg18.connect(self.pg18.database) as admin:
            for rid in self.run_ids:guarded('execution_rows',lambda rid=rid:admin.execute('DELETE FROM public.execution_runs WHERE id=%s',(rid,)))
            for pid in self.pipeline_ids:guarded('pipeline_rows',lambda pid=pid:admin.execute('DELETE FROM public.pipelines WHERE id=%s',(pid,)))
            for sid in self.source_ids:guarded('source_rows',lambda sid=sid:admin.execute('DELETE FROM public.data_sources WHERE id=%s',(sid,)))
        for fixture in self.fixtures:
            with fixture['stand'].connect(fixture['stand'].database) as admin:
                # Forced client death does not instantly stop an external
                # read-only statement. Wait for this owned database only; never
                # terminate arbitrary PostgreSQL sessions or force DROP.
                if fixture['db_created']:
                    for _ in range(310):
                        if not admin.execute('SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE datname=%s)',(fixture['database'],)).fetchone()[0]:break
                        await asyncio.sleep(.1)
                    def remove_database():
                        admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(fixture['database'])));fixture['db_created']=False
                    guarded('owned_database',remove_database)
                if fixture['role_created']:
                    def remove_role():
                        admin.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(fixture['role'])));fixture['role_created']=False
                    guarded('owned_role',remove_role)
        self.engine.dispose();self.report['cleanup']='PASS' if not errors else 'FAILED';self.report['cleanup_errors']=errors;self.save()
        require(not errors,'FIXTURE_CLEANUP')
