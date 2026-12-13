"""Real, own StarRocks 4.0.18 SQL/TLS and Stream Load verification.

Lost acknowledgements are injected only after a real successful server request;
no mock server or mocked rows count as integration evidence. Public output has
counts/digests only. Fixtures are UUID-owned and removed by exact name.
"""
import hashlib,json,sys,time,traceback,threading,resource
from dataclasses import replace
from datetime import date,datetime
from decimal import Decimal
from ipaddress import ip_network
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(Path(__file__).parent))
from starrocks_stand import load,owned,connect
from dataflow_manager.connectors.configuration import StarRocksConfig,PasswordAuth
from dataflow_manager.connectors.starrocks import StarRocksConnector
from dataflow_manager.connectors.sdk import Operation,ConnectorError
from dataflow_manager.connectors.registry import registry
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget
FIELDS=('id','part','label','amount','day','stamp')
APPEND=Operation(mode='append',write_granted=True,confirmed=True,privileges=frozenset({'insert'}),load_method='stream_load')
UPSERT=replace(APPEND,mode='upsert')


def main():
    state,_=load();assert owned(state)['State']['Running']
    result={'status':'NOT VERIFIED','server_version':state['server_version'],'run_id':state['run_id'],'synthetic_only':True,'protected_resources_touched':False,'checks':{},'cleanup':{}}
    import importlib.metadata
    result['driver']={'name':'PyMySQL','version':importlib.metadata.version('pymysql')}
    policy=NetworkPolicy((NetworkTarget('127.0.0.1',frozenset({state['port'],state['load_port']}),(ip_network('127.0.0.1/32'),)),))
    config=StarRocksConfig(host='127.0.0.1',port=state['port'],database='synthetic',load_host='127.0.0.1',load_port=state['load_port'])
    auth=PasswordAuth.model_validate_json((Path(state['private_dir'])/'auth.json').read_text())
    def client():return StarRocksConnector(config,auth,policy=policy,ca_file=state['ca_file'])
    original=registry._items['starrocks'];registry._items['starrocks']=replace(original,status='available',supported_versions=(state['server_version'],))
    prefix='r053_'+uuid4().hex[:16];created=[]
    journal=Path(state['private_dir'])/'live-fixtures.json'
    def sql(statement,args=None,fetch=False):
        with connect(state,role='admin') as db:
            with db.cursor() as c:
                c.execute(statement,args)
                return c.fetchall() if fetch else None
    def create(suffix,model='DUPLICATE'):
        name=prefix+'_'+suffix
        ag=' REPLACE' if model=='AGGREGATE' else ''
        sql(f'CREATE TABLE `{name}` (id INT NOT NULL,part INT NOT NULL,label VARCHAR(100){ag} NULL,amount DECIMAL(38,12){ag} NULL,day DATE{ag} NULL,stamp DATETIME{ag} NULL) {model} KEY(id,part) DISTRIBUTED BY HASH(id) BUCKETS 1 PROPERTIES("replication_num"="1")')
        created.append(name);journal.write_text(json.dumps(created));return {'name':name,'database':'synthetic'}
    def exact(ds,expected):
        actual=sql('SELECT '+','.join('`'+f+'`' for f in FIELDS)+f' FROM `{ds["name"]}` ORDER BY id,part',fetch=True)
        assert list(actual)==sorted(expected,key=lambda row:(row[0],row[1])), 'INDEPENDENT_VALUES_DIFFER'
    def mark(name):result['checks'][name]='PASS';print('PASS '+name,flush=True)
    def denied(call,codes):
        try:call()
        except ConnectorError as error:assert error.code in codes,error.code
        else:raise AssertionError('EXPECTED_REJECTION')
    rows=[(1,1,'Привет 世界 "\\N"',Decimal('12345678901234567890123456.123456789012'),date(2026,1,2),datetime(2026,1,2,3,4,5,123456)),(2,1,'',Decimal('-0.000000000001'),date(2000,2,29),datetime(2000,2,29,0,0,0,1)),(3,2,None,None,None,None)]
    try:
        dup=create('dup');pk=create('pk','PRIMARY');unique=create('unique','UNIQUE');aggregate=create('aggregate','AGGREGATE')
        bad=PasswordAuth(username=auth.username,password='synthetic-wrong-password')
        denied(lambda:StarRocksConnector(config,bad,policy=policy,ca_file=state['ca_file']),{'authentication_error'})
        mark('native_wrong_password_safe_error')
        with client() as c:
            c.check();assert c.server_version==state['server_version'];mark('native_connection_check_sql_tls_and_https')
            metadata=[c.metadata(ds) for ds in (dup,pk,unique,aggregate)]
            assert [m['native_metadata']['table_model'] for m in metadata]==['DUP_KEYS','PRIMARY_KEYS','UNIQUE_KEYS','AGG_KEYS']
            assert metadata[0]['engine']=='OLAP';assert metadata[0]['columns'][-1]['universal_type'].precision==6
            mark('native_four_table_models_metadata')
            events=[]
            effect=c.write_batches(dup,FIELDS,[rows],APPEND,on_load=lambda *e:events.append(e))
            assert effect.acknowledged_rows==len(rows) and not effect.unknown and len(events)==2
            assert effect.loads[0].publication_status=='PUBLISHED';exact(dup,rows);mark('native_csv_append_exact_unicode_decimal_null_temporal')
            batches=list(c.read_batches(dup,FIELDS,batch_rows=2));assert all(len(b)<=2 for b in batches)
            assert sorted([tuple(row) for batch in batches for row in batch],key=lambda row:(row[0],row[1]))==rows
            mark('native_bounded_typed_read')
            denied(lambda:c.write_batches(dup,FIELDS,[[(10,1,'\\N',None,None,None)]],APPEND),{'unsupported_type','unsupported_operation','type_conversion_error'})
            mark('native_csv_literal_null_sentinel_rejected')
            answer=c._http('PUT','/api/synthetic/'+dup['name']+'/_stream_load',body=b'not-an-integer\t1\tvalue\t1\t2026-01-01\t2026-01-01 00:00:00\n',headers={'label':'dfm_'+uuid4().hex+'_0','format':'csv','columns':','.join(FIELDS),'strict_mode':'true','max_filter_ratio':'0','column_separator':'\\t','row_delimiter':'\\n','enclose':'"'})
            assert answer['Status']=='Fail' and answer['NumberFilteredRows']==1 and answer['NumberLoadedRows']==0
            exact(dup,rows);mark('native_strict_load_rejection_has_no_published_effect')
            sql(f'INSERT INTO `{pk["name"]}` (id,part,label) VALUES (%s,%s,%s)',(1,1,'old'))
            effect=c.write_batches(pk,FIELDS,[rows],UPSERT,conflict_keys=('id','part'),update_columns=FIELDS[2:])
            assert effect.acknowledged_rows==len(rows) and not effect.unknown;exact(pk,rows);mark('native_primary_full_row_composite_upsert')
            for ds in (unique,aggregate):
                for op in (APPEND,UPSERT):denied(lambda:c.write_batches(ds,FIELDS,[rows],op,conflict_keys=('id','part')),{'unsupported_operation'})
            denied(lambda:c.write_batches(pk,FIELDS,[rows],APPEND),{'unsupported_operation'})
            denied(lambda:c.write_batches(dup,FIELDS,[rows],UPSERT,conflict_keys=('id','part')),{'unsupported_operation'})
            denied(lambda:c.write_batches(dup,FIELDS,[rows],replace(APPEND,write_granted=False)),{'write_forbidden'})
            denied(lambda:c.write_batches(pk,FIELDS,[rows+rows],UPSERT,conflict_keys=('id','part')),{'duplicate_target_keys'})
            mark('native_model_operation_grant_and_duplicate_key_enforcement')
            denied(lambda:c._query('CREATE TABLE synthetic.`r053_denied` (id INT)'),{'connection_error','query_error','permission_denied','authentication_error'})
            denied(lambda:c.write_batches(dup,FIELDS,[[(20,1,'x'*1048577,None,None,None)]],APPEND),{'resource_limit','type_conversion_error'})
            mark('native_restricted_ddl_and_oversized_cell_denied')
        with client() as c:
            outcome=[]
            def slow():
                try:c._query('SELECT SLEEP(20)');outcome.append('completed')
                except ConnectorError as error:outcome.append(error.code)
            thread=threading.Thread(target=slow);thread.start();time.sleep(.4);start_cancel=time.monotonic();c.cancel();thread.join(5)
            assert not thread.is_alive() and outcome and outcome[0]!='completed' and time.monotonic()-start_cancel<5
            mark('native_inflight_query_cancellation')
        # Actual accepted load followed by a deliberately lost acknowledgement.
        unknown=create('unknown');partial=create('partial')
        for ds,lose_at in ((unknown,1),(partial,2)):
            with client() as c:
                original_http=c._http;calls=[0]
                def lost(method,path,**kwargs):
                    answer=original_http(method,path,**kwargs)
                    if method=='PUT':
                        calls[0]+=1
                        if calls[0]==lose_at:raise ConnectorError('connection_error')
                    return answer
                c._http=lost
                incoming=[rows] if lose_at==1 else [rows[:1],rows[1:]]
                effect=c.write_batches(ds,FIELDS,incoming,APPEND)
                assert effect.unknown and calls[0]==lose_at and effect.acknowledged_rows==(0 if lose_at==1 else 1)
                assert effect.partial==(lose_at==2);exact(ds,rows)
                mark('native_lost_ack_no_retry_'+('partial' if lose_at==2 else 'in_doubt'))
        cancelled=create('cancelled')
        with client() as c:
            def cancel_after(record,*_):
                if record.publication_status=='PUBLISHED':c._cancelled.set()
            denied(lambda:c.write_batches(cancelled,FIELDS,[rows[:1],rows[1:]],APPEND,on_load=cancel_after),{'cancelled'})
            exact(cancelled,rows[:1]);mark('native_cancel_between_batches_preserves_published_effect')
        drift=create('drift')
        with client() as c:
            def changed():
                sql(f'ALTER TABLE `{drift["name"]}` ADD COLUMN extra INT NULL');yield rows
            denied(lambda:c.write_batches(drift,FIELDS,changed(),APPEND),{'schema_drift'})
            assert sql(f'SELECT id FROM `{drift["name"]}`',fetch=True)==();mark('native_schema_drift_before_load_no_effect')
        benchmark=create('benchmark');start=time.monotonic()
        def expected(i):return (i,i%17,'row-'+str(i)+' Ž中',Decimal(i).scaleb(-6).quantize(Decimal('0.000000000001')),date(2026,1,1),datetime(2026,1,1,0,0,0,i%1000000))
        def chunks():
            for first in range(1,10006,2000):yield [expected(i) for i in range(first,min(first+2000,10006))]
        with client() as c:
            effect=c.write_batches(benchmark,FIELDS,chunks(),APPEND)
            assert effect.acknowledged_rows==10005 and not effect.unknown and len(effect.loads)==6
        def digest(items):
            h=hashlib.sha256()
            for item in items:
                canonical=[format(v,'f') if isinstance(v,Decimal) else v.isoformat() if isinstance(v,(date,datetime)) else v for v in item]
                h.update(json.dumps(canonical,ensure_ascii=False,separators=(',',':')).encode());h.update(b'\n')
            return h.hexdigest()
        with connect(state,role='admin') as db:
            import pymysql
            with db.cursor(pymysql.cursors.SSCursor) as cursor:
                cursor.execute('SELECT '+','.join('`'+f+'`' for f in FIELDS)+f' FROM `{benchmark["name"]}` ORDER BY id,part')
                actual_digest=digest(iter(cursor.fetchone,None))
        expected_digest=digest(expected(i) for i in range(1,10006));assert actual_digest==expected_digest
        result['benchmark']={'rows':10005,'batches':6,'batch_rows_max':2000,'duration_seconds':round(time.monotonic()-start,3),'independent_expected_digest':expected_digest,'actual_digest':actual_digest,'memory_limit_gib':4,'cpu_limit':2}
        from starrocks_stand import docker
        stats=json.loads(docker('stats','--no-stream','--format','{{json .}}',state['container_id']))
        result['benchmark']['measured_server_memory']=stats['MemUsage'];result['benchmark']['measured_server_cpu']=stats['CPUPerc']
        result['benchmark']['measured_client_peak_rss_bytes']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        result['benchmark']['client_rss_platform']=sys.platform
        mark('native_10005_row_six_batch_exact_streaming_digest');result['status']='PASS'
    finally:
        registry._items['starrocks']=original
        for name in reversed(created):
            try:sql(f'DROP TABLE `{name}`');result['cleanup'][name]='removed_own_fixture'
            except Exception:result['cleanup'][name]='failed'
        result['scope']='Native 4.0.18 exact-value synthetic integration; lost ACK injected after real publication; cancellation between batches, not rollback of accepted loads'
        (ROOT/'tests/v053/starrocks-results.json').write_text(json.dumps(result,indent=2)+'\n')
    assert all(v=='removed_own_fixture' for v in result['cleanup'].values())
if __name__=='__main__':
    try:main()
    except Exception:
        (ROOT/'tests/v053/.private/starrocks-live-error.txt').write_text(traceback.format_exc())
        print('STARROCKS_NATIVE_FAILED; private diagnostics retained');raise SystemExit(1)
