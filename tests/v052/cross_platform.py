"""Real saved-version relational ETL; exact independent destination assertions."""
import asyncio
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import sys
from uuid import UUID,uuid4
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests/v05'))
from harness import Harness
from live_support import require
from scenarios import source,append_target,attr,column
from dataflow_manager.connectors.service import ConnectionService
from dataflow_manager.connectors.metadata import relational_object
from dataflow_manager.pipelines.bindings import BindingRepository
from mysql_live import client
from mysql_stand import load

EXPECTED=[(Decimal('1'),'alpha',Decimal('12.340001'),datetime(2026,1,1,1,2,3,456789)),
          (Decimal('2'),None,None,None),
          (Decimal('3'),'Привет 世界',Decimal('-0.000001'),datetime(2026,1,2,3,4,5))]
FIELDS=('id','label','amount','stamp')


def simple(left,right):
    g={'format_version':1,'nodes':[source('input',left)],'edges':[]}
    return append_target(g,'input',right,{c['name']:attr('input:'+column(left,c['name'])) for c in right['columns']})


async def main():
    oracle_only='--oracle' in sys.argv
    storage_only='--storage' in sys.argv
    mssql_only='--mssql' in sys.argv
    h=Harness('v052-cross');state,_=load();private=Path(state['private_dir']);service=ConnectionService(h.factory,h.sources._crypto)
    h.ca.write_bytes(h.ca.read_bytes()+Path(state['ca_file']).read_bytes());await h.start()
    h.controller.policy[0]['ports'] += [v['port'] for v in state['resources'].values()]
    clients={ident:client(ident) for ident in ('mysql','mariadb')};admins={ident:client(ident,'admin') for ident in clients};tables=[]
    suffix=uuid4().hex;connections={};results=(json.loads((ROOT/'tests/v052/cross-platform-results.json').read_text())['results'] if (ROOT/'tests/v052/cross-platform-results.json').exists() else {});oracle_tables=[];report={'results':results,'synthetic_only':True,'protected_resources_touched':False,'profile':'managed_relational_profiles'}
    def binding(ident,table):
        c=connections[ident];native=clients[ident].metadata({'name':table});obj=relational_object(c['source_id'],native)
        payload={'format_version':2,'connector_id':ident,'server_version':native['server_version'],'scope':['synthetic'],'completeness':'visible_only','objects':[obj]}
        saved=service.publish_metadata(UUID(c['source_id']),c['revision'],payload)
        return h.sources._run(lambda repo:BindingRepository(repo).resolve(UUID(c['source_id']),UUID(saved['id']),0))
    def fixture(ident,seed=False):
        name='cross_'+uuid4().hex[:20];admin=admins[ident]
        with admin.client.cursor() as cur:
            cur.execute('CREATE TABLE `'+name+'` (id DECIMAL(9,0) NOT NULL PRIMARY KEY,label VARCHAR(80),amount DECIMAL(18,6),stamp DATETIME(6)) ENGINE=InnoDB')
            if seed:cur.executemany('INSERT INTO `'+name+'` VALUES(%s,%s,%s,%s)',EXPECTED)
        admin.client.commit();tables.append((ident,name));return name,binding(ident,name)
    def pg_fixture(seed=False):
        fixture=h.fixture(h.pg18,['CREATE TABLE etl.data(id numeric(9,0) PRIMARY KEY,label text,amount numeric(18,6),stamp timestamp(6))'],write=not seed)
        if seed:
            with h.pg18.connect(fixture['database']) as c:c.cursor().executemany('INSERT INTO etl.data VALUES(%s,%s,%s,%s)',EXPECTED)
        return fixture,fixture['bindings']['data']
    async def execute(name,left,right,actual,*,expected=EXPECTED,graph=None):
        result=await h.run(graph or simple(left,right),limits={'deadline_seconds':120,'disk_mb':256,'batch_rows':2})
        if result['state']!='SUCCEEDED':
            details={'name':name,'run':result}
            for method in ('events','nodes','targets'):details[method]=await h.controller.db(method,UUID(result['id']))
            (private/'engine-failure.json').write_text(json.dumps(details,indent=2)+'\n')
        require(result['state']=='SUCCEEDED',name+'_'+str(result.get('error_code')))
        rows=actual();require(sorted(rows,key=repr)==sorted(expected,key=repr),name+'_EXACT_VALUES')
        results[name]={'status':'PASS','run_id':result['id'],'exact_destination_values':True,'rows':len(rows)}
        (ROOT/'tests/v052/cross-platform-results.json').write_text(json.dumps(report,indent=2)+'\n')
        print('PASS '+name+' exact destination values',flush=True)
    try:
        for ident in clients:
            config={'host':'127.0.0.1','port':state['resources'][ident]['port'],'database':'synthetic'}
            credentials=json.loads((private/ident/'auth.json').read_text())
            connections[ident]=service.create_connection({'connector_id':ident,'connector_config_version':1,'name':'Synthetic '+ident+' '+suffix,'description':'v052 exact pipeline fixture','configuration':config,'authentication_method':'password','credentials':credentials,'read_enabled':True})
            h.source_ids.append(UUID(connections[ident]['source_id']))
        for ident in ([] if oracle_only or storage_only or mssql_only else clients):
            src,srcb=fixture(ident,True);target,targetb=pg_fixture()
            await execute(ident+'_to_postgresql',srcb,targetb,lambda target=target:h.rows(target,'SELECT id,label,amount,stamp FROM etl.data ORDER BY id'))
            pg,pgb=pg_fixture(True);dest,destb=fixture(ident)
            await execute('postgresql_to_'+ident,pgb,destb,lambda ident=ident,dest=dest:[tuple(r) for batch in clients[ident].read_batches({'name':dest},FIELDS,batch_rows=2) for r in batch])
        for left,right in ([] if oracle_only or storage_only or mssql_only else [('mysql','mariadb'),('mariadb','mysql')]):
            _,srcb=fixture(left,True);dest,destb=fixture(right)
            await execute(left+'_to_'+right,srcb,destb,lambda right=right,dest=dest:[tuple(r) for batch in clients[right].read_batches({'name':dest},FIELDS,batch_rows=2) for r in batch])
        if mssql_only:
            from mssql_flows import run_mssql
            await run_mssql(h,service,pg_fixture,execute)
        if storage_only:
            from storage_flows import run_storage
            await run_storage(h,service,connections,clients,admins,binding,pg_fixture,execute)
        if oracle_only:
            from oracle_stand import load as oracle_load,sql as oracle_sql
            from oracle_live import client as oracle_client
            os_state,_=oracle_load();username=os_state['username']
            h.ca.write_bytes(h.ca.read_bytes()+Path(os_state['ca_file']).read_bytes())
            h.controller.policy[0]['ports'].append(os_state['port'])
            auth=json.loads(Path(os_state['auth_file']).read_text())
            oc=service.create_connection({'connector_id':'oracle','connector_config_version':1,'name':'Synthetic oracle '+suffix,'description':'v052 exact pipeline fixture','configuration':{'host':'127.0.0.1','port':os_state['port'],'service_name':os_state['service_name']},'authentication_method':'password','credentials':auth,'read_enabled':True})
            h.source_ids.append(UUID(oc['source_id']))
            def oracle_fixture(seed=False):
                name='CROSS_'+uuid4().hex[:20].upper();oracle_tables.append((os_state,username,name))
                body='alter session set container=FREEPDB1;\ncreate table "'+username+'"."'+name+'" ("id" NUMBER(9,0) NOT NULL PRIMARY KEY,"label" NVARCHAR2(80),"amount" NUMBER(18,6),"stamp" TIMESTAMP(6));\n'
                if seed:
                    body += ''.join('insert into "'+username+'"."'+name+'" values ('+str(row[0])+','+("NULL" if row[1] is None else "UNISTR('"+''.join(('\\'+format(ord(c),'04X')) if ord(c)>127 else c for c in row[1])+"')")+','+('NULL' if row[2] is None else str(row[2]))+','+('NULL' if row[3] is None else "TO_TIMESTAMP('"+str(row[3])+"','YYYY-MM-DD HH24:MI:SS.FF6')")+');\n' for row in EXPECTED)
                    body+='commit;\n'
                oracle_sql(os_state,body)
                with oracle_client() as c:native=c.metadata({'name':name})
                obj=relational_object(oc['source_id'],native)
                saved=service.publish_metadata(UUID(oc['source_id']),oc['revision'],{'format_version':2,'connector_id':'oracle','server_version':native['server_version'],'scope':[username],'completeness':'visible_only','objects':[obj]})
                b=h.sources._run(lambda repo:BindingRepository(repo).resolve(UUID(oc['source_id']),UUID(saved['id']),0))
                return name,b
            _,ob=oracle_fixture(True);pg,pgb=pg_fixture()
            await execute('oracle_to_postgresql',ob,pgb,lambda:h.rows(pg,'SELECT id,label,amount,stamp FROM etl.data ORDER BY id'))
            pg,pgb=pg_fixture(True);name,ob=oracle_fixture()
            def actual_oracle():
                with oracle_client() as c:return [tuple(r) for batch in c.read_batches({'name':name},FIELDS,batch_rows=2) for r in batch]
            await execute('postgresql_to_oracle',pgb,ob,actual_oracle)
    finally:
        for os_state,username,name in oracle_tables:
            from oracle_stand import sql as oracle_sql
            oracle_sql(os_state,'alter session set container=FREEPDB1;\ndrop table "'+username+'"."'+name+'" purge;')
        for ident,name in tables:
            with admins[ident].client.cursor() as cur:cur.execute('DROP TABLE `'+name+'`')
            admins[ident].client.commit()
        for c in [*clients.values(),*admins.values()]:c.close()
        await h.close()

if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as error:
        import traceback
        state,_=load();(Path(state['private_dir'])/'cross-error.txt').write_text(traceback.format_exc())
        print('CROSS_PLATFORM_FAILED '+type(error).__name__,flush=True);raise SystemExit(1)
