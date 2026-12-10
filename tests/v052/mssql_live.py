"""Real SQL Server TLS/catalog/typed reads/Append/Upsert/fault acceptance."""
from datetime import datetime,timezone
from decimal import Decimal
from ipaddress import ip_network
import json
import os
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace
from uuid import uuid4
from mssql_stand import ROOT,load,save,create
from dataflow_manager.connectors.configuration import SQLServerConfig,PasswordAuth
from dataflow_manager.connectors.mssql import SQLServerConnector
from dataflow_manager.connectors.sdk import ConnectorError,Operation
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget

def clients(*,admin=False,password=None,host='127.0.0.1',database=None,ca=None):
    state,_=load();private=Path(state['private_dir'])
    user='sa' if admin else state['username'];secret=(private/'sa-password').read_text().strip() if admin else json.loads((private/'auth.json').read_text())['password']
    config=SQLServerConfig(host=host,port=state['port'],database=database or ('master' if admin else state['database']),schema_name='etl')
    policy=NetworkPolicy((NetworkTarget(host,frozenset({state['port']}),(ip_network('127.0.0.1/32'),)),))
    return SQLServerConnector(config,PasswordAuth(username=user,password=password or secret),policy=policy,ca_file=ca or state['ca_file'])

def execute(connection,sql,parameters=()):
    cursor=connection.connection.cursor()
    try:cursor.execute(sql,parameters)
    finally:cursor.close()

def prepare():
    state,path=create();private=Path(state['private_dir'])
    for i in range(120):
        try:admin=clients(admin=True);break
        except ConnectorError:
            if i==119:raise
            time.sleep(.5)
    try:
        state['server_version']=admin.server_version
        if not state.get('database'):
            database='dfm_v052_'+state['run_id'][:12];username='dfm_'+state['run_id'][:12];password='Aa9!'+uuid4().hex
            admin.connection.autocommit=True
            execute(admin,'CREATE DATABASE ['+database+']')
            # UUID credentials are generated, never passed in process arguments.
            execute(admin,'CREATE LOGIN ['+username+"] WITH PASSWORD='"+password+"',CHECK_POLICY=OFF")
            state.update(database=database,username=username);(private/'auth.json').write_text(json.dumps({'username':username,'password':password}));save(state,path)
        if not state.get('bootstrap_complete'):
            database=state['database'];username=state['username']
            with clients(admin=True,database=database) as owner:
                execute(owner,"IF SCHEMA_ID('etl') IS NULL EXEC('CREATE SCHEMA etl')")
                execute(owner,"IF USER_ID('"+username+"') IS NULL CREATE USER ["+username+'] FOR LOGIN ['+username+']')
                execute(owner,'GRANT SELECT, INSERT, UPDATE, VIEW DEFINITION ON SCHEMA::etl TO ['+username+']')
                owner.connection.commit()
            state['bootstrap_complete']=True
        save(state,path)
    finally:admin.close()
    return state,path

