"""ST06 only. Synthetic tables and saved definitions, never grant or execute."""
import asyncio
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import UUID,uuid4


def seed_sql(stand,h,factory):
    from dataflow_manager.security.crypto import CryptoService
    from dataflow_manager.services.sources import SourceService
    from dataflow_manager.metadata.catalog import collect
    from dataflow_manager.metadata.service import MetadataService
    from dataflow_manager.pipelines.service import PipelineService
    from psycopg import sql

    sources=SourceService(factory,CryptoService(h.key))
    metadata=MetadataService(factory)
    pipelines=PipelineService(factory)

    def fixture(db,role,ddl,grant,name):
        password=uuid4().hex
        with stand.connect('postgres') as admin:
            admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE").format(
                sql.Identifier(role),sql.Literal(password)))
            admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C'").format(sql.Identifier(db)))
            admin.execute(sql.SQL('REVOKE CONNECT ON DATABASE {} FROM PUBLIC').format(sql.Identifier(db)))
            admin.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(db),sql.Identifier(role)))
        with stand.connect(db) as admin:
            admin.execute('CREATE SCHEMA etl')
            for statement in ddl:
                admin.execute(statement)
            admin.execute(sql.SQL('GRANT USAGE ON SCHEMA etl TO {}').format(sql.Identifier(role)))
            admin.execute(sql.SQL('GRANT '+grant+' ON ALL TABLES IN SCHEMA etl TO {}').format(sql.Identifier(role)))
        source=sources.create(dict(name=name,host='127.0.0.1',port=stand.port,database=db,
                                   username=role,password=password))
        with stand.connect(db,role,password) as connection:
            catalog=collect(connection,['etl'])
        snap=metadata.run('publish',source.id,source.updated_at,catalog,write=True)
        return {obj['name']:pipelines.run('binding',source.id,UUID(snap['id']),i)
                for i,obj in enumerate(catalog['objects']) if obj['kind']=='table'}

    tables=fixture('uat_input','uat_reader',[
        'CREATE TABLE etl.orders(id integer PRIMARY KEY,qty integer)',
        'INSERT INTO etl.orders VALUES(1,2),(2,3),(3,-1),(4,NULL),(5,2)',
        'CREATE TABLE etl.groups_demo(id integer PRIMARY KEY,category text NOT NULL)',
        "INSERT INTO etl.groups_demo VALUES(1,'x'),(2,'y'),(3,'x'),(4,'y'),(5,'x')"
    ],'SELECT','ST06 Input')
    out=fixture('uat_output','uat_writer',[
        'CREATE TABLE etl.result(category text PRIMARY KEY,total bigint,n bigint)'
    ],'SELECT,INSERT','ST06 Output')
    with stand.connect('uat_output') as c:
        assert c.execute('SELECT count(*) FROM etl.result').fetchone()==(0,)
    graph=all_nodes(tables['orders'],tables['groups_demo'],out['result'])
    positions={}
    for index,node in enumerate(graph['nodes']):
        x=max(0,index-1)
        positions[node['id']]={'x':x*285,'y':265 if index==1 else 40}
    draft=pipelines.run('create',dict(name='ST06 Orders',definition=graph,
        layout=dict(nodes=positions,viewport=dict(x=20,y=60,zoom=.55))),write=True)
    pipelines.run('save_version',UUID(draft['id']),draft['revision'],write=True)
    return draft['id']


# Declarative graph from the previously validated all-components scenario.
def edge(a,b,port='in'):
    return {'id':a+'_'+b+'_'+port,'source':a,'source_port':'out','target':b,'target_port':port}


def attr(identifier,**extra):return {'kind':'attribute','id':identifier,**extra}
def literal(value,type='integer'):return {'kind':'literal','value':value,'data_type':type}
def binary(op,left,right):return {'kind':'binary','op':op,'left':left,'right':right}
def call(name,*args):return {'kind':'call','name':name,'args':list(args)}
def column(binding,name):return next(c['id'] for c in binding['columns'] if c['name']==name)
def source(ident,binding):return {'id':ident,'type':'Source','config':{'binding':binding,'columns':[c['id'] for c in binding['columns']]}}


