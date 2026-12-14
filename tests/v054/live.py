"""Synthetic saved-version file pipelines against an attested private v054 database."""
import asyncio
import json
import os
import sys
import traceback
from pathlib import Path
from uuid import uuid4,UUID
from contextlib import ExitStack
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from alembic import command
from alembic.config import Config
from postgres import Stand,HERE,HOST
from live_support import (Harness as Base, _create_intermediate_resources,load_database_config,
    CryptoService,SourceService,MetadataService,PipelineService,ExecutionController)
from advanced import transform,aggregate
from scenarios import source,attr,column,append_target
from dataflow_manager.connectors.service import ConnectionService
from dataflow_manager.connectors.session import open_connector
from dataflow_manager.connectors.file_dataset import file_object
from dataflow_manager.connectors.formats import REGISTRY,write_batch
from remote_live import verify as remote_info

COLUMNS=[dict(name='id',data_type='bigint',nullable=False),dict(name='name',data_type='text',nullable=True)]
EXPECTED=[(1,'alpha'),(2,'002'),(3,None)]


def simple(left,right):
    graph=dict(format_version=1,nodes=[source('input',left)],edges=[])
    return append_target(graph,'input',right,{c['name']:attr('input:'+column(left,c['name'])) for c in right['columns']},
                         mode='create' if right['kind']=='files' else 'append')


class Harness(Base):
    def __init__(self,stand):
        os.umask(0o077)
        self.pg18=stand
        self.uid=uuid4().hex[:12]
        self.dir=HERE/'.private'/self.uid
        self.dir.mkdir(parents=True)
        self.root=self.dir/'files'
        self.root.mkdir()
        st=self.root.stat()
        os.environ['DATAFLOW_FILE_ROOTS']=json.dumps(dict(demo=dict(path=str(self.root),identity=[st.st_dev,st.st_ino])))
        self.engine,self.factory=_create_intermediate_resources(load_database_config(stand.env()))
        self.ports=[stand.port]
        self.key=Fernet.generate_key().decode()
        self.ca=self.dir/'trust.pem'
        self.ca.write_bytes(Path(stand.ca).read_bytes())
        self.sources=SourceService(self.factory,CryptoService(self.key))
        self.connections=ConnectionService(self.factory,CryptoService(self.key))
        self.metadata=MetadataService(self.factory)
        self.pipelines=PipelineService(self.factory)
        self.fixtures=[];self.source_ids=[];self.pipeline_ids=[];self.run_ids=[]
        self.controller=None
        self.ids={}
        self.profiles=[]
        self.report={'stand':stand.state['run_id'],'run':self.uid,'results':{}}
        self.migrate('0009_analytical_connectors' if self.revision() is None else 'head')

    def revision(self):
        with self.engine.connect() as conn:
            if conn.exec_driver_sql("select to_regclass('public.alembic_version')").scalar():
                return conn.exec_driver_sql('select version_num from public.alembic_version').scalar()

    def migrate(self,revision='head'):
        with self.engine.begin() as conn:
            cfg=Config('alembic.ini')
            cfg.attributes['connection']=conn
            command.upgrade(cfg,revision)

    def save(self):
        (self.dir/'run.json').write_text(json.dumps(self.report,indent=2))

    @property
    def policy(self):
        return [dict(host=HOST,ports=self.ports,cidrs=['127.0.0.1/32'])]

    async def start(self,migrate=True):
        if migrate:self.migrate()
        self.controller=ExecutionController(self.engine,self.factory,root=self.dir/'worker',key=self.key,
            policy=self.policy,ca_file=str(self.ca),service_guard=dict(host=HOST,port=self.pg18.port,database=self.pg18.database))
        await self.controller.start()
        return self

    def register(self,backend,config,credentials,method):
        if 'port' in config:self.ports.append(config['port'])
        if backend in ('sftp','hdfs'):
            self.profiles.append(dict(backend=backend,username=credentials['username'],**config))
            os.environ['DATAFLOW_REMOTE_PROFILES']=json.dumps(self.profiles)
        ref=self.connections.create_connection(dict(connector_id=backend,connector_config_version=1,
            name=backend+' '+self.uid,description='Synthetic 054',configuration=config,credentials=credentials,
            authentication_method=method,read_enabled=True))
        sid=UUID(ref['source_id'])
        self.ids[backend]=sid;self.source_ids.append(sid)
        return sid

    def client(self,backend):
        return open_connector(self.connections.worker_snapshot(self.ids[backend]),
            dict(policy=self.policy,fernet_key=self.key,ca_file=str(self.ca)))

    def bind(self,backend,obj):
        sid=self.ids[backend]
        ref=self.connections.worker_snapshot(sid)
        saved=self.connections.publish_metadata(sid,ref['revision'],dict(format_version=2,server_version=backend,
            scope=[backend],completeness='visible_only',objects=[obj],connector_id=backend))
        return self.pipelines.run('binding',sid,UUID(saved['id']),0)

    def file(self,backend,path,format,**options):
        params=dict(name=path,format=format,columns=COLUMNS)
        params.update(options)
        with self.client(backend) as storage:
            obj=file_object(self.connections.worker_snapshot(self.ids[backend]),storage,params,'metadata')
        return self.bind(backend,obj)

    def seed(self):
        import pyarrow as pa
        batch=pa.RecordBatch.from_pylist([dict(id=i,name=n) for i,n in EXPECTED],
            schema=pa.schema([pa.field('id',pa.int64(),False),pa.field('name',pa.string())]))
        for fmt in REGISTRY:write_batch(self.root/('people.'+fmt),batch,fmt)
        write_batch(self.root/'extra.csv',batch,'csv')
        year=self.root/'partitioned'/'year=2026'
        year.mkdir(parents=True)
        write_batch(year/'part.parquet',batch,'parquet')

    async def flow(self,label,graph):
        result=await self.run(graph)
        self.report.setdefault('executions',{})[str(label)]=dict(id=result['id'],state=result['state'],metrics=result['metrics'])
        print(label,result['state'],result.get('error_code'),flush=True)
        if result['state']!='SUCCEEDED':
            print('target',[(v.get('state'),v.get('error_code')) for v in result.get('targets',[])])
            raise RuntimeError('pipeline failed')
        return result


