"""Saved immutable pipeline versions, actual StarRocks ↔ PostgreSQL workers.

Uses only registered synthetic own resources; exact native target SELECT is
independent of reader/planner execution. No records are persisted in evidence.
"""
import asyncio,json,sys,traceback
from pathlib import Path
from uuid import UUID,uuid4
from datetime import datetime
from decimal import Decimal
from time import monotonic
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests/v05'))
from harness import Harness
from scenarios import source,append_target,attr,column
from starrocks_stand import load,connect
from dataflow_manager.connectors.configuration import PasswordAuth,StarRocksConfig
from dataflow_manager.connectors.service import ConnectionService
from dataflow_manager.connectors.metadata import relational_object
from dataflow_manager.connectors.starrocks import StarRocksConnector
from dataflow_manager.pipelines.bindings import BindingRepository
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget
from ipaddress import ip_network
FIELDS=('id','label','amount','stamp')
EXPECTED=[(1,'Привет 世界',Decimal('12.340001'),datetime(2026,1,1,1,2,3,456789)),(2,'',Decimal('-0.000001'),datetime(2000,2,29,0,0,0,1)),(3,None,None,None)]


def graph(left,right,upsert=False):
    g={'format_version':1,'nodes':[source('input',left)],'edges':[]}
    return append_target(g,'input',right,{f:attr('input:'+column(left,f)) for f in FIELDS},mode='upsert' if upsert else 'append',keys=('id',) if upsert else (),updates=FIELDS[1:] if upsert else ())


