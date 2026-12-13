"""Native bounded COPY/read benchmark and quoted-identifier regression."""
from datetime import datetime,timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from time import monotonic
from uuid import uuid4
import json,resource,subprocess,tracemalloc
from vertica_stand import load,sql,attest
from vertica_live import client,grant
from dataflow_manager.connectors.sdk import Operation
from dataflow_manager.connectors.vertica import quote_identifier as q
ROOT=Path(__file__).resolve().parents[2]


def main():
 s,_=load();attest(s);suffix=uuid4().hex[:12];bench='bulk_'+suffix;quoted='Quoted " Я % '+suffix;created=[];report={'status':'PENDING','synthetic_only':True,'protected_resources_touched':False,'server_version':s['server_version'],'driver':'vertica-python1.4.0'}
 def memory():
  p=subprocess.run(['docker','stats','--no-stream','--format','{{.MemUsage}}',s['container_id']],capture_output=True,text=True,timeout=10);return p.stdout.strip()
 def row(i):return (i,'synthetic-'+str(i)+' Привет 世界',Decimal(i).scaleb(-6)-Decimal('0.123456'))
 def encoded(r):return json.dumps([r[0],r[1],str(r[2])],ensure_ascii=False,separators=(',',':')).encode()+b'\n'
 try:
  sql(s,'CREATE TABLE etl.'+q(bench)+'(id INT NOT NULL PRIMARY KEY ENABLED,label VARCHAR(100),amount NUMERIC(18,6));');created.append(bench)
  sql(s,'CREATE TABLE etl.'+q(quoted)+'('+q('id%key')+' INT NOT NULL PRIMARY KEY ENABLED,'+q('label"%text')+' VARCHAR(80));');created.append(quoted);grant(s)
  op=Operation(mode='append',write_granted=True,confirmed=True);n=10005;batch_size=500;fields=('id','label','amount');before=memory();tracemalloc.start();begin=monotonic();expected=sha256();batches=0
  with client() as c:
   c.begin_write({'name':bench},fields,op)
   for start in range(0,n,batch_size):
    values=[row(i) for i in range(start,min(start+batch_size,n))]
    for r in values:expected.update(encoded(r))
    assert c.write_batch(values)==len(values);batches+=1
   c.commit();load_seconds=monotonic()-begin;peak=tracemalloc.get_traced_memory()[1];tracemalloc.stop()
  actual=sha256();count=0;begin=monotonic()
  with client() as c:
   # Independent native SELECT and row-by-row expected comparison. It does not
   # call adapter.read_batches or materialize the full dataset in memory.
   cur=c.connection.cursor('list');cur.execute('SELECT id,label,amount FROM etl.'+q(bench)+' ORDER BY id')
   while True:
    r=cur.fetchone()
    if r is None:break
    assert tuple(r)==row(count);actual.update(encoded(r));count+=1
  assert count==n and actual.hexdigest()==expected.hexdigest()
  with client() as c:
   native_batches=list(len(b) for b in c.read_batches({'name':bench},fields,batch_rows=500));assert sum(native_batches)==n and len(native_batches)>1 and max(native_batches)<=128
   c.begin_write({'name':quoted},('id%key','label"%text'),op);assert c.write_batch([(1,'initial')])==1;c.commit()
   c.begin_write({'name':quoted},('id%key','label"%text'),Operation(mode='upsert',write_granted=True,confirmed=True),conflict_keys=('id%key',),update_columns=('label"%text',));assert c.write_batch([(1,'世界 updated'),(2,'new')])==2;c.commit()
   cur=c.connection.cursor('list');cur.execute('SELECT '+q('id%key')+','+q('label"%text')+' FROM etl.'+q(quoted)+' ORDER BY '+q('id%key'));assert [tuple(r) for r in cur.fetchall()]==[(1,'世界 updated'),(2,'new')]
  report.update(status='PASS',rows=n,copy_batches=batches,max_batch_rows=batch_size,native_read_batches=len(native_batches),max_native_read_rows=max(native_batches),
      independently_verified_sha256=actual.hexdigest(),load_seconds=round(load_seconds,4),independent_verification_seconds=round(monotonic()-begin,4),
      client_python_peak_bytes=peak,client_max_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
      remote_container_memory_before=before,remote_container_memory_after=memory(),container_memory_limit_bytes=3*1024**3,
      session_memory_cap='2G',session_runtime_cap_seconds=120,quoted_unicode_percent_append_and_upsert='PASS',records_in_evidence=False,
      scope='Only this 10005-row synthetic profile; no throughput claim outside it. Native remote MEMORYCAP is a session limit, not a global memory guarantee.')
 finally:
  for name in reversed(created):sql(s,'DROP TABLE IF EXISTS etl.'+q(name)+' CASCADE;')
 report['owned_fixture_cleanup']='PASS';(ROOT/'tests/v053/vertica-resource-results.json').write_text(json.dumps(report,indent=2)+'\n');print('PASS Vertica bounded COPY10005 rows / independent exact values / quoted Unicode percent / owned cleanup',flush=True)
if __name__=='__main__':
 try:main()
 except BaseException:
  import traceback
  s,_=load();(Path(s['private_dir'])/'resource-error.txt').write_text(traceback.format_exc());print('VERTICA_RESOURCE_FAILED',flush=True);raise SystemExit(1)
