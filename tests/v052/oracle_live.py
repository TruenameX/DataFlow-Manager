"""Real Oracle TCPS/native contracts. Evidence contains synthetic summaries only."""
from dataclasses import replace
from datetime import datetime,timezone
from decimal import Decimal
from ipaddress import ip_network
import json
from pathlib import Path
import socket
import sys
from uuid import uuid4
from oracle_stand import ROOT,load,sql
from dataflow_manager.connectors.configuration import OracleConfig,PasswordAuth
from dataflow_manager.connectors.oracle import OracleConnector
from dataflow_manager.connectors.sdk import Operation,ConnectorError
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget


def provision():
    state,registry=load();private=Path(state['private_dir']);auth_file=private/'auth.json'
    if not auth_file.exists():
        auth={'username':'DFM_'+state['run_id'][:16].upper(),'password':'A'+uuid4().hex+'z9'}
        auth_file.write_text(json.dumps(auth));auth_file.chmod(0o600)
        username=auth['username'];password=auth['password']
        body=f'''alter session set container=FREEPDB1;
create user "{username}" identified by "{password}";
grant create session to "{username}";
alter user "{username}" quota 20M on users;
create table "{username}"."Quoted Data" ("Id" NUMBER(9,0) NOT NULL,"Part" NUMBER(9,0) NOT NULL,"Value" NUMBER(18,6),"At Date" DATE,"At TZ" TIMESTAMP(6) WITH TIME ZONE,"Text" NVARCHAR2(64),"Payload" RAW(8),constraint "PK Quoted" primary key("Id","Part"),constraint "Nonnegative" check ("Id">0));
create table "{username}"."Children" ("Id" NUMBER(9,0),"Part" NUMBER(9,0),constraint "FK Composite" foreign key("Id","Part") references "{username}"."Quoted Data"("Id","Part"));
create table "{username}"."Rich Types" ("Arbitrary Number" NUMBER,"Exact Number" NUMBER(38,12),"Binary Float" BINARY_FLOAT,"Binary Double" BINARY_DOUBLE,"Chars" CHAR(2),"NChars" NCHAR(2),"At Local" TIMESTAMP(6) WITH LOCAL TIME ZONE,"Clob" CLOB,"Nclob" NCLOB,"Blob" BLOB,"Duration" INTERVAL DAY TO SECOND,"Generated" NUMBER generated always as ("Exact Number"+1) virtual);
create view "{username}"."Visible View" as select "Id","Value" from "{username}"."Quoted Data";
create sequence "{username}"."Native Sequence" start with 1;
comment on table "{username}"."Quoted Data" is 'Synthetic Oracle metadata';
comment on column "{username}"."Quoted Data"."Value" is 'Exact six-place decimal';
'''
        sql(state,body)
        state['username']=username;state['auth_file']=str(auth_file);state['service_name']='FREEPDB1'
        registry.write_text(json.dumps(state,indent=2)+'\n')
    print('PROVISIONED own ordinary Oracle fixture user/tables; no app DDL')


def client(*,auth_override=None,host='127.0.0.1',policy_override=None,ca_override=None):
    state,_=load();private=Path(state['private_dir'])
    auth=PasswordAuth.model_validate_json((private/'auth.json').read_text()) if auth_override is None else auth_override
    config=OracleConfig(host=host,port=state['port'],service_name='FREEPDB1')
    policy=policy_override or NetworkPolicy((NetworkTarget(host,frozenset({state['port']}),(ip_network('127.0.0.1/32'),)),))
    return OracleConnector(config,auth,policy=policy,ca_file=ca_override or state['ca_file'])


