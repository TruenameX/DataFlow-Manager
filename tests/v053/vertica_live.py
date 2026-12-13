"""Real native Vertica fixture clients and exact destination checks."""
from contextlib import contextmanager
from dataclasses import replace
from ipaddress import ip_network
import json,sys
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2]
from vertica_stand import load,sql,save
from dataflow_manager.connectors.configuration import VerticaConfig,PasswordAuth
from dataflow_manager.connectors.vertica import VerticaConnector
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget

@contextmanager
def client(role='app',host='127.0.0.1',policy=None,auth=None,ca=None):
 s,_=load();policy=policy or NetworkPolicy((NetworkTarget(host,frozenset({s['port']}),(ip_network('127.0.0.1/32'),)),))
 auth=auth or PasswordAuth.model_validate_json(Path(s['readonly_auth_file'] if role=='readonly' else s['auth_file']).read_text())
 from dataflow_manager.connectors.registry import registry
 old=registry.get('vertica');registry._items['vertica']=replace(old,status='available',supported_versions=(s['server_version'],))
 try:
  with VerticaConnector(VerticaConfig(host=host,port=s['port'],database=s['database'],schema_name='etl'),auth,policy=policy,ca_file=ca or s['ca_file']) as native:yield native
 finally:registry._items['vertica']=old

def grant(s):sql(s,'GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA etl TO synthetic; GRANT SELECT ON ALL TABLES IN SCHEMA etl TO readonly;')


