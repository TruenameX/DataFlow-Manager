"""All six required streams through the real immutable Pipeline/Execution engine."""
import asyncio
from dataclasses import replace
from decimal import Decimal
import json
from pathlib import Path
import sys
from uuid import UUID,uuid4
from stand import ROOT,load
sys.path.insert(0,str(ROOT/'tests/v05'))
from live_support import require
from harness import Harness
from scenarios import INPUT,source,append_target,attr,column,all_nodes
from live_adapters import clients
from dataflow_manager.connectors.service import ConnectionService
from dataflow_manager.connectors.metadata import ch_object,s3_object
from dataflow_manager.pipelines.bindings import BindingRepository


async def main():
    h=Harness('v051-cross');ch,s3,state,private=clients();service=ConnectionService(h.factory,h.sources._crypto)
    h.ca.write_bytes(h.ca.read_bytes()+Path(state['ca_file']).read_bytes())
    await h.start();h.controller.policy[0]['ports'] += [state['resources'][k]['port'] for k in ('clickhouse','minio')]
    suffix=uuid4().hex;report={'results':{},'protected_resources_touched':False,'synthetic_only':True}
    def create_connection(ident):
        auth=json.loads((private/('ch-auth.json' if ident=='clickhouse' else 's3-auth.json')).read_text())
        config={'host':'127.0.0.1','port':state['resources']['clickhouse' if ident=='clickhouse' else 'minio']['port']}
        if ident=='s3':config.update(bucket='dfm-synthetic',prefixes=['runs/'])
        created=service.create_connection({'connector_id':ident,'connector_config_version':1,'name':'Synthetic '+ident+' '+suffix,
            'description':'v051 isolated exact-value test','configuration':config,'authentication_method':'password' if ident=='clickhouse' else 'access_key',
            'credentials':auth,'read_enabled':True})
        h.source_ids.append(UUID(created['source_id']));return created
    def binding(connection,obj):
        payload={'format_version':2,'server_version':ch.client.server_version if obj['connector_id']=='clickhouse' else 's3-compatible',
            'scope':['default'] if obj['connector_id']=='clickhouse' else ['dfm-synthetic'],'completeness':'visible_only',
            'connector_id':obj['connector_id'],'objects':[obj]}
        saved=service.publish_metadata(UUID(connection['source_id']),connection['revision'],payload)
        return h.sources._run(lambda repo:BindingRepository(repo).resolve(UUID(connection['source_id']),UUID(saved['id']),0))
    def simple(left,right):
        graph={'format_version':1,'nodes':[source('input',left)],'edges':[]}
        return append_target(graph,'input',right,{c['name']:attr('input:'+column(left,c['name'])) for c in right['columns']},mode='create' if right.get('connector_id')=='s3' else 'append')
    async def run(name,graph):
        result=await h.run(graph,limits={'deadline_seconds':120,'disk_mb':256,'batch_rows':2})
        if result['state']!='SUCCEEDED':
            record={'run':result}
            for method in ('events','nodes','targets'):record[method]=await h.controller.db(method,UUID(result['id']))
            (ROOT/'tests/v051/cross-failure.json').write_text(json.dumps(record,indent=2)+'\n')
        require(result['state']=='SUCCEEDED',name+'_'+str(result.get('error_code')))
        pid=h.pipeline_ids[-1];draft=h.pipelines.run('get',pid)
        updated=h.pipelines.run('update',pid,{'expected_revision':draft['revision'],'name':name.replace('_',' → '),'description':'Synthetic v0.5.1 demo; exact expected destination checked independently'},write=True)
        h.pipelines.run('save_version',pid,updated['revision'],write=True)

        report['results'][name]={'status':'RUN_SUCCEEDED','run_id':result['id']};return UUID(result['id'])
    def output_object(run_id):
        targets=h.controller.store.run('targets',run_id)
        return next(t for t in targets if t['effects'].get('published_objects'))['effects']['published_objects'][0]
    def verify_file(key,format,expected):
        from dataflow_manager.connectors.formats import read_batches
        from dataflow_manager.connectors.metadata import file_schema
        actual=[]
        for item in key if isinstance(key,list) else [key]:
            local=private/('verify_'+uuid4().hex);s3.download(item,local)
            obj=s3_object(sc['source_id'],s3,{'name':item,'format':format,'columns':file_columns})
            actual += [tuple(row[c['name']] for c in obj['columns']) for batch in read_batches(local,format,file_schema(obj['columns'])) for row in batch.to_pylist()]
            local.unlink()
        require(sorted(actual)==sorted(expected),'FILE_EXACT_VALUES')
    try:
        cc=create_connection('clickhouse');sc=create_connection('s3')
        pg=h.fixture(h.pg18,["CREATE TABLE etl.data(id integer,label text,amount numeric(18,6))",
            "INSERT INTO etl.data VALUES(1,'alpha',12.340001),(2,'beta',NULL),(3,'empty',-0.000001)"])
        expected=[(1,'alpha',Decimal('12.340001')),(2,'beta',None),(3,'empty',Decimal('-0.000001'))]
        table='cross_'+suffix;ch.client.command('CREATE TABLE '+table+' (id Int32,label String,amount Nullable(Decimal(18,6))) ENGINE=MergeTree ORDER BY id')
        cb=binding(cc,ch_object(cc['source_id'],ch.metadata(table)))
        rid=await run('postgresql_to_clickhouse',simple(pg['bindings']['data'],cb))
        actual=[tuple(v.decode('utf-8') if isinstance(v,bytes) else v for v in r) for b in ch.read_batches(table,('id','label','amount')) for r in b]
        require(sorted(actual)==expected,'CH_EXACT_VALUES');report['results']['postgresql_to_clickhouse']['exact_values']='PASS'
        target=h.fixture(h.pg18,['CREATE TABLE etl.result(id integer,label text,amount numeric(18,6))'],write=True)
        await run('clickhouse_to_postgresql',simple(cb,target['bindings']['result']))
        require(h.rows(target,'SELECT id,label,amount FROM etl.result ORDER BY id')==expected,'PG_EXACT_VALUES');report['results']['clickhouse_to_postgresql']['exact_values']='PASS'
        file_columns=[{k:c[k] for k in ('name','data_type','nullable')} for c in pg['bindings']['data']['columns']]
        sb=binding(sc,s3_object(sc['source_id'],s3,{'name':'runs/'+suffix+'/parquet/','format':'parquet','columns':file_columns}))
        rid=await run('postgresql_to_minio_parquet',simple(pg['bindings']['data'],sb));key=output_object(rid)
        published=h.controller.store.run('targets',rid)[0]['effects']['published_objects']
        require(len(published)==2,'MULTIFILE_PUBLICATION')
        verify_file(published,'parquet',expected);report['results']['postgresql_to_minio_parquet'].update(exact_values='PASS',published_files=len(published))
        manifest_prefix=key.rsplit('/',1)[0]+'/'
        input_file=binding(sc,s3_object(sc['source_id'],s3,{'name':manifest_prefix,'format':'parquet','manifest_key':manifest_prefix+'_manifest.json'}))
        target=h.fixture(h.pg18,['CREATE TABLE etl.result(id integer,label text,amount numeric(18,6))'],write=True)
        await run('minio_parquet_to_postgresql',simple(input_file,target['bindings']['result']))
        require(h.rows(target,'SELECT id,label,amount FROM etl.result ORDER BY id')==expected,'PARQUET_PG_EXACT');report['results']['minio_parquet_to_postgresql']['exact_values']='PASS'
        from dataflow_manager.connectors.formats import write_batch
        from dataflow_manager.connectors.metadata import file_schema
        from dataflow_manager.connectors.sdk import Operation
        import pyarrow as pa
        csvkey='runs/'+suffix+'/input.csv';local=private/('csv_'+suffix)
        write_batch(local,pa.RecordBatch.from_pylist([dict(zip(['id','label','amount'],r)) for r in expected],schema=file_schema(file_columns)),'csv')
        s3.put_new(csvkey,local,Operation(write_granted=True,confirmed=True,privileges=frozenset({'put_object'}),mode='create',format='csv',conditional_create_verified=True));local.unlink()
        csvbinding=binding(sc,s3_object(sc['source_id'],s3,{'name':csvkey,'format':'csv','columns':file_columns}))
        csvtable='csv_'+suffix;ch.client.command('CREATE TABLE '+csvtable+' (id Int32,label String,amount Nullable(Decimal(18,6))) ENGINE=MergeTree ORDER BY id')
        csvtarget=binding(cc,ch_object(cc['source_id'],ch.metadata(csvtable)))
        await run('minio_csv_to_clickhouse',simple(csvbinding,csvtarget))
        actual=[tuple(v.decode('utf-8') if isinstance(v,bytes) else v for v in r) for b in ch.read_batches(csvtable,('id','label','amount')) for r in b]
        require(sorted(actual)==expected,'CSV_CH_EXACT');report['results']['minio_csv_to_clickhouse']['exact_values']='PASS'
        left=h.fixture(h.pg14,INPUT);jointable='join_'+suffix
        ch.client.command('CREATE TABLE '+jointable+' (id Int32,category String) ENGINE=MergeTree ORDER BY id')
        ch.client.insert(jointable,[(1,'x'),(2,'y'),(5,'x')],column_names=['id','category'])
        right=binding(cc,ch_object(cc['source_id'],ch.metadata(jointable)))
        file_columns=[{'name':'category','data_type':'text','nullable':True},{'name':'total','data_type':'bigint','nullable':True},{'name':'n','data_type':'bigint','nullable':True}]
        destination=binding(sc,s3_object(sc['source_id'],s3,{'name':'runs/'+suffix+'/join/','format':'parquet','columns':file_columns}))
        graph=all_nodes(left['bindings']['a'],right,destination);next(n for n in graph['nodes'] if n['type']=='Target')['config']['mode']='create'
        rid=await run('postgresql_clickhouse_join_to_minio',graph)
        output_object_key=output_object(rid)
        verify_file(output_object_key,'parquet',[('x',16,4),('y',12,2)]);report['results']['postgresql_clickhouse_join_to_minio']['exact_values']='PASS'
        (ROOT/'tests/v051/cross-platform-results.json').write_text(json.dumps(report,indent=2)+'\n')
        print('PASS all six real cross-platform ETL streams; independent exact values')
        if '--browser' in sys.argv or '--preview' in sys.argv:
            from preview import serve
            await h.controller.shutdown();h.controller=None
            fixture={'pipeline':str(h.pipeline_ids[-1]),'connections':[
                {'id':str(pg['source_id']),'connector':'postgresql','dataset':'data'},
                {'id':cc['source_id'],'connector':'clickhouse','dataset':table},
                {'id':sc['source_id'],'connector':'s3','dataset':output_object_key}],
                'result':str(private/'browser-target.json')}
            await serve(h,private,fixture,preview='--preview' in sys.argv)

    finally:
        ch.close();s3.close();await h.close()


if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as error:
        import traceback
        state,_=load();(Path(state['private_dir'])/'cross-error.txt').write_text(traceback.format_exc())
        print('CROSS_PLATFORM_FAILED '+type(error).__name__);raise SystemExit(1)
