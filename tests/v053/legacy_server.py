"""Resume only the two persistent test servers recorded at the v053 checkpoint."""
import json, subprocess, sys
from pathlib import Path
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'tests/v052'))
ident,action=sys.argv[1:]
assert ident in ('oracle','mssql') and action in ('start','stop')
stand=__import__(ident+'_stand')
s,path=stand.load()
registered=next(item for item in json.loads((root/'tests/v053/resource-profiles.json').read_text())['stopped'] if item['connector']==ident)
cid=s['container_id']
def inspect():
    d=json.loads(subprocess.check_output(['docker','inspect',cid]))[0]
    assert cid==registered['container_id']==d['Id']
    assert registered['run_id']==s['run_id']==d['Config']['Labels']['dfm.test.run']
    assert not d['HostConfig'].get('Tmpfs') and d['Config']['Image']==s['image']
    return d
d=inspect()
if action=='start':
    if not d['State']['Running']:subprocess.run(['docker','start',cid],check=True,capture_output=True)
    binding,=inspect()['NetworkSettings']['Ports'][{'oracle':'2484/tcp','mssql':'1433/tcp'}[ident]]
    assert binding['HostIp']=='127.0.0.1' and int(binding['HostPort'])!=5432
    s['port']=int(binding['HostPort'])
    path.write_text(json.dumps(s,indent=2)+'\n')
    print(ident,s['port'])
elif d['State']['Running']:
    subprocess.run(['docker','stop','-t','100',cid],check=True,capture_output=True)
    assert not inspect()['State']['Running']