async def main(uid,profiles):
    stand=Stand(uid)
    # Each new preview has its own metadata database and key, never stale connections.
    stand.database='preview_'+uuid4().hex[:16]
    with stand.connect('postgres') as conn:
        conn.execute('CREATE DATABASE '+stand.database+' OWNER app054')
    h=Harness(stand)
    h.report['service_db']=stand.database
    if not set(profiles)<={'browser','serve','s3','hdfs','sftp','e2e'}:raise ValueError
    browser_inputs={}
    with ExitStack() as stack:
        h.migrate()
        if 's3' in profiles:
            from minio_live import minio,operation
            s3=stack.enter_context(minio())
            h.ca.write_bytes(h.ca.read_bytes()+Path(s3.ca_file).read_bytes())
            public=s3.config.model_dump(mode='json')
            auth={k:v.get_secret_value() for k,v in s3.auth if v}
            h.register('s3',public,auth,'session_token')
            browser_inputs['s3']=dict(config=public,auth=auth,folder='runs')
        h.seed()
        fixture=h.fixture(h.pg18,['CREATE TABLE etl.people(id bigint NOT NULL,name text)',
            "INSERT INTO etl.people VALUES (1,'alpha'),(2,'002'),(3,NULL)",'CREATE TABLE etl.dest(id bigint NOT NULL,name text)'],write=True)
        pg=fixture['bindings']['people']
        try:
            await h.start()
            h.register('local_fs',dict(root='demo'),{},'none')
            for backend in ('sftp','hdfs'):
                if backend not in profiles:continue
                info=remote_info(json.loads((HERE/('remote-'+backend+'.json')).read_text())['id'])
                if info.get('ca_file'):h.ca.write_bytes(h.ca.read_bytes()+Path(info['ca_file']).read_bytes())
                browser_inputs[backend]=dict(config=info['config'],auth=info['auth'],folder=h.uid)
                h.register(backend,info['config'],info['auth'],'password')
                with h.client(backend) as storage:
                    storage.mkdir(h.uid)
                    for fmt in REGISTRY:
                        name='people.'+fmt
                        storage.put(h.uid+'/'+name,h.root/name,cancel=lambda:None)
            local=h.file('local_fs','people.csv','csv')
            if 'e2e' in profiles:
                if 's3' in profiles:
                    for fmt in REGISTRY:s3.connector.put_new('runs/people.'+fmt,h.root/('people.'+fmt),operation(fmt))
                graph=simple(local,h.file('local_fs','browser/','parquet'))
                draft=h.pipelines.run('create',{'name':'CSV → Parquet '+h.uid,'definition':graph},write=True)
                demo_id=UUID(draft['id'])
                h.pipelines.run('save_version',demo_id,draft['revision'],write=True)
                await h.controller.shutdown();h.controller=None
                from browser_server import serve
                await serve(h,True,browser_inputs,demo_id)
                import duckdb
                assert duckdb.connect().execute('SELECT * FROM read_parquet(?) ORDER BY id',[str(h.root/'browser/**/*.parquet')]).fetchall()==EXPECTED
                print('PASS independent browser destination')
                return
            result=await h.flow(1,simple(local,fixture['bindings']['dest']))
            assert h.rows(fixture,'SELECT * FROM etl.dest ORDER BY id')==EXPECTED
            h.passed('1',destination='PostgreSQL ORDER BY id',rows=3,exact=True)
            await h.flow(2,simple(pg,h.file('local_fs','out/','parquet')))
            import duckdb
            assert duckdb.connect().execute('SELECT * FROM read_parquet(?) ORDER BY id',[str(h.root/'out/**/*.parquet')]).fetchall()==EXPECTED
            h.passed('2',destination='DuckDB read_parquet',rows=3,exact=True)
            if 'sftp' in profiles:
                await h.flow(8,simple(pg,h.file('sftp',h.uid+'/out/','json')))
                with h.client('sftp') as storage:
                    key=h.uid+'/out/'+str(h.run_ids[-1])+'/target/part-00000.json'
                    path=h.dir/'check.json'
                    storage.download(key,path,max_bytes=8192,expected=storage.stat(key),cancel=lambda:None)
                    assert sorted((v['id'],v['name']) for v in json.loads(path.read_bytes()))==EXPECTED
                h.passed('8',destination='SFTP + json.loads',rows=3,exact=True)
            if 's3' in profiles:
                await aggregate(h,pg,local,s3)
                for fmt in REGISTRY:s3.connector.put_new('runs/people.'+fmt,h.root/('people.'+fmt),operation(fmt))
                await h.flow('partition',simple(pg,h.file('s3','runs/out/','parquet',partition_columns=['id'])))
                prefix='runs/out/'+str(h.run_ids[-1])+'/target/'
                selected=h.file('s3',prefix,'parquet',manifest_key=prefix+'_manifest.json',partition_columns=['id'])
                if 'hdfs' in profiles:
                    await h.flow(17,simple(selected,h.file('hdfs',h.uid+'/out/','parquet',partition_columns=['id'])))
                    with h.client('hdfs') as storage:
                        found=[]
                        for i,_ in EXPECTED:
                            folder=h.uid+'/out/'+str(h.run_ids[-1])+'/target/id='+str(i)
                            info,=storage.list(folder)
                            path=h.dir/str(i)
                            storage.download(info['path'],path,max_bytes=65536,expected=info,cancel=lambda:None)
                            found+=duckdb.connect().execute('SELECT * FROM read_parquet(?)',[str(path)]).fetchall()
                        assert found==EXPECTED
                    h.passed('17',destination='HDFS partitions + DuckDB',rows=3,exact=True)
            if 'sftp' in profiles and 'hdfs' in profiles:
                await transform(h)
            if 'browser' in profiles or 'serve' in profiles:
                await h.controller.shutdown();h.controller=None
                from browser_server import serve
                await serve(h,'browser' in profiles,browser_inputs)
            (HERE/('live-'+('-'.join(profiles) or 'local')+'.json')).write_text(json.dumps(h.report,indent=2)+'\n')
        finally:
            if h.controller:await h.controller.shutdown()
            h.engine.dispose()


if __name__=='__main__':
    try:asyncio.run(main(sys.argv[1],sys.argv[2:]))
    except Exception as exc:
        print(type(exc).__name__,getattr(exc,'code',''),[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)])
        sys.exit(1)
