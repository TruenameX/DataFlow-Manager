"""All four new Target Upsert modes through immutable pipeline/worker/controller."""
import argparse,asyncio,json,sys
from pathlib import Path
from uuid import UUID,uuid4
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'tests/v05'))
from harness import Harness
from live_support import require
from scenarios import source,append_target,attr,column
from cross_platform import EXPECTED,FIELDS
from dataflow_manager.connectors.service import ConnectionService
from dataflow_manager.connectors.metadata import relational_object
from dataflow_manager.pipelines.bindings import BindingRepository


PROFILES={'all':('mysql','mariadb','oracle','mssql'),'mysql':('mysql','mariadb'),'oracle':('oracle',),'mssql':('mssql',)}


def options(argv=None):
    parser=argparse.ArgumentParser(description='Owned synthetic native Target demos and managed preview profiles.')
    mode=parser.add_mutually_exclusive_group();mode.add_argument('--preview',action='store_true');mode.add_argument('--browser',action='store_true')
    parser.add_argument('--installed',action='store_true')
    parser.add_argument('--profile',choices=tuple(PROFILES),default='all',help='mysql includes MySQL and MariaDB; profiles select fixtures, never stop servers')
    args=parser.parse_args(argv)
    if args.browser and args.profile!='all':parser.error('Browser acceptance uses --profile all; partial profiles are for managed preview/native preflight.')
    return args


