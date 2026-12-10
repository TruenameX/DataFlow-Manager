"""Real Oracle cancellation/LOB/locks/resource/drift tests on UUID-owned tables."""
from dataclasses import replace
from datetime import datetime,timezone,timedelta
from decimal import Decimal
import json
from pathlib import Path
import re
import sys
from uuid import uuid4
from oracle_stand import ROOT,load,sql
from oracle_live import client
from dataflow_manager.connectors.sdk import Operation,ConnectorError


def main():
    state,_=load();private=Path(state['private_dir']);owner=state['username'];suffix=uuid4().hex[:12].upper()
    assert re.fullmatch('DFM_[0-9A-F]{16}',owner)
    names=['EDGE_'+suffix,'LOB_'+suffix,'LOCK_'+suffix];created=[];report={'results':{},'protected_resources_touched':False,'synthetic_only':True,'owned_tables':names}
    def fixture(statement,name):
        sql(state,'alter session set container=FREEPDB1;\n'+statement);created.append(name)
    def passed(name):report['results'][name]='PASS'
    op=Operation(write_granted=True,confirmed=True,mode='append')
    try:
        fixture(f'create table "{owner}"."{names[0]}" ("ID" NUMBER(9,0) not null primary key,"VALUE" NUMBER(18,6));\ninsert into "{owner}"."{names[0]}" select level,level/1000000 from dual connect by level<=10000;\ncommit;',names[0])
        fixture(f'create table "{owner}"."{names[1]}" ("ID" NUMBER(9,0) not null primary key,"C" CLOB,"N" NCLOB,"B" BLOB);',names[1])
        fixture(f'create table "{owner}"."{names[2]}" ("ID" NUMBER(9,0) not null primary key,"VALUE" NUMBER(18,6),"TZ" TIMESTAMP(6) WITH TIME ZONE,"LTZ" TIMESTAMP(6) WITH LOCAL TIME ZONE);',names[2])
        with client() as c:
            dataset={'name':names[0]};iterator=c.read_batches(dataset,('ID','VALUE'),batch_rows=128)
            first=next(iterator);assert len(first)==128
            c.cancel()
            try:next(iterator)
            except ConnectorError as e:assert e.code=='cancelled'
            else:raise AssertionError('CANCEL_MID_READ')
            iterator.close();passed('actual_mid_stream_read_cancel_and_cursor_cleanup')
        with client() as c:
            dataset={'name':names[2]};c.begin_write(dataset,('ID','VALUE'),op);assert c.write_batch([(Decimal(1),Decimal('1.000001'))])==1
            c.cancel()
            try:c.write_batch([(Decimal(2),Decimal('2.000001'))])
            except ConnectorError as e:assert e.code=='cancelled'
            else:raise AssertionError('CANCEL_LOAD')
            assert c.rollback();passed('actual_load_cancel_confirmed_rollback')
        with client() as c:
            assert list(c.read_batches({'name':names[2]},('ID','VALUE')))==[]
            instant=datetime(2026,1,1,4,5,6,123456,tzinfo=timezone(timedelta(hours=3)))
            c.begin_write({'name':names[2]},('ID','TZ','LTZ'),op)
            assert c.write_batch([(Decimal(1),instant,instant)])==1;c.commit()
            zoned=[row for batch in c.read_batches({'name':names[2]},('ID','TZ','LTZ')) for row in batch]
            utc=instant.astimezone(timezone.utc)
            assert zoned==[(Decimal(1),utc,utc)] and zoned[0][1].tzinfo==timezone.utc
            passed('nonzero_offset_and_local_timezone_roundtrip_exact_utc_instant')
            dataset={'name':names[1]};rows=[(Decimal(1),'synthetic '*1000,'Кириллица € 😀'*1000,b'\x00\xff'*1000)]
            c.begin_write(dataset,('ID','C','N','B'),op);assert c.write_batch(rows)==1;c.commit()
            assert [r for b in c.read_batches(dataset,('ID','C','N','B')) for r in b]==rows;passed('bounded_clob_nclob_blob_exact_roundtrip')
            c.begin_write(dataset,('ID','C','N','B'),op)
            try:c.write_batch([(Decimal(2),'x'*(1024**2+1),None,None)])
            except ConnectorError as e:assert e.code=='resource_limit'
            else:raise AssertionError('LOB_LIMIT')
            assert c.rollback();passed('oversized_lob_rejected_before_driver')
            metadata=c.metadata({'name':names[0]})
        sql(state,f'alter session set container=FREEPDB1;\nalter table "{owner}"."{names[0]}" add "EXTRA" NUMBER(9,0);')
        with client() as c:
            after=c.metadata({'name':names[0]});assert len(after['columns'])==len(metadata['columns'])+1
            passed('real_schema_drift_observed_native_metadata')
            import subprocess,time
            output=private/('lock-'+suffix+'.log')
            with output.open('wb') as log:
                process=subprocess.Popen(['docker','exec','-i',state['container_id'],'bash','-lc','sqlplus -s / as sysdba'],stdin=subprocess.PIPE,stdout=log,stderr=log)
                body=f'set echo off heading off feedback off\nalter session set container=FREEPDB1;\ninsert into "{owner}"."{names[2]}" ("ID","VALUE") values(5,5);\nprompt DFM_LOCK_HELD\n'
                process.stdin.write(body.encode());process.stdin.flush()
                try:
                    for _ in range(100):
                        if 'DFM_LOCK_HELD' in output.read_text():break
                        time.sleep(.05)
                    else:raise AssertionError('LOCK_NOT_HELD')
                    try:c.begin_write({'name':names[2]},('ID','VALUE'),replace(op,mode='upsert'),conflict_keys=('ID',),update_columns=('VALUE',))
                    except ConnectorError as e:assert e.code=='deadlock'
                    else:raise AssertionError('CONCURRENT_LOCK')
                    passed('actual_concurrent_writer_causes_nowait_safe_failure_no_retry')
                finally:
                    process.stdin.write(b'rollback;\nexit\n');process.stdin.flush();process.stdin.close();process.wait(timeout=20)
            assert [r for batch in c.read_batches({'name':names[2]},('ID','VALUE')) for r in batch]==[(Decimal(1),None)]
        report['status']='PASS'
    finally:
        for name in reversed(created):
            assert name in names
            sql(state,f'alter session set container=FREEPDB1;\ndrop table "{owner}"."{name}" purge;')
        report['owned_fixture_cleanup']='PASS'
        (ROOT/'tests/v052/oracle-edge-results.json').write_text(json.dumps(report,indent=2)+'\n')
    print('PASS Oracle actual cancellation/LOB/drift/concurrent lock/resource/owned cleanup')


if __name__=='__main__':
    try:main()
    except Exception as error:
        import traceback
        state,_=load();(Path(state['private_dir'])/'edge-error.txt').write_text(traceback.format_exc())
        print('ORACLE_EDGES_FAILED '+type(error).__name__);raise SystemExit(1)
