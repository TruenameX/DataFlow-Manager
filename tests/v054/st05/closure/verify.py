"""Read-only integrity check from repository root. No project imports."""
from pathlib import Path
import subprocess, hashlib, json
d=Path('tests/v054/st05')
def read(name): return json.loads((d/name).read_bytes())
def sha(data): return hashlib.sha256(data).hexdigest()
def git(*args): return subprocess.check_output(['git','--no-optional-locks',*args]).decode().splitlines()
def digest(f):
    p=Path(f)
    assert not p.is_absolute() and p.resolve()==Path.cwd()/p and '..' not in p.parts
    return sha(p.read_bytes())
def total(o): return sha(json.dumps(o,sort_keys=True,separators=(',',':')).encode())
assert __debug__
m=read('CANDIDATE_MANIFEST.json')
files=git('ls-files')+git('ls-files','--others','--exclude-standard','--','src','tests/v054')
items={f:digest(f) for f in sorted(files) if not f.startswith('tests/v054/st05/') and f.startswith(('src/','tests/','frontend/','scripts/','migrations/','uv.lock','pyproject.toml','alembic.ini'))}
assert items==m['sha256'] and total(items)==m['candidate']=='8838e474ee5b18e5bfd6f37976f5deb40c37dee6022cca91004dd3148cb05bb6'
a=items.copy()
k=m['initial']['changed_after_initial']
a[k]=m['initial']['initial_sha256']
assert total(a)==m['initial']['candidate'] and a[k]!=items[k]
assert all(a[f]==s for f,s in read('../resource-results.json')['scan']['files'].items())
e=read('EVIDENCE_SHA256.json')['sha256']
changed={f:digest(f) for f,s in e.items() if digest(f)!=s}
assert set(changed)<= {str(d/'preview.py')}
print(json.dumps(dict(A=total(a),B=total(items),inputs=len(items),delta=k,evidence=len(e),changed=changed,original_preview=e[str(d/'preview.py')],assignment=digest('DFM_v0.5.4_ST05-C_Codex.md')),indent=2))

# Post-closure checks are optional before the first snapshot exists.
c=d/'closure'
if (c/'after.json').exists():
    import ast, collections
    before=read('closure/before.json')
    after=read('closure/after.json')
    assert before['changed']=={} and before['B']==after['B']==total(items)
    assert before['assignment']==after['assignment']==digest('DFM_v0.5.4_ST05-C_Codex.md')
    assert digest(str(c/'preview.before.txt'))==before['original_preview']==e[str(d/'preview.py')]
    assert changed==after['changed'] and read('closure/isolation.json')['preview']==changed[str(d/'preview.py')]
    for node in ast.parse((d/'preview.py').read_text()).body:
        if isinstance(node,ast.Assign) and getattr(node.targets[0],'id',None)=='PINS':
            pins=ast.literal_eval(node.value)
    assert len(pins)==3 and all(items[path]==pin for path,pin in pins.values())
    def table(p):
        return [[v.strip() for v in x.strip('|').split('|')] for x in p.read_text().splitlines() if x.startswith('| MEM-')]
    original=table(Path('DFM_v0.5.4_ST05-C_Codex.md'))
    final=table(c/'MEM_RECONCILIATION_FINAL.md')
    assert len(original)==len(final)==50
    for i,(o,f) in enumerate(zip(original,final),1):
        assert len(f)==7 and f[0]==f'MEM-{i:02}' and f[:2]==o[:2] and f[2]==o[2 if i<=35 else 3]
    assert collections.Counter(r[5] for r in final)=={'PASS':35,'BLOCKED':5,'NOT VERIFIED':1,'PARTIAL':9}
    for path in ('ETL_RESULTS','FAULT_RESULTS','BROWSER_RESULTS','INTEGRATION_RESULTS','FINAL_REGRESSION'):
        assert read(path+'.json')['candidate']==total(items)
    storage=read('STORAGE_RESULTS.json')
    assert storage['candidate']==total(a) and storage['passed']==28
    assert sum(r['preview_exact'] for v in storage['storage'].values() for r in v['formats'].values())==28
    it=read('INTEGRATION_RESULTS.json')
    assert it['integration_execution_candidate']==total(a) and it['integration']['pytest_summary']==['22 passed']
    assert len(read('ETL_RESULTS.json')['runs'])==18
    r=read('FINAL_REGRESSION.json')
    assert sum(r['passed_by_test'].values())==1589
    whl=next(v for k,v in r['packages'].items() if k.endswith('.whl'))
    assert read('BROWSER_RESULTS.json')['installed_wheel']==whl['sha256']
    post=r['after_documentation']
    assert post['runtime_and_assets_identical'] and post['wheel_smoke']=='PASS'
    assert sorted(post['differences_from_playwright_wheel'])==['dataflow_manager-0.5.4.dev0.dist-info/'+s for s in ('METADATA','RECORD')]
    assert all(v['sha256']==read('../resource-results.json')['prior_st04a'][k] for k,v in read('closure/peak_extract.json').items())
    assert read('closure/structural.json')['candidate']==total(items)
    if (c/'SHA256.json').exists():
        assert all(digest(f)==h for f,h in read('closure/SHA256.json').items())