def append_target(graph,parent,binding,expressions,*,mode='append',keys=(),updates=()):
    graph['nodes'] += [
        {'id':'mapping','type':'Mapping','config':{'binding':binding,'fields':[{'target':column(binding,k),'expression':v} for k,v in expressions.items()]}},
        {'id':'target','type':'Target','config':{'binding':binding,'mode':mode,'conflict_keys':[column(binding,k) for k in keys],'update_columns':[column(binding,k) for k in updates]}}]
    graph['edges'] += [edge(parent,'mapping'),edge('mapping','target')]
    return graph


def all_nodes(left,right,target):
    from dataflow_manager.pipelines.validation import validate_definition
    g={'format_version':1,'nodes':[source('left',left),source('right',right)],'edges':[]}
    def add(ident,kind,cfg,parents):
        g['nodes'].append({'id':ident,'type':kind,'config':cfg})
        for parent,port in parents:g['edges'].append(edge(parent,ident,port))
    def named(node,name):return next(a['id'] for a in validate_definition(g)['schemas'][node] if a['name']==name)
    l=lambda name:'left:'+column(left,name)
    r=lambda name:'right:'+column(right,name)
    add('join','Join',{'join_type':'inner','condition':binary('=',attr(l('id'),input='left'),attr(r('id'),input='right'))},[('left','left'),('right','right')])
    qty=named('join','qty');category=named('join','category')
    add('filter','Filter',{'condition':binary('>',attr(qty),literal(0))},[('join','in')])
    add('select','Select',{'fields':[{'attribute':qty,'name':'qty'},{'attribute':category,'name':'category'}]},[('filter','in')])
    add('transform','Transform',{'fields':[{'id':'twice','name':'twice','expression':binary('*',attr(qty),literal(2))}]},[('select','in')])
    add('cast','Cast',{'fields':[{'attribute':qty,'to':'bigint','name':'qty'}]},[('transform','in')])
    add('constant','Constant',{'fields':[{'id':'tag','name':'tag','data_type':'text','value':'ok'}]},[('cast','in')])
    fields=[{'id':name,'name':name,'left':named('constant',name),'right':named('constant',name)} for name in ('category','twice','tag')]
    add('union','Union',{'mode':'all','fields':fields},[('constant','left'),('constant','right')])
    add('aggregate','Aggregate',{'group_by':['union:category'],'aggregates':[{'id':'total','name':'total','function':'sum','attribute':'union:twice'},
        {'id':'n','name':'n','function':'count','attribute':None}]},[('union','in')])
    add('sort','Sort',{'fields':[{'attribute':'aggregate:total','direction':'desc','nulls':'last'}]},[('aggregate','in')])
    add('distinct','Distinct',{},[('sort','in')])
    return append_target(g,'distinct',target,{'category':attr('union:category'),'total':attr('aggregate:total'),'n':attr('aggregate:n')})



def request(url,path):
    port=urlsplit(url).port
    assert url==f'http://127.0.0.1:{port}' and 1024<=port<=65535 and port!=5432
    con=HTTPConnection('127.0.0.1',port,timeout=8)
    try:
        con.request('GET',path)
        resp=con.getresponse()
        assert resp.status==200
        return json.loads(resp.read(2097152))
    finally:
        con.close()


def check_ready(url,ids):
    assert request(url,'/health')=={'status':'ok'}
    caps=request(url,'/api/v1/execution/capabilities')
    assert caps['enabled'] and not caps['admission_blocked']
    connections=request(url,'/api/v1/connections')
    assert {c['name'] for c in connections}=={'ST06 Input','ST06 Output','FG04 local'}
    items=request(url,'/api/v1/pipelines')
    assert set(ids)=={p['id'] for p in items}
    assert all(p['latest_version']==1 and p['error_count']==0 for p in items)
    assert not request(url,'/api/v1/execution/runs')
    assert not request(url,'/api/v1/execution/permissions')
    return dict(url=url,port=urlsplit(url).port,health='ok',ready=True,execution=True,
                pipelines=[x['name'] for x in items],grants=0,runs=0)