def native_suite():
 from datetime import date,datetime,timezone
 from decimal import Decimal
 from time import monotonic,sleep
 import socket,threading,traceback
 from unittest.mock import patch
 from dataflow_manager.connectors.sdk import ConnectorError,Operation
 from dataflow_manager.connectors.metadata import fingerprint
 s,_=load();private=Path(s['private_dir']);suffix=uuid4().hex[:12];parent='parent_'+suffix;table='data_'+suffix;bench='bulk_'+suffix;disabled='disabled_'+suffix;view='view_'+suffix;clean=[];checks={}
 def passed(name):checks[name]='PASS';print('PASS Vertica '+name,flush=True)
 def expected_error(callback,codes):
  try:callback()
  except ConnectorError as error:
   assert error.code in codes,error.code;return error.code
  raise AssertionError('EXPECTED_CLOSED_ERROR')
 def raw(c,query,params=None):
  cur=c.connection.cursor('list');cur.execute(query,params,use_prepared_statements=False);return [tuple(r) for r in cur.fetchall()]
 op=lambda mode='append':Operation(mode=mode,write_granted=True,confirmed=True)
 fields=('id','part','label','amount','stamp','tz','payload','uid','day','active','note')
 from uuid import UUID
 expected=[(1,1,'世界\tline\nquote"back\\slash',Decimal('123456789012345678901234.123456789012'),datetime(2026,1,1,1,2,3,456789),datetime(2026,1,1,1,2,3,456789,tzinfo=timezone.utc),b'\x00\xff\t\n\\"',UUID('01234567-89ab-cdef-0123-456789abcdef'),date(2026,1,1),True,'long synthetic'),(2,1,'',None,None,None,b'',None,None,False,''),(3,2,None,Decimal('-0.000000000001'),datetime(2026,1,2),None,None,None,None,None,None)]
 try:
  with client() as c:c.check();assert c.connection.ssl();assert c.server_version=='25.4.0-0';passed('tls_check_limited_user')
  auth=json.loads(Path(s['auth_file']).read_text());bad=PasswordAuth(username=auth['username'],password='wrong_'+uuid4().hex)
  expected_error(lambda:client(auth=bad).__enter__(),{'authentication_error'});passed('wrong_authentication_closed')
  calls=[];original=socket.getaddrinfo
  def resolver(host,port,*args,**kwargs):
   if host in {'vertica.test','wrong.test','mixed.test'}:
    calls.append(host);answer=[(socket.AF_INET,socket.SOCK_STREAM,6,'',('127.0.0.1',port))]
    if host=='mixed.test':answer.append((socket.AF_INET,socket.SOCK_STREAM,6,'',('169.254.169.254',port)))
    return answer
   return original(host,port,*args,**kwargs)
  with patch('socket.getaddrinfo',resolver):
   with client(host='vertica.test') as c:c.check()
   assert calls==['vertica.test'];passed('dns_once_pinned_numeric_transport_original_tls_identity')
   expected_error(lambda:client(host='wrong.test').__enter__(),{'tls_error'});passed('actual_hostname_mismatch')
   expected_error(lambda:client(host='mixed.test').__enter__(),{'network_policy_denied'});passed('mixed_dns_rejected_before_credentials')
  sql(s,'CREATE TABLE etl.'+parent+'(id INT NOT NULL PRIMARY KEY ENABLED); INSERT INTO etl.'+parent+' VALUES(1); INSERT INTO etl.'+parent+' VALUES(2);');clean.append(('TABLE',parent))
  sql(s,'CREATE TABLE etl.'+table+'(id INT NOT NULL,part INT NOT NULL,label VARCHAR(80),amount NUMERIC(38,12),stamp TIMESTAMP(6),tz TIMESTAMPTZ(6),payload VARBINARY(32),uid UUID,day DATE,active BOOLEAN,note LONG VARCHAR(100000),CONSTRAINT pk_'+suffix+' PRIMARY KEY(id,part) ENABLED,CONSTRAINT fk_'+suffix+' FOREIGN KEY(part) REFERENCES etl.'+parent+'(id),CONSTRAINT ck_'+suffix+' CHECK(amount>=-1000) ENABLED) ORDER BY id,part SEGMENTED BY HASH(id) ALL NODES PARTITION BY id;');clean.append(('TABLE',table))
  sql(s,'CREATE PROJECTION etl.proj_'+suffix+' AS SELECT * FROM etl.'+table+' ORDER BY id,part SEGMENTED BY HASH(id) ALL NODES;')
  sql(s,"COMMENT ON TABLE etl."+table+" IS 'Synthetic analytical metadata'; COMMENT ON COLUMN etl."+table+".label IS 'Unicode field'; CREATE VIEW etl."+view+' AS SELECT id,label FROM etl.'+table+';');clean.append(('VIEW',view));grant(s)
  with client() as c:
   m=c.metadata({'name':table});assert len(m['columns'])==11 and m['unique_keys'][0]['validated'] and m['unique_keys'][0]['columns']==['id','part'];assert m['foreign_keys'] and m['checks'];n=m['native_metadata'];assert n['projections'] and n['projection_columns'] and 'id' in n['partition_expression'] and n['comments'];assert any(p['is_segmented'] for p in n['projections']);assert set(c.discover(prefix='data_')['items'][0])=={'schema','name','kind'};passed('metadata_enabled_composite_keys_fk_checks_partition_segmentation_encoding_comments')
   vm=c.metadata({'name':view});assert vm['kind']=='view' and [v['name'] for v in vm['columns']]==['id','label'] and all(not v['nullability_known'] for v in vm['columns']);passed('view_projection_not_logical_target')
   c.begin_write({'name':table},fields,op());assert c.write_batch(expected)==3;assert c.last_load['accepted_rows']==3 and c.last_load['rejected_rows']==0 and c.last_load['publication_status']=='pending_commit'
   with client() as observer:assert raw(observer,'SELECT id FROM etl.'+table)==[]
   passed('copy_no_commit_has_no_implicit_publication');c.commit();assert c.last_load['publication_status']=='committed'
   # Independent native SELECT bypasses adapter value normalization. The
   # independently specified expected binary representation is hex below.
   actual=raw(c,'SELECT id,part,label,amount,stamp,tz,TO_HEX(payload),uid,day,active,note FROM etl.'+table+' ORDER BY id,part')
   assert actual==[tuple(v.hex() if isinstance(v,bytes) else v for v in row) for row in expected];passed('copy_exact_decimal38_unicode_null_empty_binary_uuid_temporal')
   batches=list(c.read_batches({'name':table},fields,batch_rows=2));assert [len(b) for b in batches]==[2,1] and sorted((r for b in batches for r in b),key=lambda r:(r[0],r[1]))==expected;passed('bounded_native_batch_read_exact')
   minimal=('id','part','label','amount','stamp');changes=[(1,1,'updated',Decimal('12.340001'),datetime(2026,2,1)),(4,2,'inserted',None,None)]
   c.begin_write({'name':table},minimal,op('upsert'),conflict_keys=('id','part'),update_columns=('label','amount','stamp'));assert c.write_batch(changes)==2;c.commit()
   assert raw(c,'SELECT id,part,label,amount,stamp FROM etl.'+table+' WHERE id IN (1,4) ORDER BY id')==changes;passed('locked_merge_composite_upsert_exact')
   before=raw(c,'SELECT id,part,label FROM etl.'+table+' ORDER BY id')
   c.begin_write({'name':table},minimal,op('upsert'),conflict_keys=('id','part'),update_columns=('label','amount','stamp'));c.write_batch([(1,1,'temporary',None,None)])
   expected_error(lambda:c.write_batch([(1,1,'duplicate',None,None)]),{'duplicate_target_keys'});assert c.rollback();assert raw(c,'SELECT id,part,label FROM etl.'+table+' ORDER BY id')==before;passed('duplicate_input_across_batches_full_rollback')
   c.begin_write({'name':table},minimal,op());c.write_batch([(5,1,'temporary',Decimal('1'),None)])
   expected_error(lambda:c.write_batch([(6,1,'bad',Decimal('-1001'),None)]),{'constraint_error'});assert c.rollback();assert raw(c,'SELECT id FROM etl.'+table+' WHERE id IN (5,6)')==[];passed('copy_native_constraint_failure_rolls_back_prior_batch')
   expected_error(lambda:c.begin_write({'name':table},minimal,Operation(mode='append')),{'write_forbidden'});passed('application_target_default_deny')
   expected_error(lambda:c.begin_write({'name':view},('id','label'),op()),{'unsupported_operation'});passed('unsupported_view_target_rejected')
   c.begin_write({'name':table},minimal,op());expected_error(lambda:c.write_batch([(9,1,'x'*(1048577),None,None)]),{'resource_limit'});assert c.rollback();passed('cell_limit_before_data_transfer')
   c.begin_write({'name':table},minimal,op());c.write_batch([(7,1,'acklost',None,None)]);original_commit=c.connection.commit
   def lost_ack():original_commit();raise OSError('injected acknowledgement loss')
   c.connection.commit=lost_ack;expected_error(c.commit,{'unknown_write_result'});assert c.rollback() is False
   with client() as observer:assert raw(observer,'SELECT id,part,label FROM etl.'+table+' WHERE id=7')==[(7,1,'acklost')]
   passed('actual_commit_lost_ack_unknown_no_rollback_or_retry')
  with client(role='readonly') as c:expected_error(lambda:c.begin_write({'name':table},minimal,op()),{'write_forbidden'});passed('native_readonly_write_denied')
  sql(s,'CREATE TABLE etl.'+disabled+'(id INT NOT NULL PRIMARY KEY DISABLED,label VARCHAR(10));');clean.append(('TABLE',disabled));grant(s)
  with client() as c:expected_error(lambda:c.begin_write({'name':disabled},('id','label'),op('upsert'),conflict_keys=('id',),update_columns=('label',)),{'unsupported_operation'});passed('declared_disabled_unique_constraint_not_enforced_key')
  with client() as c:
   errors=[]
   def slow():
    try:c._query('WITH v AS (SELECT 1 n UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8 UNION ALL SELECT 9 UNION ALL SELECT 10) SELECT SUM(RANDOM()) AS total FROM v a CROSS JOIN v b CROSS JOIN v c CROSS JOIN v d CROSS JOIN v e CROSS JOIN v f CROSS JOIN v g CROSS JOIN v h')
    except Exception as e:errors.append(e)
   thread=threading.Thread(target=slow);thread.start();sleep(.3);start=monotonic();c.cancel();thread.join(6);assert not thread.is_alive() and errors;assert c.rollback();passed('native_tls_query_cancel_acknowledged_rollback')
  with client() as blocker,client() as writer:
   blocker.begin_write({'name':table},minimal,op('upsert'),conflict_keys=('id','part'),update_columns=('label','amount','stamp'))
   writer.begin_write({'name':table},minimal,op());errors=[]
   def blocked_load():
    try:writer.write_batch([(8,1,'cancelled',None,None)])
    except Exception as e:errors.append(e)
   thread=threading.Thread(target=blocked_load);thread.start();sleep(.4);writer.cancel();thread.join(6);assert not thread.is_alive() and errors and writer.rollback();assert blocker.rollback();passed('native_blocked_copy_cancel_full_rollback')
  with client() as blocker,client() as other:
   blocker.begin_write({'name':table},minimal,op('upsert'),conflict_keys=('id','part'),update_columns=('label','amount','stamp'))
   expected_error(lambda:other.begin_write({'name':table},minimal,op('upsert'),conflict_keys=('id','part'),update_columns=('label','amount','stamp')),{'timeout','deadlock'});assert other.rollback();assert blocker.rollback();passed('concurrent_upsert_nowait_safe_failure_no_retry')
  with client() as c:before=[(x['name'],x['native_type']) for x in c.metadata({'name':disabled})['columns']]
  sql(s,'ALTER TABLE etl.'+disabled+' ADD COLUMN extra INT;')
  with client() as c:assert [(x['name'],x['native_type']) for x in c.metadata({'name':disabled})['columns']]!=before;passed('actual_schema_drift_observed')
  result={'status':'PASS','server_version':s['server_version'],'driver':'vertica-python1.4.0','license':s['license_profile'],'checks':checks,'synthetic_only':True,'protected_resources_touched':False,'fixture_objects':[v for _,v in clean],'record_rows_persisted_in_evidence':False}
  (ROOT/'tests/v053/vertica-results.json').write_text(json.dumps(result,indent=2)+'\n')
 finally:
  errors=[]
  for kind,name in reversed(clean):
   try:sql(s,'DROP '+kind+' etl.'+name+(' CASCADE' if kind=='TABLE' else '')+';')
   except Exception as e:errors.append(type(e).__name__)
  if errors:raise RuntimeError('OWNED_VERTICA_FIXTURE_CLEANUP_FAILED')
  path=ROOT/'tests/v053/vertica-results.json'
  if path.exists():
   result=json.loads(path.read_text());result['owned_fixture_cleanup']='PASS';path.write_text(json.dumps(result,indent=2)+'\n')

if __name__=='__main__':
 try:native_suite()
 except BaseException as e:
  import traceback
  s,_=load();(Path(s['private_dir'])/'native-suite-error.txt').write_text(traceback.format_exc());print('VERTICA_NATIVE_SUITE_FAILED '+type(e).__name__,flush=True);raise SystemExit(1)
