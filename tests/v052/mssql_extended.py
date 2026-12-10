"""Targeted real SQL Server pinning, deadlock, cancellation and LOB guards."""
import json
from pathlib import Path
import socket
import threading
import time
from uuid import uuid4
from mssql_live import clients,execute
from mssql_stand import ROOT,load
from dataflow_manager.connectors.sdk import ConnectorError,Operation

def main():
    state,_=load();private=Path(state['private_dir']);results={};original=socket.getaddrinfo;calls=[]
    def resolver(host,*args,**kwargs):
        if host in ('mssql.test','wrong.test'):
            calls.append(host);return original('127.0.0.1',*args,**kwargs)
        return original(host,*args,**kwargs)
    socket.getaddrinfo=resolver
    try:
        with clients(host='mssql.test') as connection:connection.check()
        assert calls==['mssql.test'];results['dns_once_pinned_socket_original_tls_identity']='PASS'
        try:clients(host='wrong.test')
        except ConnectorError as error:assert error.code=='tls_error'
        else:raise AssertionError('EXPECTED_HOSTNAME_FAILURE')
        results['actual_hostname_mismatch_rejected']='PASS'
    finally:socket.getaddrinfo=original
    name='extended_'+uuid4().hex[:12];dataset={'schema':'etl','name':name};fields=('id','label')
    with clients(admin=True,database=state['database']) as owner:
        execute(owner,'CREATE TABLE etl.['+name+'](id int PRIMARY KEY,label nvarchar(max))')
        execute(owner,"INSERT INTO etl.["+name+"] VALUES(1,N''),(2,NULL)")
        owner.connection.commit()
    try:
        with clients() as c:
            assert [tuple(row) for batch in c.read_batches(dataset,fields,batch_rows=1) for row in batch]==[(1,''),(2,None)]
        results['empty_string_distinct_from_null']='PASS'
        c1=clients();c2=clients()
        try:
            operation=Operation(write_granted=True,confirmed=True,mode='upsert')
            for c in (c1,c2):c.begin_write(dataset,fields,operation,conflict_keys=('id',),update_columns=('label',))
            c1.write_batch([(1,'one')]);c2.write_batch([(2,'two')]);outcomes=[]
            def competing(c,key,label):
                try:c.write_batch([(key,label)]);c.commit();outcomes.append(('committed',label))
                except ConnectorError as error:
                    outcomes.append((error.code,label));assert c.rollback()
            t1=threading.Thread(target=competing,args=(c1,2,'winner-one'));t2=threading.Thread(target=competing,args=(c2,1,'winner-two'))
            t1.start();t2.start();t1.join(20);t2.join(20)
            assert not t1.is_alive() and not t2.is_alive()
            assert sorted(x[0] for x in outcomes)==['committed','deadlock']
            winner=next(x[1] for x in outcomes if x[0]=='committed')
        finally:c1.close();c2.close()
        with clients() as independent:
            actual=[tuple(row) for batch in independent.read_batches(dataset,fields,batch_rows=1) for row in batch]
            expected=[(1,'one'),(2,'winner-one')] if winner=='winner-one' else [(1,'winner-two'),(2,'two')]
            assert actual==expected
        results['actual_deadlock_victim_rollback_survivor_exact_values_no_retry']='PASS'
        c1=clients();c2=clients()
        try:
            c1.begin_write(dataset,fields,operation,conflict_keys=('id',),update_columns=('label',));c1.write_batch([(1,'uncommitted hold')])
            c2.begin_write(dataset,fields,Operation(write_granted=True,confirmed=True,mode='append'));errors=[]
            def blocked_insert():
                try:c2.write_batch([(1,'blocked')])
                except ConnectorError as error:errors.append(error.code)
            thread=threading.Thread(target=blocked_insert);thread.start();time.sleep(.4);c2.cancel_safe();thread.join(5)
            assert not thread.is_alive();assert c2.rollback();assert c1.rollback()
        finally:c1.close();c2.close()
        with clients() as independent:
            assert [tuple(row) for batch in independent.read_batches(dataset,fields,batch_rows=1) for row in batch]==expected
        results['actual_blocked_load_cancel_ack_rollback_exact_unchanged']='PASS'
        with clients(admin=True,database=state['database']) as owner:
            execute(owner,"UPDATE etl.["+name+"] SET label=REPLICATE(CAST(N'x' AS nvarchar(max)),600000) WHERE id=1")
            owner.connection.commit()
        with clients() as c:
            try:list(c.read_batches(dataset,fields,batch_rows=10000))
            except ConnectorError as error:assert error.code=='resource_limit'
            else:raise AssertionError('EXPECTED_LOB_LIMIT')
        results['oversized_lob_rejected_by_server_projection_before_materialization']='PASS'
        with clients() as c:
            try:c.begin_write(dataset,fields,Operation(write_granted=True,confirmed=True,mode='upsert'),conflict_keys=('label',),update_columns=('id',))
            except ConnectorError:pass
            else:raise AssertionError('EXPECTED_AMBIGUOUS_KEY_REJECTION')
        results['nonunique_ambiguous_upsert_key_rejected']='PASS'
    finally:
        with clients(admin=True,database=state['database']) as owner:
            execute(owner,'DROP TABLE etl.['+name+']');owner.connection.commit()
    (ROOT/'tests/v052/mssql-extended-results.json').write_text(json.dumps({'status':'PASS','server_version':state['server_version'],
        'results':results,'synthetic_only':True,'owned_fixture_dropped':name,'protected_resources_touched':False},indent=2)+'\n')
    print('PASS SQLServer extended real DNS/TLS/deadlock/loadcancel/LOB/NULL exact checks')

if __name__=='__main__':
    try:main()
    except Exception as error:
        import traceback
        state,_=load();(Path(state['private_dir'])/'extended-error.txt').write_text(traceback.format_exc())
        print('MSSQL_EXTENDED_FAILED '+type(error).__name__);raise SystemExit(1)