def verify_result(which,h,stand,smoke):
    if which=='files':
        if not (h.root/'uat').exists():
            return dict(status='EMPTY')
        return smoke.read_target(h.root)
    assert which=='sql'
    with stand.connect('uat_output') as con:
        con.execute('BEGIN READ ONLY')
        rows=con.execute('SELECT category,total,n FROM etl.result ORDER BY category LIMIT 4').fetchall()
        con.execute('ROLLBACK')
    expected=[('x',16,4),('y',12,2)]
    if not rows:return dict(status='EMPTY')
    if rows!=expected:return dict(status='MISMATCH')
    return dict(status='PASS',rows=rows)


async def serve(p,stand,base,smoke,server):
    from alembic import command
    from alembic.config import Config
    from cryptography.fernet import Fernet
    from dataflow_manager.db.config import load_database_config
    from dataflow_manager.db.session import _create_intermediate_resources
    from dataflow_manager.connectors.formats import write_batch,REGISTRY
    import pyarrow as pa
    import sys
    server.PYTHON=Path(sys.executable)
    journal=p.JOURNAL
    def record(name,data):
        p.recovery.record(journal,name,data)
    engine,factory=_create_intermediate_resources(load_database_config(stand.env()))
    try:
        with engine.begin() as con:
            cfg=Config(str(p.RUNTIME/'alembic.ini'))
            cfg.attributes['connection']=con
            command.upgrade(cfg,'0010_storage')
            assert con.exec_driver_sql('SELECT version_num FROM alembic_version').scalar()=='0010_storage'
        record('database',dict(port=stand.port,migration='0010_storage'))
        h=SimpleNamespace(dir=base,root=base/'files',ca=stand.ca,ports=[stand.port],
                          key=Fernet.generate_key().decode(),pg18=stand,profiles=[])
        h.root.mkdir(mode=0o700)
        st=h.root.stat()
        os.environ['DATAFLOW_FILE_ROOTS']=json.dumps(dict(demo=dict(path=str(h.root),identity=[st.st_dev,st.st_ino])))
        (h.root/'input.csv').write_text('id,name\n1,alpha\n2,beta\n3,gamma\n')
        (h.root/'zz-limit.csv').write_bytes(b'id,name\n'+(b'1,'+b'a'*10000+b'\n')*8)
        batch=pa.record_batch({'id':[1,2,3],'name':['alpha','002',None]})
        for fmt in REGISTRY:
            write_batch(h.root/('people.'+fmt),batch,fmt)
        folder=h.root/'partitioned/year=2026'
        folder.mkdir(parents=True)
        write_batch(folder/'part.parquet',batch,'parquet')
        first,_=smoke.pipeline(h,factory)
        second=seed_sql(stand,h,factory)
        assert not (h.root/'uat').exists()
        record('fixtures',dict(pipelines=[first,second],formats=sorted(REGISTRY),rows=3,orders=5,groups=5))
        engine.dispose()

        def report(*args,**kwargs):
            if args and args[0]=='Synthetic preview':
                state=check_ready(args[1],[first,second])
                record('ready',state)
                print('ST06',state['url'],flush=True)
        server.print=report
        api=asyncio.create_task(server.serve(h,False,{}))
        try:
            while not api.done():
                if (journal/'stop').exists() or time.monotonic()>=p.PLAN['deadline']-60:
                    break
                for question in journal.glob('ask-*'):
                    answer='reply-'+question.name[4:]
                    if (journal/answer).exists():continue
                    try:
                        result=verify_result(json.loads(question.read_bytes()),h,stand,smoke)
                    except Exception:
                        result=dict(status='CHECK_FAILED')
                    record(answer,result)
                await asyncio.sleep(.35)
            if api.done():
                await api
                raise RuntimeError('API ended unexpectedly')
        finally:
            api.cancel()
            try:await api
            except asyncio.CancelledError:pass
    finally:
        engine.dispose()