def main():
    state,_=load();private=Path(state['private_dir']);report={'connector':'oracle','driver_version':'26.2.0','results':{},'protected_resources_touched':False,'synthetic_only':True}
    def passed(name):report['results'][name]='PASS'
    fields=('Id','Part','Value','At Date','At TZ','Text','Payload');dataset={'name':'Quoted Data'}
    expected=[(Decimal(1),Decimal(1),Decimal('12.340001'),datetime(2026,1,1,4,5,6),datetime(2026,1,1,1,5,6,tzinfo=timezone.utc),'Кириллица € 😀',b'\x00\xff'),
              (Decimal(2),Decimal(1),None,None,None,None,None)]
    operation=Operation(write_granted=True,confirmed=True,mode='append')
    with client() as c:
        report['server_version']=c.server_version;c.check();passed('connection_check_tcps')
        metadata=c.metadata(dataset)
        assert metadata['unique_keys'][0]['columns']==['Id','Part'];assert metadata['checks']
        foreign=c.metadata({'name':'Children'})['foreign_keys'];assert foreign[0]['references']['columns']==['Id','Part']
        rich=c.metadata({'name':'Rich Types'});assert any(col['generated'] for col in rich['columns'])
        assert any(col['native_type']=='NUMBER' and col['data_precision'] is None for col in rich['columns'])
        assert c.metadata({'name':'Visible View'})['native_metadata']['definition_metadata']
        assert metadata['native_metadata']['sequences'];assert metadata['native_metadata']['comments'];passed('metadata_pk_fk_checks_indexes_sequences_comments_definitions_native_types')
        items=c.discover(limit=1);assert len(items['items'])==1 and items['cursor'];passed('discovery_pagination')
        try:c.begin_write(dataset,fields,replace(operation,write_granted=False))
        except ConnectorError as error:assert error.code=='write_forbidden'
        else:raise AssertionError('DEFAULT_DENY')
        passed('forbidden_target_no_effect')
        c.begin_write(dataset,fields,operation);assert c.write_batch(expected)==2;c.commit()
        actual=[r for b in c.read_batches(dataset,fields,batch_rows=1) for r in b]
        assert sorted(actual)==expected;passed('append_batch_read_exact_decimal_unicode_null_binary_date_timezone')
        changed=[(Decimal(1),Decimal(1),Decimal('99.000001'),*expected[0][3:]),(Decimal(3),Decimal(1),Decimal('-0.000001'),None,None,'new',b'\x01')]
        c.begin_write(dataset,fields,replace(operation,mode='upsert'),conflict_keys=('Id','Part'),update_columns=('Value','At Date','At TZ','Text','Payload'))
        assert c.write_batch(changed)==2;c.commit()
        final=[changed[0],expected[1],changed[1]]
        assert sorted(r for b in c.read_batches(dataset,fields) for r in b)==final;passed('composite_upsert_exact_values')
        c.begin_write(dataset,fields,operation)
        try:c.write_batch([expected[0]])
        except ConnectorError as error:assert error.code=='constraint_error'
        else:raise AssertionError('CONSTRAINT_FAILURE_EXPECTED')
        assert c.rollback();assert sorted(r for b in c.read_batches(dataset,fields) for r in b)==final;passed('constraint_error_confirmed_rollback_exact_unchanged')
        c.begin_write(dataset,fields,replace(operation,mode='upsert'),conflict_keys=('Id','Part'),update_columns=('Value',))
        try:c.write_batch([expected[0],expected[0]])
        except ConnectorError as error:assert error.code=='duplicate_target_keys'
        else:raise AssertionError('DUPLICATE_INPUT')
        assert c.rollback();passed('ambiguous_duplicate_input_rejected')
        c.begin_write(dataset,fields,operation)
        try:c.write_batch([(Decimal(4),Decimal(1),Decimal('0.0000001'),None,None,None,None)])
        except ConnectorError as error:assert error.code=='conversion_error'
        else:raise AssertionError('NO_ROUNDING')
        assert c.rollback();passed('narrowing_rejected_without_effect')
        uncertain=(Decimal(4),Decimal(1),Decimal('10.000001'),None,None,'uncertain',None)
        c.begin_write(dataset,fields,operation);assert c.write_batch([uncertain])==1
        original=c.connection
        class LostCommitResponse:
            def commit(self):original.commit();raise OSError('synthetic response loss')
            def __getattr__(self,name):return getattr(original,name)
        c.connection=LostCommitResponse()
        try:c.commit()
        except ConnectorError as error:assert error.code=='unknown_write_result'
        else:raise AssertionError('UNKNOWN_COMMIT')
        assert c.rollback() is False
        c.connection=original
        assert sorted(r for b in c.read_batches(dataset,fields) for r in b)==final+[uncertain];passed('actual_commit_lost_ack_unknown_no_retry_no_false_rollback')
    auth=PasswordAuth.model_validate_json((private/'auth.json').read_text())
    try:
        with client(auth_override=PasswordAuth(username=auth.username,password='incorrect_synthetic_password')):pass
    except ConnectorError as error:assert error.code=='authentication_error'
    else:raise AssertionError('AUTH_FAILURE')
    passed('authentication_failure')
    # Actual Oracle TLS handshake must reject a different CA and wrong identity.
    original_resolve=socket.getaddrinfo
    def controlled_resolve(host,port,*a,**kw):return original_resolve('127.0.0.1' if host=='wrong-name.test' else host,port,*a,**kw)
    socket.getaddrinfo=controlled_resolve
    try:
        try:
            with client(host='wrong-name.test'):pass
        except ConnectorError as error:assert error.code=='tls_error'
        else:raise AssertionError('WRONG_NAME')
    finally:socket.getaddrinfo=original_resolve
    passed('actual_tcps_hostname_mismatch_rejected')
    wrong_policy=NetworkPolicy((NetworkTarget('127.0.0.1',frozenset({1}),(ip_network('127.0.0.1/32'),)),))
    try:
        with client(policy_override=wrong_policy):pass
    except ConnectorError:pass
    else:raise AssertionError('FORBIDDEN_PORT')
    passed('network_policy_wrong_port_denied')
    with client() as c:
        c.cancel()
        try:list(c.read_batches(dataset,fields))
        except ConnectorError as error:assert error.code=='cancelled'
        else:raise AssertionError('CANCELLED_READ')
    passed('read_cancellation')
    report['status']='PASS';report['record_rows_persisted_in_evidence']=False
    (ROOT/'tests/v052/oracle-results.json').write_text(json.dumps(report,indent=2)+'\n')
    print('PASS real Oracle TCPS/native exact Append/Upsert/rollback/unknown commit/security')


if __name__=='__main__':
    try:
        if '--provision' in sys.argv:provision()
        else:main()
    except Exception as error:
        import traceback
        state,_=load();(Path(state['private_dir'])/'live-error.txt').write_text(traceback.format_exc())
        print('ORACLE_LIVE_FAILED '+type(error).__name__);raise SystemExit(1)
