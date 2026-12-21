"""One-off B inventory, only the registered synthetic ST06 session."""
import json, hashlib, subprocess
from http.client import HTTPConnection
from pathlib import Path
from uuid import UUID
here=Path(__file__).resolve().parent
old=here.parent/'st06'
sid='5da9f03ec34e47188a342555ade434f1'
op=here.parent/'completion'/('operation-'+sid)
def read(p):return json.loads(p.read_bytes())
assert read(old/'admission')==sid and read(op/'ready')['port']==56304
def get(path):
    c=HTTPConnection('127.0.0.1',56304,timeout=5)
    try:
        c.request('GET','/api/v1/'+path)
        resp=c.getresponse()
        assert resp.status==200
        return json.loads(resp.read())
    finally:c.close()
def inventory():
    pipelines=get('pipelines')
    assert set(p['id'] for p in pipelines)==set(read(op/'fixtures')['pipelines']) and len(pipelines)==2
    assert not get('execution/runs') and not get('execution/permissions')
    graphs=[]
    for p in pipelines:
        assert p['revision']==2 and p['latest_version']==1 and p['updated_at'].startswith('2026-12-20T07:39:')
        path='pipelines/'+str(UUID(p['id']))
        draft=get(path)
        v=get(path+'/versions/1')
        assert v['definition']==draft['definition']
        graphs.append({k:draft[k] for k in ('id','name','layout','definition','latest_version','revision')})
    con=get('connections')
    assert len(con)==3 and {x['name'] for x in con}=={'ST06 Input','ST06 Output','FG04 local'}
    snapshots={}
    for x in con:
        assert x['revision']==x['created_at']
        rows=get('connections/'+str(UUID(x['source_id']))+'/snapshots')
        assert len(rows)==(2 if x['connector_id']=='local_fs' else 1)
        assert all(r['collected_at'].startswith('2026-12-20T07:39:') for r in rows)
        snapshots[x['name']]=[r['id'] for r in rows]
    base=Path(read(op/'intent')['base'])/'files'
    assert base.resolve()==base and base.parent.name.startswith('dfm-st06-'+sid+'-')
    expected={'input.csv','zz-limit.csv','partitioned/year=2026/part.parquet'}|{'people.'+f for f in read(op/'fixtures')['formats']}
    assert all(not f.is_symlink() for f in base.rglob('*'))
    assert {str(f.relative_to(base)) for f in base.rglob('*') if f.is_file()}==expected
    assert (base/'input.csv').read_bytes()==b'id,name\n1,alpha\n2,beta\n3,gamma\n'
    return dict(session=sid,pipelines=graphs,snapshots=snapshots,grants=0,runs=0,
        files={f:hashlib.sha256((base/f).read_bytes()).hexdigest() for f in expected})
data=inventory()
for kind in ('sql','files'):
    data[kind]=json.loads(subprocess.check_output([old/'uat',kind]))['status']
    assert data[kind]=='EMPTY'
out=here/'B-synthetic.json'
with out.open('x') as stream:json.dump(data,stream,indent=2,sort_keys=True)
assert read(out)==data==dict(inventory(),sql='EMPTY',files='EMPTY')
print('B inventory and saved graph comparison PASS')