async def main(args=None):
    args=args or options();selected=PROFILES[args.profile]
    h=Harness('v052-preview-'+args.profile if args.preview else 'v052-engine-upsert');await h.start();service=ConnectionService(h.factory,h.sources._crypto);clean=[];results={};private=ROOT/'tests/v052/.private';resources={};verifiers={};reference_sources={};reference_cleanup=[]
    def conn(ident,config,auth,ca):
        h.ca.write_bytes(h.ca.read_bytes()+Path(ca).read_bytes());h.controller.policy[0]['ports'].append(config['port'])
        c=service.create_connection({'connector_id':ident,'connector_config_version':1,'name':'Synthetic Upsert '+ident+' '+uuid4().hex,'description':'v052 engine Upsert','configuration':config,'authentication_method':'password','credentials':auth,'read_enabled':True});h.source_ids.append(UUID(c['source_id']));resources[ident]={'id':c['source_id'],'configuration':config,'credentials':auth,'name':ident};return c
    def binding(c,metadata):
        resources[c['connector_id']]['dataset']=metadata['name']
        obj=relational_object(c['source_id'],metadata);saved=service.publish_metadata(UUID(c['source_id']),c['revision'],{'format_version':2,'connector_id':c['connector_id'],'server_version':metadata['server_version'],'scope':[obj['path'][0][1]],'completeness':'visible_only','objects':[obj]})
        resources[c['connector_id']]['snapshot']=saved['id']
        return h.sources._run(lambda repo:BindingRepository(repo).resolve(UUID(c['source_id']),UUID(saved['id']),0))
    async def run(ident,target,read):
        keytype='integer' if ident in ('mysql','mariadb') else 'numeric(9,0)'
        pg=h.fixture(h.pg18,['CREATE TABLE etl.data(id '+keytype+' PRIMARY KEY,label text,amount numeric(18,6),stamp timestamp(6))'])
        with h.pg18.connect(pg['database']) as p:p.cursor().executemany('INSERT INTO etl.data VALUES(%s,%s,%s,%s)',EXPECTED)
        reference_sources.setdefault('postgresql',{'id':str(pg['source_id']),'connector':'postgresql','dataset':'data','snapshot':pg['bindings']['data']['snapshot_id']})
        left=pg['bindings']['data'];graph=append_target({'format_version':1,'nodes':[source('input',left)],'edges':[]},'input',target,{n:attr('input:'+column(left,n)) for n in FIELDS},mode='upsert',keys=('id',),updates=('label','amount','stamp'))
        result=await h.run(graph,limits={'deadline_seconds':120,'disk_mb':256,'batch_rows':2})
        require(result['state']=='SUCCEEDED',ident+'_'+str(result.get('error_code')))
        expected=[(int(r[0]),*r[1:]) for r in EXPECTED] if ident in ('mysql','mariadb') else EXPECTED
        require(sorted(read())==expected,ident+'_EXACT_UPDATED_AND_INSERTED_VALUES')
        targets=h.controller.store.run('targets',UUID(result['id']));require(targets[0]['state']=='COMMITTED' and targets[0]['effects']['strategy']=='transactional_commit','NATIVE_TX_OUTCOME')
        pid=h.pipeline_ids[-1];draft=h.pipelines.run('get',pid)
        changed=h.pipelines.run('update',pid,{'expected_revision':draft['revision'],'name':'PostgreSQL → '+{'oracle':'Oracle','mssql':'SQL Server','mysql':'MySQL','mariadb':'MariaDB'}[ident]+' · Upsert','description':'Synthetic preview; exact expected destination checked independently'},write=True)
        h.pipelines.run('save_version',pid,changed['revision'],write=True)
        resources[ident]['pipeline']=str(pid);verifiers[ident]=read
        results[ident]={'status':'PASS','run_id':result['id'],'updated_and_inserted_values_verified':True,'native_affected_rows':targets[0]['rows_committed'],'input_rows':3}
        print('PASS engine '+ident+' Upsert exact update/insert',flush=True)
    try:
        if any(ident in selected for ident in ('mysql','mariadb')):
            from mysql_stand import load
            from mysql_live import client
            state,_=load();mp=Path(state['private_dir'])
            for ident in (i for i in ('mysql','mariadb') if i in selected):
                name='upsert_'+uuid4().hex[:20]
                with client(ident,'admin') as admin:
                    with admin.client.cursor() as c:
                        c.execute('CREATE TABLE `'+name+'`(id INT NOT NULL PRIMARY KEY,label VARCHAR(80),amount DECIMAL(18,6),stamp DATETIME(6)) ENGINE=InnoDB')
                        c.execute("INSERT INTO `"+name+"` VALUES(1,'old',99,NULL)")
                    admin.client.commit()
                clean.append((ident,name));c=conn(ident,{'host':'127.0.0.1','port':state['resources'][ident]['port'],'database':'synthetic'},json.loads((mp/ident/'auth.json').read_text()),state['ca_file'])
                with client(ident) as native:b=binding(c,native.metadata({'name':name}))
                def read(ident=ident,name=name):
                    with client(ident) as native:return [tuple(r) for batch in native.read_batches({'name':name},FIELDS,batch_rows=2) for r in batch]
                await run(ident,b,read)
        if 'oracle' in selected:
            from oracle_stand import load as oload,sql
            from oracle_live import client as oc
            state,_=oload();owner=state['username'];name='UPSERT_'+uuid4().hex[:20].upper();clean.append(('oracle',name))
            sql(state,'alter session set container=FREEPDB1;\ncreate table "'+owner+'"."'+name+'"("id" NUMBER(9,0) NOT NULL PRIMARY KEY,"label" NVARCHAR2(80),"amount" NUMBER(18,6),"stamp" TIMESTAMP(6));\ninsert into "'+owner+'"."'+name+'" values(1,\'old\',99,NULL);\ncommit;')
            c=conn('oracle',{'host':'127.0.0.1','port':state['port'],'service_name':state['service_name']},json.loads(Path(state['auth_file']).read_text()),state['ca_file'])
            with oc() as native:b=binding(c,native.metadata({'name':name}))
            def oread(name=name):
                with oc() as native:return [tuple(r) for batch in native.read_batches({'name':name},FIELDS,batch_rows=2) for r in batch]
            await run('oracle',b,oread)
        if 'mssql' in selected:
            from mssql_stand import load as mload
            from mssql_live import clients,execute
            state,_=mload();name='upsert_'+uuid4().hex[:20];clean.append(('mssql',name))
            with clients(admin=True,database=state['database']) as admin:
                execute(admin,'CREATE TABLE etl.['+name+'](id DECIMAL(9,0) NOT NULL PRIMARY KEY,label NVARCHAR(80),amount DECIMAL(18,6),stamp DATETIME2(6))')
                execute(admin,"INSERT INTO etl.["+name+"] VALUES(1,'old',99,NULL)");admin.connection.commit()
            c=conn('mssql',{'host':'127.0.0.1','port':state['port'],'database':state['database'],'schema_name':'etl'},json.loads((Path(state['private_dir'])/'auth.json').read_text()),state['ca_file'])
            with clients() as native:b=binding(c,native.metadata({'schema':'etl','name':name}))
            def mread(name=name):
                with clients() as native:return [tuple(r) for batch in native.read_batches({'schema':'etl','name':name},FIELDS,batch_rows=2) for r in batch]
            await run('mssql',b,mread)
        report_name='preview-preflight-'+args.profile+'.json' if args.preview or args.profile!='all' else 'engine-upsert-results.json'
        (ROOT/'tests/v052'/report_name).write_text(json.dumps({'status':'PASS','profile':args.profile,'selected_connectors':list(selected),'results':results,'synthetic_only':True,'protected_resources_touched':False},indent=2)+'\n')
        if args.preview:
            from preview_sources import add_reference_sources
            extra,reference_cleanup=add_reference_sources(h,service)
            reference_sources.update(extra)
        if args.browser or args.preview:
            from preview import serve
            await h.controller.shutdown();h.controller=None
            await serve(h,resources,verifiers,preview=args.preview,profile=args.profile,reference_sources=reference_sources)

    finally:
        for ident,name in clean:
            if ident in ('mysql','mariadb'):
                from mysql_live import client
                with client(ident,'admin') as admin:
                    with admin.client.cursor() as c:c.execute('DROP TABLE `'+name+'`')
                    admin.client.commit()
            elif ident=='oracle':
                from oracle_stand import load as oload,sql
                s,_=oload();sql(s,'alter session set container=FREEPDB1;\ndrop table "'+s['username']+'"."'+name+'" purge;')
            else:
                from mssql_stand import load as mload
                from mssql_live import clients,execute
                s,_=mload()
                with clients(admin=True,database=s['database']) as admin:execute(admin,'DROP TABLE etl.['+name+']');admin.connection.commit()
        await h.close()
        for callback in reference_cleanup:callback()
if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as error:
        import traceback
        folder=ROOT/'tests/v052/.private';folder.mkdir(exist_ok=True,mode=0o700);(folder/'engine-upsert-error.txt').write_text(traceback.format_exc())
        print('ENGINE_UPSERT_FAILED '+type(error).__name__,flush=True);raise SystemExit(1)
