"""Three required storage/analytical relational streams on real owned resources."""
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import sys
from uuid import UUID,uuid4
from dataflow_manager.connectors.metadata import ch_object,s3_object,relational_object,file_schema
from dataflow_manager.connectors.sdk import Operation
from dataflow_manager.pipelines.bindings import BindingRepository
from dataflow_manager.pipelines.validation import validate_definition


async def run_storage(h,service,connections,clients,admins,binding,pg_fixture,execute):
    root=Path(__file__).resolve().parents[2]
    sys.path.insert(0,str(root/'tests/v051'))
    from live_adapters import clients as old_clients
    from scenarios import source,append_target,attr,column,edge,INPUT
    ch,s3,state,private=old_clients();suffix=uuid4().hex;owned_tables=[];owned_objects=[];oracle_tables=[]
    h.ca.write_bytes(h.ca.read_bytes()+Path(state['ca_file']).read_bytes())
    h.controller.policy[0]['ports'] += [state['resources'][k]['port'] for k in ('clickhouse','minio')]
    def register(ident):
        auth=json.loads((private/('ch-auth.json' if ident=='clickhouse' else 's3-auth.json')).read_text())
        config={'host':'127.0.0.1','port':state['resources']['clickhouse' if ident=='clickhouse' else 'minio']['port']}
        if ident=='s3':config.update(bucket='dfm-synthetic',prefixes=['runs/'])
        c=service.create_connection({'connector_id':ident,'connector_config_version':1,'name':'Synthetic '+ident+' '+suffix,'description':'v052 storage cross fixtures','configuration':config,'authentication_method':'password' if ident=='clickhouse' else 'access_key','credentials':auth,'read_enabled':True})
        h.source_ids.append(UUID(c['source_id']));return c
    def objbinding(c,obj):
        saved=service.publish_metadata(UUID(c['source_id']),c['revision'],{'format_version':2,'connector_id':c['connector_id'],'server_version':'synthetic_live','scope':[obj['path'][0][1]],'completeness':'visible_only','objects':[obj]})
        return h.sources._run(lambda repo:BindingRepository(repo).resolve(UUID(c['source_id']),UUID(saved['id']),0))
    try:
        cc=register('clickhouse');sc=register('s3')
        # MySQL -> ClickHouse, including Unicode; native SELECT checks every value.
        mysql_table='storage_'+suffix[:20];owned_tables.append(('mysql',mysql_table))
        with admins['mysql'].client.cursor() as c:
            c.execute('CREATE TABLE `'+mysql_table+'` (id DECIMAL(9,0) NOT NULL PRIMARY KEY,label VARCHAR(80),amount DECIMAL(18,6)) ENGINE=InnoDB')
            c.executemany('INSERT INTO `'+mysql_table+'` VALUES(%s,%s,%s)',[(Decimal(1),'alpha',Decimal('12.340001')),(Decimal(2),None,None),(Decimal(3),'Привет 世界',Decimal('-0.000001'))])
        admins['mysql'].client.commit();left=binding('mysql',mysql_table)
        ch_table='storage_'+suffix;owned_tables.append(('clickhouse',ch_table))
        ch.client.command('CREATE TABLE '+ch_table+' (id Decimal(9,0),label Nullable(String),amount Nullable(Decimal(18,6))) ENGINE=MergeTree ORDER BY id')
        right=objbinding(cc,ch_object(cc['source_id'],ch.metadata(ch_table)))
        expected=[(Decimal(1),'alpha',Decimal('12.340001')),(Decimal(2),None,None),(Decimal(3),'Привет 世界',Decimal('-0.000001'))]
        def chrows():return [tuple(v.decode('utf8') if isinstance(v,bytes) else v for v in row) for b in ch.read_batches(ch_table,('id','label','amount')) for row in b]
        await execute('mysql_to_clickhouse',left,right,chrows,expected=expected)
        # MySQL + PostgreSQL -> Union/Aggregate -> MinIO Parquet.
        mysql_table='aggregate_'+suffix[:20];owned_tables.append(('mysql',mysql_table))
        with admins['mysql'].client.cursor() as c:
            c.execute('CREATE TABLE `'+mysql_table+'` (id INT NOT NULL PRIMARY KEY,qty INT,grp VARCHAR(10)) ENGINE=InnoDB')
            c.execute("INSERT INTO `"+mysql_table+"` VALUES(1,2,'a'),(2,3,'b'),(3,-1,'a'),(4,NULL,'c'),(5,2,'a')")
        admins['mysql'].client.commit();left=binding('mysql',mysql_table);pg=h.fixture(h.pg14,INPUT);right=pg['bindings']['a']
        cols=[{'name':'grp','data_type':'text','nullable':True},{'name':'total','data_type':'bigint','nullable':True},{'name':'n','data_type':'bigint','nullable':False}]
        output=objbinding(sc,s3_object(sc['source_id'],s3,{'name':'runs/'+suffix+'/aggregate/','format':'parquet','columns':cols}))
        graph={'format_version':1,'nodes':[source('left',left),source('right',right)],'edges':[edge('left','union','left'),edge('right','union','right'),edge('union','aggregate')]}
        fields=[{'id':n,'name':n,'left':'left:'+column(left,n),'right':'right:'+column(right,n)} for n in ('id','qty','grp')]
        graph['nodes'] += [{'id':'union','type':'Union','config':{'mode':'all','fields':fields}},{'id':'aggregate','type':'Aggregate','config':{'group_by':['union:grp'],'aggregates':[{'id':'total','name':'total','function':'sum','attribute':'union:qty'},{'id':'n','name':'n','function':'count','attribute':None}]}}]
        append_target(graph,'aggregate',output,{'grp':attr('union:grp'),'total':attr('aggregate:total'),'n':attr('aggregate:n')},mode='create')
        def published_rows():
            from dataflow_manager.connectors.formats import read_batches
            rid=h.run_ids[-1];targets=h.controller.store.run('targets',rid);effects=targets[0]['effects'];owned_objects.extend(effects['created_objects']);rows=[]
            for key in effects['published_objects']:
                path=private/('verify_'+uuid4().hex);s3.download(key,path)
                try:rows += [tuple(r[n] for n in ('grp','total','n')) for b in read_batches(path,'parquet',file_schema(cols)) for r in b.to_pylist()]
                finally:path.unlink()
            return rows
        await execute('mysql_postgresql_aggregate_to_minio',None,None,published_rows,expected=[('a',6,6),('b',6,2),('c',None,2)],graph=graph)
        # MinIO/Parquet -> Oracle, independent native SELECT after commit.
        from oracle_stand import load as oracle_load,sql
        from oracle_live import client as oracle_client
        os_state,_=oracle_load();username=os_state['username'];name='STORAGE_'+suffix[:20].upper();oracle_tables.append((os_state,username,name))
        sql(os_state,'alter session set container=FREEPDB1;\ncreate table "'+username+'"."'+name+'" ("id" NUMBER(9,0) NOT NULL PRIMARY KEY,"label" NVARCHAR2(80),"amount" NUMBER(18,6),"stamp" TIMESTAMP(6));')
        h.ca.write_bytes(h.ca.read_bytes()+Path(os_state['ca_file']).read_bytes());h.controller.policy[0]['ports'].append(os_state['port'])
        c=service.create_connection({'connector_id':'oracle','connector_config_version':1,'name':'Synthetic oracle storage '+suffix,'description':'v052','configuration':{'host':'127.0.0.1','port':os_state['port'],'service_name':os_state['service_name']},'authentication_method':'password','credentials':json.loads(Path(os_state['auth_file']).read_text()),'read_enabled':True});h.source_ids.append(UUID(c['source_id']))
        with oracle_client() as oc:right=objbinding(c,relational_object(c['source_id'],oc.metadata({'name':name})))
        cols=[{'name':'id','data_type':'numeric(9,0)','nullable':False},{'name':'label','data_type':'text','nullable':True},{'name':'amount','data_type':'numeric(18,6)','nullable':True},{'name':'stamp','data_type':'timestamp(6) without time zone','nullable':True}]
        expected=[(Decimal(1),'alpha',Decimal('12.340001'),datetime(2026,1,1,1,2,3,456789)),(Decimal(2),None,None,None),(Decimal(3),'Привет 世界',Decimal('-0.000001'),datetime(2026,1,2,3,4,5))]
        import pyarrow as pa
        from dataflow_manager.connectors.formats import write_batch
        path=private/('seed_'+uuid4().hex);key='runs/'+suffix+'/input.parquet'
        write_batch(path,pa.RecordBatch.from_pylist([dict(zip(('id','label','amount','stamp'),r)) for r in expected],schema=file_schema(cols)),'parquet')
        try:s3.put_new(key,path,Operation(write_granted=True,confirmed=True,mode='create',format='parquet',privileges=frozenset({'put_object'}),conditional_create_verified=True));owned_objects.append(key)
        finally:path.unlink()
        left=objbinding(sc,s3_object(sc['source_id'],s3,{'name':key,'format':'parquet'}))
        def oracle_rows():
            with oracle_client() as oc:return [tuple(row) for b in oc.read_batches({'name':name},('id','label','amount','stamp'),batch_rows=2) for row in b]
        await execute('minio_parquet_to_oracle',left,right,oracle_rows,expected=expected)
    finally:
        for ident,name in owned_tables:
            if ident=='clickhouse':ch.client.command('DROP TABLE '+name)
            else:
                with admins[ident].client.cursor() as c:c.execute('DROP TABLE `'+name+'`')
                admins[ident].client.commit()
        for os_state,username,name in oracle_tables:
            from oracle_stand import sql
            sql(os_state,'alter session set container=FREEPDB1;\ndrop table "'+username+'"."'+name+'" purge;')
        for key in set(owned_objects):
            assert key.startswith('runs/'+suffix+'/');s3._call('delete_object',Key=key)
        ch.close();s3.close()
