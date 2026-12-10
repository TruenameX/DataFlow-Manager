"""The five required SQL Server federated streams; only UUID-owned fixtures."""
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import sys
from uuid import UUID,uuid4
from dataflow_manager.connectors.metadata import relational_object,ch_object,s3_object,file_schema
from dataflow_manager.connectors.sdk import Operation
from dataflow_manager.pipelines.bindings import BindingRepository
from dataflow_manager.pipelines.validation import validate_definition


async def run_mssql(h,service,pg_fixture,run):
    root=Path(__file__).resolve().parents[2];suffix=uuid4().hex;tables=[];oracle_tables=[];objects=[];ch=None;s3=None
    from mssql_stand import load
    from mssql_live import clients,execute
    from oracle_stand import load as oload,sql
    from oracle_live import client as oracle_client
    from scenarios import source,append_target,attr,column,edge,binary
    state,_=load();ostate,_=oload();owner=ostate['username']
    h.ca.write_bytes(h.ca.read_bytes()+Path(state['ca_file']).read_bytes()+Path(ostate['ca_file']).read_bytes())
    h.controller.policy[0]['ports'] += [state['port'],ostate['port']]
    expected=[(Decimal(1),'alpha',Decimal('12.340001'),datetime(2026,1,1,1,2,3,456789)),(Decimal(2),None,None,None),(Decimal(3),'Привет 世界',Decimal('-0.000001'),datetime(2026,1,2,3,4,5))]
    fields=('id','label','amount','stamp')
    def register(ident,config,auth):
        c=service.create_connection({'connector_id':ident,'connector_config_version':1,'name':'Synthetic '+ident+' '+suffix,'description':'v052 MSSQL cross fixtures','configuration':config,'authentication_method':'access_key' if ident=='s3' else 'password','credentials':auth,'read_enabled':True});h.source_ids.append(UUID(c['source_id']));return c
    mc=register('mssql',{'host':'127.0.0.1','port':state['port'],'database':state['database'],'schema_name':'etl'},json.loads((Path(state['private_dir'])/'auth.json').read_text()))
    oc=register('oracle',{'host':'127.0.0.1','port':ostate['port'],'service_name':ostate['service_name']},json.loads(Path(ostate['auth_file']).read_text()))
    def binding(c,obj):
        saved=service.publish_metadata(UUID(c['source_id']),c['revision'],{'format_version':2,'connector_id':c['connector_id'],'server_version':'live','scope':[obj['path'][0][1]],'completeness':'visible_only','objects':[obj]})
        return h.sources._run(lambda repo:BindingRepository(repo).resolve(UUID(c['source_id']),UUID(saved['id']),0))
    def fixture(seed=False,ascii_only=False):
        name='cross_'+uuid4().hex[:20];tables.append(name)
        with clients(admin=True,database=state['database']) as admin:
            execute(admin,'CREATE TABLE etl.['+name+'](id DECIMAL(9,0) NOT NULL PRIMARY KEY,label NVARCHAR(80),amount DECIMAL(18,6),stamp DATETIME2(6))')
            if seed:
                rows=[(r[0],'gamma' if ascii_only and r[0]==3 else r[1],r[2],r[3]) for r in expected]
                cursor=admin.connection.cursor()
                try:cursor.executemany('INSERT INTO etl.['+name+'] VALUES(%s,%s,%s,%s)',rows)
                finally:cursor.close()
            admin.connection.commit()
        with clients() as c:obj=relational_object(mc['source_id'],c.metadata({'schema':'etl','name':name}))
        return name,binding(mc,obj)
    def rows(name):
        with clients() as c:return [tuple(row) for b in c.read_batches({'schema':'etl','name':name},fields,batch_rows=2) for row in b]
    def oracle_fixture(ascii_only=False):
        name='CROSS_'+uuid4().hex[:20].upper();oracle_tables.append(name)
        body='alter session set container=FREEPDB1;\ncreate table "'+owner+'"."'+name+'" ("id" NUMBER(9,0) NOT NULL PRIMARY KEY,"label" NVARCHAR2(80),"amount" NUMBER(18,6),"stamp" TIMESTAMP(6));\n'
        for row in expected:
            label='gamma' if ascii_only and row[0]==3 else row[1]
            text='NULL' if label is None else "UNISTR('"+''.join(('\\'+format(ord(c),'04X')) if ord(c)>127 else c for c in label)+"')"
            stamp='NULL' if row[3] is None else "TO_TIMESTAMP('"+str(row[3])+"','YYYY-MM-DD HH24:MI:SS.FF6')"
            body+='insert into "'+owner+'"."'+name+'" values('+str(row[0])+','+text+','+('NULL' if row[2] is None else str(row[2]))+','+stamp+');\n'
        sql(ostate,body+'commit;')
        with oracle_client() as c:obj=relational_object(oc['source_id'],c.metadata({'name':name}))
        return name,binding(oc,obj)
    try:
        name,left=fixture(True);pg,right=pg_fixture()
        await run('mssql_to_postgresql',left,right,lambda:h.rows(pg,'SELECT id,label,amount,stamp FROM etl.data ORDER BY id'))
        pg,left=pg_fixture(True);name,right=fixture()
        await run('postgresql_to_mssql',left,right,lambda:rows(name))
        _,left=oracle_fixture();name,right=fixture()
        await run('oracle_to_mssql',left,right,lambda:rows(name))
        # Oracle + SQLServer numeric Join -> ClickHouse; only ASCII string operations profile.
        sys.path.insert(0,str(root/'tests/v051'))
        from live_adapters import clients as old_clients
        ch,s3,legacy,private=old_clients();h.ca.write_bytes(h.ca.read_bytes()+Path(legacy['ca_file']).read_bytes())
        h.controller.policy[0]['ports'] += [legacy['resources'][k]['port'] for k in ('clickhouse','minio')]
        cc=register('clickhouse',{'host':'127.0.0.1','port':legacy['resources']['clickhouse']['port']},json.loads((private/'ch-auth.json').read_text()))
        sc=register('s3',{'host':'127.0.0.1','port':legacy['resources']['minio']['port'],'bucket':'dfm-synthetic','prefixes':['runs/']},json.loads((private/'s3-auth.json').read_text()))
        _,left=oracle_fixture(True);_,right=fixture(True,True)
        graph={'format_version':1,'nodes':[source('left',left),source('right',right)],'edges':[edge('left','join','left'),edge('right','join','right')]}
        graph['nodes'].append({'id':'join','type':'Join','config':{'join_type':'inner','condition':binary('=',attr('left:'+column(left,'id'),input='left'),attr('right:'+column(right,'id'),input='right'))}})
        attrs=validate_definition(graph)['schemas']['join'];names={a['name']:a['id'] for a in attrs}
        chname='join_'+suffix
        ch.client.command('CREATE TABLE '+chname+' (id Decimal(9,0),label Nullable(String),amount Nullable(Decimal(18,6))) ENGINE=MergeTree ORDER BY id')
        target=binding(cc,ch_object(cc['source_id'],ch.metadata(chname)))
        append_target(graph,'join',target,{n:attr(names['left.'+n]) for n in ('id','label','amount')})
        def chrows():return [tuple(v.decode('utf8') if isinstance(v,bytes) else v for v in r) for b in ch.read_batches(chname,('id','label','amount')) for r in b]
        await run('oracle_mssql_join_to_clickhouse',None,None,chrows,expected=[(r[0],'gamma' if r[0]==3 else r[1],r[2]) for r in expected],graph=graph)
        ch.client.command('DROP TABLE '+chname)
        # MinIO/Parquet -> SQLServer, with independent native SELECT.
        import pyarrow as pa
        from dataflow_manager.connectors.formats import write_batch
        cols=[{'name':'id','data_type':'numeric(9,0)','nullable':False},{'name':'label','data_type':'text','nullable':True},{'name':'amount','data_type':'numeric(18,6)','nullable':True},{'name':'stamp','data_type':'timestamp(6) without time zone','nullable':True}]
        local=private/('mssql_seed_'+suffix);key='runs/'+suffix+'/mssql.parquet'
        write_batch(local,pa.RecordBatch.from_pylist([dict(zip(fields,r)) for r in expected],schema=file_schema(cols)),'parquet')
        try:s3.put_new(key,local,Operation(mode='create',format='parquet',write_granted=True,confirmed=True,privileges=frozenset({'put_object'}),conditional_create_verified=True));objects.append(key)
        finally:local.unlink()
        left=binding(sc,s3_object(sc['source_id'],s3,{'name':key,'format':'parquet'}));name,right=fixture()
        await run('minio_parquet_to_mssql',left,right,lambda:rows(name))
    finally:
        with clients(admin=True,database=state['database']) as admin:
            for name in tables:execute(admin,'DROP TABLE etl.['+name+']')
            admin.connection.commit()
        for name in oracle_tables:sql(ostate,'alter session set container=FREEPDB1;\ndrop table "'+owner+'"."'+name+'" purge;')
        if s3 is not None:
            for key in objects:
                assert key.startswith('runs/'+suffix+'/');s3._call('delete_object',Key=key)
            s3.close()
        if ch is not None:ch.close()
