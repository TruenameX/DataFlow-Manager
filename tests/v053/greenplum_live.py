"""Real Greenplum TLS/SCRAM/catalog/COPY/native transaction conformance."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import date,datetime,timezone
from decimal import Decimal
from hashlib import sha256
from ipaddress import ip_network
import json,os,resource,sys,threading,time
from pathlib import Path
from uuid import uuid4
import psycopg
from psycopg import sql
ROOT=Path(__file__).resolve().parents[2]
from greenplum_stand import load,docker
from dataflow_manager.connectors.greenplum import GreenplumConnector,quote_identifier,MAX_CELL
from dataflow_manager.connectors.configuration import GreenplumConfig,PasswordAuth
from dataflow_manager.connectors.registry import registry
from dataflow_manager.connectors.sdk import Operation,ConnectorError
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget


def policy(port,host='127.0.0.1'):
    return NetworkPolicy((NetworkTarget(host,frozenset({port}),(ip_network('127.0.0.1/32'),)),))


@contextmanager
def client(role='app',*,host='127.0.0.1',auth=None,ca=None,network=None):
    s,_=load();private=Path(s['private_dir'])
    auth=auth or PasswordAuth.model_validate_json((private/('admin-auth.json' if role=='admin' else 'auth.json')).read_text())
    c=GreenplumConnector(GreenplumConfig(host=host,port=s['port'],database='synthetic',schema_name='etl'),auth,
        policy=network or policy(s['port'],host),ca_file=ca or s['ca_file'])
    try:yield c
    finally:c.close()


def execute(c,query,params=None):
    with c.connection.cursor() as cursor:
        cursor.execute(query,params,prepare=False)
        return cursor.fetchall() if cursor.description else []


def operation(mode='append'):
    return Operation(system_version='7.1.0',dataset_kind='table',mode=mode,write_granted=True,confirmed=True,
        privileges=frozenset({'insert','update'}))


def expect_code(callback,codes):
    try:callback()
    except ConnectorError as e:
        assert e.code in codes,(e.code,codes);return e.code
    raise AssertionError('EXPECTED_CLOSED_ERROR')


def main():
    state,_=load();private=Path(state['private_dir']);suffix=uuid4().hex[:12];objects=[];results={};out={'status':'RUNNING','connector':'greenplum','server_version':state['server_version'],
        'driver':'psycopg '+psycopg.__version__,'native_server_version':state['native_server_version'],
        'tls_protocol':state['tls_protocol'],'segments':state['segments'],'architecture':state['architecture'],
        'protected_resources_touched':False,'synthetic_only':True,'record_rows_persisted_in_evidence':False,'results':results}
    # Native server proof precedes exposing a production verified profile. Only
    # this test process receives this trusted descriptor; no UI/config overrides.
    previous=registry._items['greenplum'];registry._items['greenplum']=replace(previous,status='available',supported_versions=('7.1.0',))
    def passed(name):results[name]='PASS';print('PASS Greenplum '+name,flush=True)
    def name(prefix):return prefix+'_'+suffix
    def table(prefix,ddl):
        n=name(prefix)
        with client('admin') as a:execute(a,'CREATE TABLE etl.'+quote_identifier(n)+ddl);a.connection.commit()
        objects.append(('TABLE',n));return n
    def read(n,fields):
        with client() as c:return [tuple(r) for b in c.read_batches({'name':n},fields,batch_rows=2) for r in b]
    try:
        with client() as c:
            c.check();assert execute(c,"SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user")==[(False,False,False)]
        passed('tls_scram_connection_check_limited_user')
        wrong=PasswordAuth(username='synthetic',password=uuid4().hex)
        expect_code(lambda:client(auth=wrong).__enter__(),{'authentication_error'});passed('authentication_failure_closed')
        expect_code(lambda:client(network=policy(state['port']+1)).__enter__(),{'network_policy_denied'});passed('network_policy_wrong_port_denied')
        # Originalhostname verification with an approved numeric pinned address.
        from unittest.mock import patch
        import socket
        actual=socket.getaddrinfo
        def resolve(host,port,*a,**kw):return actual('127.0.0.1' if host=='wrong.test' else host,port,*a,**kw)
        with patch('socket.getaddrinfo',resolve):expect_code(lambda:client(host='wrong.test').__enter__(),{'tls_error'})
        passed('pinned_address_original_hostname_mismatch_rejected')
        heap=table('heap','(id BIGINT NOT NULL,tenant INTEGER NOT NULL,label TEXT,amount NUMERIC(38,12),stamp TIMESTAMP(6),aware TIMESTAMPTZ(6),raw BYTEA,truth BOOLEAN,day DATE,PRIMARY KEY(id,tenant),CHECK(id>0)) DISTRIBUTED BY(id)')
        row=table('aorow','(id BIGINT,label TEXT) USING ao_row WITH (compresstype=zlib,compresslevel=5) DISTRIBUTED RANDOMLY')
        col=table('aocol','(id BIGINT,label TEXT) USING ao_column WITH (compresstype=zlib,compresslevel=5) DISTRIBUTED BY(id)')
        rep=table('replicated','(id BIGINT,label TEXT) DISTRIBUTED REPLICATED')
        part=table('partitioned',"(id BIGINT,day DATE,label TEXT) DISTRIBUTED BY(id) PARTITION BY RANGE(day) (START (DATE '2026-01-01') END (DATE '2026-04-01') EVERY (INTERVAL '1 month'))")
        child=table('child','(id BIGINT,tenant INTEGER,CONSTRAINT fk_'+suffix+' FOREIGN KEY(id,tenant) REFERENCES etl.'+quote_identifier(heap)+'(id,tenant)) DISTRIBUTED BY(id)')
        with client('admin') as a:
            execute(a,'CREATE SEQUENCE etl.'+quote_identifier(name('seq'))+' START 17 INCREMENT 3');objects.append(('SEQUENCE',name('seq')))
            execute(a,'CREATE VIEW etl.'+quote_identifier(name('view'))+' AS SELECT id,label FROM etl.'+quote_identifier(heap));objects.append(('VIEW',name('view')))
            execute(a,"COMMENT ON TABLE etl."+quote_identifier(heap)+" IS 'Synthetic Greenplum native metadata'");a.connection.commit()
        with client() as c:
            meta=c.metadata({'name':heap});assert meta['engine']=='heap'
            assert meta['native_metadata']['distribution']['keys']==['id'] and meta['unique_keys'][0]['columns']==['id','tenant']
            assert meta['columns'][3]['universal_type'].precision==38 and meta['columns'][3]['universal_type'].scale==12
            assert any(s['start']=='17' and s['increment']=='3' for s in meta['native_metadata']['sequences'])
            assert c.metadata({'name':row})['engine']=='ao_row' and c.metadata({'name':col})['engine']=='ao_column'
            assert c.metadata({'name':rep})['native_metadata']['distribution']['policytype']=='r'
            assert c.metadata({'name':row})['native_metadata']['distribution']['keys']==[]
            assert len(c.metadata({'name':part})['native_metadata']['partitions'])==3
            fk=c.metadata({'name':child})['foreign_keys'];assert fk and fk[0]['columns']==['id','tenant'] and fk[0]['enforced'] is False
            first=c.discover(prefix='heap_'+suffix,limit=1);assert first['items'][0]['name']==heap and first['cursor'] is None
        passed('native_metadata_distribution_heap_ao_compression_partitions_replicated_random_fk_not_enforced_sequences')
        fields=('id','tenant','label','amount','stamp','aware','raw','truth','day')
        stamp=datetime(2026,1,1,1,2,3,456789);aware=stamp.replace(tzinfo=timezone.utc)
        expected=[(1,10,'Привет 世界',Decimal('12345678901234567890123456.123456789012'),stamp,aware,b'\x00\xff',True,date(2026,1,1)),(2,20,None,None,None,None,None,None,None)]
        with client() as c:c.begin_write({'name':heap},fields,operation());assert c.write_batch(expected)==2;c.commit()
        assert sorted(read(heap,fields))==expected
        with client('admin') as a:assert execute(a,'SELECT '+','.join(map(quote_identifier,fields))+' FROM etl.'+quote_identifier(heap)+' ORDER BY id')==expected
        passed('copy_append_exact_decimal38_unicode_null_binary_temporal')
        for n in (row,col,rep,part):
            f=('id','day','label') if n==part else ('id','label');v=(1,date(2026,1,1),'native') if n==part else (1,'native')
            with client() as c:c.begin_write({'name':n},f,operation());assert c.write_batch([v])==1;c.commit()
            assert read(n,f)==[v]
        passed('copy_append_ao_row_ao_column_replicated_partitioned')
        with client() as c:
            c.begin_write({'name':heap},fields,operation('upsert'),conflict_keys=('id','tenant'),update_columns=('label','amount'))
            assert c.write_batch([(1,10,'updated',Decimal('2.000000000001'),stamp,aware,b'\x00\xff',True,date(2026,1,1)),(3,30,'inserted',None,None,None,None,None,None)])==2;c.commit()
        expected=[(1,10,'updated',Decimal('2.000000000001'),stamp,aware,b'\x00\xff',True,date(2026,1,1)),expected[1],(3,30,'inserted',None,None,None,None,None,None)]
        assert sorted(read(heap,fields))==expected;passed('composite_heap_upsert_exact_update_insert')
        with client() as c:
            expect_code(lambda:c.begin_write({'name':row},('id','label'),operation('upsert'),conflict_keys=('id',)),{'unsupported_operation'})
            expect_code(lambda:c.begin_write({'name':heap},fields,Operation(mode='append')),{'write_forbidden'})
        passed('unsupported_ao_upsert_and_default_deny_rejected')
        with client() as c:
            c.begin_write({'name':heap},fields,operation());expect_code(lambda:c.write_batch([(0,40,None,None,None,None,None,None,None)]),{'constraint_error'});assert c.rollback()
        assert sorted(read(heap,fields))==expected;passed('copy_constraint_error_full_rollback_exact_unchanged')
        with client() as c:
            c.begin_write({'name':heap},fields,operation('upsert'),conflict_keys=('id','tenant'),update_columns=('label',))
            c.write_batch([(4,40,'first',None,None,None,None,None,None)])
            expect_code(lambda:c.write_batch([(4,40,'duplicate',None,None,None,None,None,None)]),{'duplicate_target_keys'});assert c.rollback()
        assert sorted(read(heap,fields))==expected;passed('duplicate_incoming_keys_across_batches_full_rollback')
        with client() as c:
            c.begin_write({'name':heap},fields,operation());expect_code(lambda:c.write_batch([(5,50,None,Decimal('1.0000000000001'),None,None,None,None,None)]),{'conversion_error'});assert c.rollback()
        passed('decimal_narrowing_rejected_without_effect')
        quoted='Quoted " Я '+suffix
        with client('admin') as a:execute(a,'CREATE TABLE etl.'+quote_identifier(quoted)+'("a%id" INTEGER,label TEXT) DISTRIBUTED RANDOMLY');a.connection.commit();objects.append(('TABLE',quoted))
        with client() as c:c.begin_write({'name':quoted},('a%id','label'),operation());c.write_batch([(1,'Я')]);c.commit()
        assert read(quoted,('a%id','label'))==[(1,'Я')];passed('quoted_unicode_identifiers_and_percent')
        with client() as c:before=c.metadata({'name':row})
        with client('admin') as a:execute(a,'ALTER TABLE etl.'+quote_identifier(row)+' ADD COLUMN drift INTEGER');a.connection.commit()
        with client() as c:assert c.metadata({'name':row})!=before
        passed('actual_schema_drift_observed')
        with client() as c:
            c.begin_write({'name':heap},fields,operation('upsert'),conflict_keys=('id','tenant'),update_columns=('label',))
            with client() as other:expect_code(lambda:other.begin_write({'name':heap},fields,operation('upsert'),conflict_keys=('id','tenant'),update_columns=('label',)),{'deadlock'});assert other.rollback()
            assert c.rollback()
        passed('concurrent_writer_lock_failure_no_retry')
        # Real commit happens; only the response boundary is fault-injected.
        with client() as c:
            c.begin_write({'name':rep},('id','label'),operation());c.write_batch([(99,'commit-ack-lost')]);native=c.connection
            class LostAck:
                def __getattr__(self,n):return getattr(native,n)
                def commit(self):native.commit();raise OSError('synthetic acknowledgement loss')
            c.connection=LostAck();expect_code(c.commit,{'unknown_write_result'});assert c.rollback() is False
        assert (99,'commit-ack-lost') in read(rep,('id','label'));passed('actual_commit_lost_ack_unknown_no_retry_no_false_rollback')
        # Cancellation interrupts an actual native long-running coordinator query.
        with client() as c:
            errors=[];event=threading.Event()
            def blocked():
                event.set()
                try:c._query('SELECT pg_sleep(30) AS wait',limit=1)
                except ConnectorError as e:errors.append(e.code)
            t=threading.Thread(target=blocked);t.start();assert event.wait(2);time.sleep(.4);c.cancel();t.join(5)
            assert not t.is_alive() and errors==['cancelled'] and c.rollback()
        passed('native_query_cancellation_and_acknowledged_rollback')
        large=table('load','(id INTEGER NOT NULL PRIMARY KEY,label TEXT,amount NUMERIC(18,6)) DISTRIBUTED BY(id)')
        count=10005;began=time.monotonic();digest=sha256();batches=0
        with client() as c:
            c.begin_write({'name':large},('id','label','amount'),operation())
            for start in range(0,count,2000):
                rows=[(i,'row-'+str(i)+' Я',Decimal(i).scaleb(-6)) for i in range(start,min(start+2000,count))]
                for r in rows:digest.update(repr(r).encode())
                assert c.write_batch(rows)==len(rows);batches+=1
            c.commit()
        actual=sha256();observed=0
        with client('admin') as a:
            with a.connection.cursor(name='independent_verify') as c:
                c.execute('SELECT id,label,amount FROM etl.'+quote_identifier(large)+' ORDER BY id')
                while True:
                    rows=c.fetchmany(1000)
                    if not rows:break
                    for r in rows:actual.update(repr(r).encode());observed+=1
        assert actual.digest()==digest.digest() and observed==count
        out['resource_test']={'rows':count,'batches':batches,'batch_rows_max':2000,'duration_seconds':round(time.monotonic()-began,3),
            'client_max_rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'container_memory_limit_bytes':3*1024**3,
            'independent_exact_value_sha256':actual.hexdigest(),'bulk_method':'COPY FROM STDIN, one native transaction; no external tables/gpfdist'}
        passed('bounded_multi_batch_copy_10005_exact_independent_values')
        out['status']='PASS'
    finally:
        for kind,n in reversed(objects):
            with client('admin') as a:execute(a,'DROP '+kind+' etl.'+quote_identifier(n)+' CASCADE');a.connection.commit()
        registry._items['greenplum']=previous;out['owned_fixture_cleanup']='PASS';out['owned_run']=state['run_id']
        (ROOT/'tests/v053/greenplum-results.json').write_text(json.dumps(out,indent=2)+'\n')
    print('PASS Greenplum full native profile; own UUID fixtures removed',flush=True)


if __name__=='__main__':
    try:main()
    except BaseException:
        import traceback
        s,_=load();(Path(s['private_dir'])/'live-error.txt').write_text(traceback.format_exc());print('GREENPLUM_LIVE_FAILED');raise SystemExit(1)