async def main(browser=False,preview=False,after=None):
    global EXPECTED
    if browser or preview or after:
        from cross_platform import EXPECTED as PREVIEW_EXPECTED
        EXPECTED=[(int(r[0]),*r[1:]) for r in PREVIEW_EXPECTED]
    state,_=load();h=Harness('v053-starrocks-engine');owned=[];result={'status':'NOT VERIFIED','server_version':state['server_version'],'results':{},'synthetic_only':True,'record_rows_persisted':False,'protected_resources_touched':False}
    private=Path(state['private_dir']);auth=json.loads((private/'auth.json').read_text());service=ConnectionService(h.factory,h.sources._crypto)
    report=ROOT/'tests/v053/starrocks-cross-results.json'
    def save():report.write_text(json.dumps(result,indent=2)+'\n')
    def sql(statement,args=None,fetch=False):
        with connect(state,role='admin') as db:
            with db.cursor() as c:c.execute(statement,args);return c.fetchall() if fetch else None
    policy=NetworkPolicy((NetworkTarget('127.0.0.1',frozenset({state['port'],state['load_port']}),(ip_network('127.0.0.1/32'),)),))
    config={'host':'127.0.0.1','port':state['port'],'load_host':'127.0.0.1','load_port':state['load_port'],'database':'synthetic'}
    c=None
    def fixture(model='DUPLICATE',seed=False):
        name='r053_cross_'+uuid4().hex[:16]
        sql(f'CREATE TABLE `{name}` (id INT NOT NULL,label VARCHAR(100) NULL,amount DECIMAL(18,6) NULL,stamp DATETIME NULL) {model} KEY(id) DISTRIBUTED BY HASH(id) BUCKETS 1 PROPERTIES("replication_num"="1")');owned.append(name)
        if seed:
            for row in EXPECTED:sql(f'INSERT INTO `{name}` VALUES(%s,%s,%s,%s)',row)
        native=c.metadata({'name':name});obj=relational_object(connection['source_id'],native)
        snap=service.publish_metadata(UUID(connection['source_id']),connection['revision'],{'format_version':2,'connector_id':'starrocks','server_version':state['server_version'],'scope':['synthetic'],'completeness':'visible_only','objects':[obj]})
        b=h.sources._run(lambda repo:BindingRepository(repo).resolve(UUID(connection['source_id']),UUID(snap['id']),0))
        return name,b
    def pg(seed=False):
        f=h.fixture(h.pg18,['CREATE TABLE etl.data(id INTEGER NOT NULL PRIMARY KEY,label TEXT,amount NUMERIC(18,6),stamp TIMESTAMP(6))'],write=not seed)
        if seed:
            with h.pg18.connect(f['database']) as db:db.cursor().executemany('INSERT INTO etl.data VALUES(%s,%s,%s,%s)',EXPECTED)
        return f,f['bindings']['data']
    async def execute(name,left,right,read,upsert=False):
        start=monotonic();run=await h.run(graph(left,right,upsert),limits={'deadline_seconds':120,'disk_mb':256,'batch_rows':2})
        rid=UUID(run['id'])
        if run['state']!='SUCCEEDED':
            detail={'run':run}
            for method in ('events','nodes','targets'):detail[method]=await h.controller.db(method,rid)
            (private/'engine-failure.json').write_text(json.dumps(detail,indent=2));raise RuntimeError('ENGINE_'+run['state'])
        actual=list(read());assert sorted(actual,key=repr)==sorted(EXPECTED,key=repr),'EXACT_NATIVE_DESTINATION_VALUES'
        targets=await h.controller.db('targets',rid);plan=await h.controller.plan(rid)
        result['results'][name]={'status':'PASS','run_id':str(rid),'rows':len(actual),'exact_destination_values':True,'duration_seconds':round(monotonic()-start,3),'stage_kinds':[s['kind'] for s in plan['stages']],'target_outcomes':[{k:t[k] for k in ('state','rows_transferred','rows_committed','effects') if k in t} for t in targets]};save();print('PASS '+name+' exact native destination values',flush=True)
    try:
        await h.start();h.ca.write_bytes(h.ca.read_bytes()+Path(state['ca_file']).read_bytes());h.controller.policy[0]['ports'].extend([state['port'],state['load_port']])
        connection=service.create_connection({'connector_id':'starrocks','connector_config_version':1,'name':'Synthetic StarRocks cross '+uuid4().hex,'description':'Isolated synthetic native ETL','configuration':config,'authentication_method':'password','credentials':auth,'read_enabled':True});h.source_ids.append(UUID(connection['source_id']))
        c=StarRocksConnector(StarRocksConfig(**config),PasswordAuth(**auth),policy=policy,ca_file=state['ca_file'])
        _,left=fixture(seed=True);target,right=pg();await execute('starrocks_to_postgresql',left,right,lambda:h.rows(target,'SELECT id,label,amount,stamp FROM etl.data ORDER BY id'))
        _,left=pg(True);name,right=fixture();await execute('postgresql_to_starrocks',left,right,lambda:sql(f'SELECT id,label,amount,stamp FROM `{name}` ORDER BY id',fetch=True))
        name,right=fixture('PRIMARY');sql(f'INSERT INTO `{name}` (id,label) VALUES(1,%s)',('old',));await execute('postgresql_to_starrocks_full_row_upsert',left,right,lambda:sql(f'SELECT id,label,amount,stamp FROM `{name}` ORDER BY id',fetch=True),True)
        result['status']='PASS'
        if browser or preview or after:
            resources={'starrocks':{'id':connection['source_id'],'configuration':config,'credentials':auth,'name':'starrocks','dataset':name,'snapshot':right['snapshot_id'],'pipeline':str(h.pipeline_ids[-1])}}
            verifier=lambda:sql(f'SELECT id,label,amount,stamp FROM `{name}` ORDER BY id',fetch=True)
            refs={'postgresql':{'id':left['source_id'],'connector':'postgresql','dataset':'data','snapshot':left['snapshot_id']}}
            from preview import serve
            await h.controller.shutdown();h.controller=None
            if after:await after(h,resources,{'starrocks':verifier},profile='starrocks')
            else:await serve(h,resources,{'starrocks':verifier},preview=preview,profile='starrocks',reference_sources=refs)
    finally:
        if c:c.close()
        errors=[]
        for name in reversed(owned):
            try:sql(f'DROP TABLE `{name}`')
            except Exception:errors.append('own_starrocks_fixture')
        try:await h.close()
        except Exception:errors.append('engine_cleanup')
        result['cleanup']='PASS' if not errors else errors;save()
    assert result['status']=='PASS' and result['cleanup']=='PASS'
if __name__=='__main__':
    try:asyncio.run(main('--browser' in sys.argv,'--preview' in sys.argv))
    except Exception:
        (ROOT/'tests/v053/.private/starrocks-cross-error.txt').write_text(traceback.format_exc());print('STARROCKS_ENGINE_FAILED; private diagnostics retained');raise SystemExit(1)
