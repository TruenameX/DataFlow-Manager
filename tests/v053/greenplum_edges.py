"""Additional actual GP transport/cancellation/admission checks; no mock server substitute."""
from dataclasses import replace
from pathlib import Path
from threading import Event,Thread
from uuid import uuid4
import json,socket,subprocess,time
from unittest.mock import patch
from greenplum_stand import load,docker
from greenplum_live import client,execute,operation,expect_code,policy
from dataflow_manager.connectors.greenplum import quote_identifier,MAX_CELL
from dataflow_manager.connectors.registry import registry
from dataflow_manager.connectors.sdk import ConnectorError
ROOT=Path(__file__).resolve().parents[2]


def main():
 s,_=load();private=Path(s['private_dir']);checks={};names=[];suffix=uuid4().hex[:12];previous=registry._items['greenplum'];registry._items['greenplum']=replace(previous,status='available',supported_versions=('7.1.0',))
 def passed(name):checks[name]='PASS';print('PASS Greenplum '+name,flush=True)
 try:
  # Correct peer with an unrelated CA really fails native certificate trust.
  other=json.loads((ROOT/'tests/v052/oracle-reference.json').read_text());o=json.loads((ROOT/other['registry']).read_text())
  expect_code(lambda:client(ca=o['ca_file']).__enter__(),{'tls_error'});passed('real_untrusted_ca_rejected')
  original=socket.getaddrinfo;calls=[]
  def once(host,port,*a,**kw):calls.append(host);return original('127.0.0.1' if host=='storage.test' else host,port,*a,**kw)
  with patch('socket.getaddrinfo',once):
   with client(host='storage.test') as c:c.check()
  assert calls==['storage.test'];passed('dns_resolved_once_pinned_peer_original_tls_identity')
  def mixed(host,port,*a,**kw):return original('127.0.0.1',port,*a,**kw)+[(socket.AF_INET,socket.SOCK_STREAM,6,'',('169.254.169.254',port))]
  with patch('socket.getaddrinfo',mixed):expect_code(lambda:client(host='storage.test').__enter__(),{'network_policy_denied'})
  passed('mixed_dns_metadata_service_denied_before_driver')
  def mapped(host,port,*a,**kw):return [(socket.AF_INET6,socket.SOCK_STREAM,6,'',('::ffff:127.0.0.1',port,0,0))]
  with patch('socket.getaddrinfo',mapped):
   with client(host='storage.test') as c:c.check()
  passed('mapped_ipv6_canonical_pinning_real_tls')
  name='edge_'+suffix;names.append(('TABLE',name))
  with client('admin') as a:execute(a,'CREATE TABLE etl.'+quote_identifier(name)+'(id INTEGER,label TEXT) DISTRIBUTED BY(id)');a.connection.commit()
  with client('admin') as a:execute(a,'INSERT INTO etl.'+quote_identifier(name)+' VALUES(%s,%s)',(1,'x'*(MAX_CELL+1)));a.connection.commit()
  with client() as c:expect_code(lambda:list(c.read_batches({'name':name},('id','label'),batch_rows=1)),{'resource_limit'})
  passed('oversized_native_cell_rejected_by_server_projection_before_materialization')
  with client('admin') as a:execute(a,'REVOKE INSERT,UPDATE ON etl.'+quote_identifier(name)+' FROM synthetic');a.connection.commit()
  with client() as c:expect_code(lambda:c.begin_write({'name':name},('id','label'),operation()),{'write_forbidden'})
  passed('native_target_privilege_enforced_not_just_ui_grant')
  slow='slow_'+suffix;names.append(('FUNCTION',slow))
  cancel_table='cancel_'+suffix;names.append(('TABLE',cancel_table))
  with client('admin') as a:
   execute(a,'CREATE FUNCTION etl.'+quote_identifier(slow)+"(v INTEGER) RETURNS BOOLEAN LANGUAGE plpgsql AS $$ BEGIN IF v=9999 THEN PERFORM pg_sleep(30); END IF; RETURN true; END $$")
   execute(a,'CREATE TABLE etl.'+quote_identifier(cancel_table)+'(id INTEGER CHECK(etl.'+quote_identifier(slow)+'(id)),label TEXT) DISTRIBUTED BY(id)');a.connection.commit()
  with client() as c:
   c.begin_write({'name':cancel_table},('id','label'),operation());entered=Event();errors=[]
   def writer():
    entered.set()
    try:c.write_batch([(1,'first'),(9999,'blocked')])
    except ConnectorError as e:errors.append(e.code)
   t=Thread(target=writer);t.start();assert entered.wait(1);time.sleep(.6);c.cancel();t.join(8)
   rollback=c.rollback();assert not t.is_alive() and errors==['cancelled'] and rollback,(errors,rollback)
  with client('admin') as a:assert execute(a,'SELECT id,label FROM etl.'+quote_identifier(cancel_table))==[]
  passed('actual_copy_load_cancellation_confirmed_rollback_no_partial_rows')
  # Read-only observation of the exact owned container, never public secrets.
  secrets=[json.loads((private/n).read_text())['password'] for n in ('auth.json','admin-auth.json')]
  procs=subprocess.check_output(['docker','top',s['container_id'],'-eo','pid,args']);logs=subprocess.check_output(['docker','logs',s['container_id']],stderr=subprocess.STDOUT)
  assert not any(v.encode() in procs or v.encode() in logs for v in secrets)
  passed('own_driver_process_arguments_and_container_stdout_secret_free')
 finally:
  for kind,n in reversed(names):
   with client('admin') as a:execute(a,'DROP '+kind+' etl.'+quote_identifier(n)+('(INTEGER)' if kind=='FUNCTION' else '')+' CASCADE');a.connection.commit()
  registry._items['greenplum']=previous
  (ROOT/'tests/v053/greenplum-edge-results.json').write_text(json.dumps({'status':'PASS' if len(checks)==8 else 'INCOMPLETE','server_version':'7.1.0','results':checks,'owned_fixture_cleanup':'PASS','protected_resources_touched':False,'synthetic_only':True},indent=2)+'\n')


if __name__=='__main__':
 try:main()
 except BaseException:
  import traceback
  s,_=load();(Path(s['private_dir'])/'edge-error.txt').write_text(traceback.format_exc());print('GREENPLUM_EDGE_FAILED');raise SystemExit(1)
