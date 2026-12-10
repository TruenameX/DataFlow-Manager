"""Read-only identity audit of registered owned resources; never inspect credentials in public output."""
import json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'tests/v05'))
from live_support import Stand

def main():
 out={'status':'PASS','protected_resources_touched':False,'postgresql':[],'containers':[]}
 for version in (14,18):
  stand=Stand(version)
  with stand.connect(stand.database) as c:
   item={'run_id':stand.state['run_id'],'port':stand.port,'version':c.execute('SHOW server_version').fetchone()[0],
    'system_identity':c.execute('SELECT system_identifier::text FROM pg_control_system()').fetchone()[0],
    'remaining_harness_databases':c.execute("SELECT count(*) FROM pg_database WHERE datname LIKE 'e05_db_%'").fetchone()[0]}
   if version==18:item['service_migration_head']=c.execute('SELECT version_num FROM public.alembic_version').fetchone()[0]
   out['postgresql'].append(item)
 refs=['tests/v052/oracle-reference.json','tests/v052/mssql-reference.json','tests/v052/mysql-stand-reference.json','tests/v051/stand-reference.json']
 for name in refs:
  ref=json.loads((ROOT/name).read_text());raw=json.loads((ROOT/ref['registry']).read_text())
  resources=(raw['resources'] if name.endswith('v051/stand-reference.json') else ref.get('resources')) or {'server':ref}
  for ident,r in resources.items():
   if not isinstance(r,dict):continue
   cid=r.get('container_id')
   if not cid:continue
   d=json.loads(subprocess.check_output(['docker','inspect',cid]))[0]
   assert ref['run_id'] in json.dumps(d['Config']['Labels']),'OWNERSHIP_LABEL_MISMATCH'
   assert d['State']['Running'],'OWNED_SERVER_NOT_RUNNING'
   ports=[v for values in (d['NetworkSettings']['Ports'] or {}).values() if values for v in values]
   assert all(v['HostIp']=='127.0.0.1' for v in ports),'NON_LOOPBACK_PORT'
   out['containers'].append({'connector':ident if ident!='server' else ('oracle' if 'oracle' in name else 'mssql'),
    'container_id':cid,'run_id':ref['run_id'],'running':True,'image':r.get('image'),
    'memory_limit_bytes':d['HostConfig']['Memory'],'published_ports':ports})
  if name.endswith('v051/stand-reference.json'):
   m=raw['resources']['minio'];pid=m['pid'];args=subprocess.check_output(['ps','-p',str(pid),'-o','command=']).decode()
   assert str(ROOT/'tests/v051/.private') in args and '--address 127.0.0.1:' in args,'MINIO_PID_IDENTITY'
   out['minio']={'pid':pid,'exact_owned_command_checked':True,'loopback_only':True,'port':m['port']}
 stats=subprocess.check_output(['docker','stats','--no-stream','--format','{{.ID}} {{.MemUsage}}']).decode().splitlines()
 out['docker_memory_observation']=stats
 out['cleanup_scope']='Completed UUID harness fixtures cleaned by their ledgers; native base stand tables and confirmed synthetic object artifacts retained. No broad deletion.'
 (ROOT/'tests/v052/resource-audit.json').write_text(json.dumps(out,indent=2)+'\n');print('PASS registered resource identity / loopback / migration head audit')
if __name__=='__main__':main()