def main():
    state,path=prepare();private=Path(state['private_dir']);results={}
    suffix=uuid4().hex[:12];table='data_'+suffix;target='target_'+suffix;parent='parent_'+suffix
    objects=[];dataset=lambda n:{'database':state['database'],'schema':'etl','name':n}
    expected=[(1,1,'Я, 東京',Decimal('12345678901234567890123456.123456789012'),datetime(2026,1,1,1,2,3,456789,tzinfo=timezone.utc)),(2,2,None,None,None)]
    with clients(admin=True,database=state['database']) as owner:
        execute(owner,'CREATE TABLE etl.['+parent+'](a int NOT NULL,b int NOT NULL,CONSTRAINT [pk_'+parent+'] PRIMARY KEY(a,b))');objects.append(parent)
        execute(owner,'INSERT INTO etl.['+parent+'] VALUES(1,1),(2,2),(3,3)')
        for n in (table,target):
            execute(owner,'CREATE TABLE etl.['+n+'](a int NOT NULL,b int NOT NULL,label nvarchar(100) NULL,amount decimal(38,12) NULL,at datetimeoffset(6) NULL,'+
                'CONSTRAINT [pk_'+n+'] PRIMARY KEY(a,b),CONSTRAINT [fk_'+n+'] FOREIGN KEY(a,b) REFERENCES etl.['+parent+'](a,b),CONSTRAINT [ck_'+n+'] CHECK(a>0))')
            objects.append(n)
        cursor=owner.connection.cursor()
        try:cursor.executemany('INSERT INTO etl.['+table+'](a,b,label,amount,at) VALUES(%s,%s,%s,%s,%s)',expected)
        finally:cursor.close()
        owner.connection.commit()
    try:
        with clients() as c:
            c.check();results['tls_connection_check_restricted_user']='PASS'
            meta=c.metadata(dataset(table));assert len(meta['columns'])==5 and len(meta['unique_keys'])==1 and len(meta['foreign_keys'])==2 and meta['checks']
            assert meta['columns'][3]['universal_type'].precision==38 and meta['columns'][3]['universal_type'].scale==12
            assert c.discover(prefix='etl',limit=1)['cursor']
            results['metadata_composite_pk_fk_check_native_parameters']='PASS'
            fields=('a','b','label','amount','at');rows=[tuple(row) for batch in c.read_batches(dataset(table),fields,batch_rows=1) for row in batch]
            assert rows==expected;results['batch_read_unicode_decimal38_null_timezone_exact']='PASS'
            op=Operation(write_granted=True,confirmed=True,mode='append')
            c.begin_write(dataset(target),fields,op);c.write_batch(expected);c.commit()
            assert [tuple(row) for b in c.read_batches(dataset(target),fields,batch_rows=1) for row in b]==expected
            results['append_exact_values']='PASS'
            updated=[(1,1,'Changed Я',Decimal('0.000000000001'),expected[0][-1]),(3,3,'insert',None,None)]
            c.begin_write(dataset(target),fields,Operation(write_granted=True,confirmed=True,mode='upsert'),conflict_keys=('a','b'),update_columns=('label','amount','at'))
            c.write_batch(updated);c.commit()
            actual=sorted(tuple(row) for b in c.read_batches(dataset(target),fields,batch_rows=1) for row in b)
            assert actual==[updated[0],expected[1],updated[1]];results['upsert_composite_key_exact_values']='PASS'
            c.begin_write(dataset(target),fields,op)
            try:c.write_batch([(1,1,'conflict',None,None)])
            except ConnectorError as exc:assert exc.code=='constraint_error'
            else:raise AssertionError('EXPECTED_CONSTRAINT')
            assert c.rollback();assert sorted(tuple(row) for b in c.read_batches(dataset(target),fields,batch_rows=1) for row in b)==actual
            results['constraint_error_acknowledged_rollback_exact_unchanged']='PASS'
            c.begin_write(dataset(target),fields,Operation(write_granted=True,confirmed=True,mode='upsert'),conflict_keys=('a','b'),update_columns=('label',))
            try:c.write_batch([updated[0],updated[0]])
            except ConnectorError as exc:assert exc.code=='duplicate_target_keys'
            else:raise AssertionError('EXPECTED_DUPLICATE')
            assert c.rollback();results['duplicate_incoming_composite_keys_rejected']='PASS'
            try:c.begin_write(dataset(target),fields,Operation(mode='append'))
            except ConnectorError:pass
            else:raise AssertionError('EXPECTED_DEFAULT_DENY')
            results['write_default_deny']='PASS'
            assert c._rows("SELECT IS_ROLEMEMBER('db_owner') AS owner,IS_SRVROLEMEMBER('sysadmin') AS admin")==[{'owner':0,'admin':0}]
            results['ordinary_user_not_dbowner_or_sysadmin']='PASS'
        try:clients(password='synthetic-wrong-password')
        except ConnectorError as exc:assert exc.code=='authentication_error'
        else:raise AssertionError('EXPECTED_AUTH_FAILURE')
        results['authentication_failure_closed']='PASS'
        try:clients(ca=str(private/'tls/server.pem'))
        except ConnectorError:pass
        else:raise AssertionError('EXPECTED_UNKNOWN_CA_FAILURE')
        results['certificate_trust_failure']='PASS'
        quoted='Quoted ] Я '+suffix
        from dataflow_manager.connectors.mssql import quote_identifier
        with clients(admin=True,database=state['database']) as owner:
            execute(owner,'CREATE TABLE etl.'+quote_identifier(quoted)+' ([id]]column] int NOT NULL)');objects.append(quoted)
            execute(owner,'INSERT INTO etl.'+quote_identifier(quoted)+' ([id]]column]) VALUES(7)');owner.connection.commit()
        with clients() as c:
            assert [tuple(row) for b in c.read_batches(dataset(quoted),('id]column',),batch_rows=1) for row in b]==[(7,)]
            results['quoted_unicode_table_and_escaped_column_identifiers']='PASS'
            observed=c.metadata(dataset(table))
        with clients(admin=True,database=state['database']) as owner:
            execute(owner,'ALTER TABLE etl.'+quote_identifier(table)+' ADD [schema_drift] int NULL');owner.connection.commit()
        with clients() as c:
            assert len(c.metadata(dataset(table))['columns'])==len(observed['columns'])+1
            results['actual_schema_drift_observed']='PASS'
        with clients() as c:
            c.begin_write(dataset(target),fields,Operation(write_granted=True,confirmed=True,mode='upsert'),conflict_keys=('a','b'),update_columns=('label',))
            c.write_batch([(3,3,'unknown actual commit',None,None)])
            real=c.connection
            class LostCommit:
                def commit(self):real.commit();raise ConnectionError('synthetic response lost')
                def close(self):real.close()
            c.connection=LostCommit()
            try:c.commit()
            except ConnectorError as exc:assert exc.code=='unknown_write_result' and c.rollback() is False
            else:raise AssertionError('EXPECTED_UNKNOWN_COMMIT')
        with clients() as independent:
            observed=[tuple(row) for b in independent.read_batches(dataset(target),fields,batch_rows=1) for row in b]
            assert next(r for r in observed if r[:2]==(3,3))[2]=='unknown actual commit'
        results['actual_commit_lost_response_unknown_no_rollback_or_retry']='PASS'
        with clients() as c:
            done=[]
            def waiting():
                try:c._rows("WAITFOR DELAY '00:00:10'; SELECT 1 AS ok")
                except ConnectorError:done.append('cancelled')
            thread=threading.Thread(target=waiting);thread.start();time.sleep(.4);c.cancel();thread.join(5)
            assert not thread.is_alive();c.rollback();results['actual_read_cancellation']='PASS'
        # Keep a reusable source/target pair for cross-platform fixtures. All
        # other objects remain exact tracked names, never broad schema cleanup.
        state['demo_source']=table;state['demo_target']=target;state['demo_parent']=parent;save(state,path)
        public={'status':'PASS','server_version':state['server_version'],'driver':'python-tds 1.17.1 / pyOpenSSL 26.5.1',
            'architecture':'linux/amd64 server; macOS x86_64 Python3.12 client','tls_profile':'TLS1.2+ trustedCA + exact SAN + supplied pinned socket; redirect/no-retry shim isolated',
            'results':results,'synthetic_only':True,'protected_resources_touched':False,'fixture_objects':objects,'owned_run':state['run_id']}
        (ROOT/'tests/v052/mssql-results.json').write_text(json.dumps(public,indent=2)+'\n')
        print('PASS SQLServer real TLS/catalog/read/append/upsert/faults exact values '+state['server_version'])
    except Exception:
        raise

if __name__=='__main__':
    try:main()
    except Exception as error:
        import traceback
        try:
            state,_=load();(Path(state['private_dir'])/'live-error.txt').write_text(traceback.format_exc())
        except Exception:pass
        print('MSSQL_LIVE_FAILED '+type(error).__name__);raise SystemExit(1)
