"""Read-only ST05-F verification. Use -ISB from the project root."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

if not __debug__ or not sys.flags.isolated or not sys.flags.no_site:
    raise SystemExit(77)
d = Path('tests/v054/st05')
gate = d/'final_gate'
def sha(data):
    return hashlib.sha256(data).hexdigest()

def content(path):
    path = Path(path)
    assert not path.is_absolute() and '..' not in path.parts
    assert path.resolve(strict=True) == Path.cwd()/path and path.is_file()
    return path.read_bytes()

def read(path):
    return json.loads(content(path))

def git(*args):
    return subprocess.check_output(['/usr/bin/git','--no-optional-locks',*args]).decode().splitlines()

manifest = read(d/'CANDIDATE_MANIFEST.json')
files = git('ls-files') + git('ls-files','--others','--exclude-standard','--','src','tests/v054')
keys = {f for f in files if f.startswith(('src/','tests/','frontend/','scripts/','migrations/',
        'uv.lock','pyproject.toml','alembic.ini')) and not f.startswith('tests/v054/st05/')}
assert keys == set(manifest['sha256'])
items = {k:sha(content(k)) for k in keys}
delta = read(d/'st06/UAT-001-candidate.json')
assert sha(content(d/'CANDIDATE_MANIFEST.json'))=='69484f7e37b7a22a097ce41bde1327862e0dd85426063d27c2cd8cb6e80da991'
assert manifest['candidate']==delta['base']=='8838e474ee5b18e5bfd6f37976f5deb40c37dee6022cca91004dd3148cb05bb6'
assert set(delta['changed'])=={'frontend/src/styles/console.css','frontend/src/features/pipelines/Designer.tsx'}
assert items == manifest['sha256'] | delta['changed']
assert all(sha(content(k))==v for k,v in delta['tests'].items())
assert not git('ls-files','--others','--exclude-standard','--','frontend/src')
candidate = sha(json.dumps(items,sort_keys=True,separators=(',',':')).encode())
assert candidate==delta['candidate']=='ec09362fab5c954f389eb466cd3495a9ff0a785d7689fa9d0222c217bc8403bb'
assert git('rev-parse','HEAD') == ['49f82c17e931b6d1d59cc842f6dec83191e78ec4']
assert git('branch','--show-current') == ['develop/v0.5.4']
assert not git('diff','--cached','--name-only')
old = read(d/'EVIDENCE_SHA256.json')['sha256']
closure = read(d/'closure/SHA256.json')
preview = str(d/'preview.py')
assert sha(content(d/'closure/preview.before.txt')) == old[preview]
snapshots = {str(f.relative_to(gate/'original'))[:-4]:f for f in (gate/'original').rglob('*.txt')}
assert len(snapshots)==9
for name, path in snapshots.items():
    assert sha(content(path)) == (closure if name==preview else old)[name]
assert all(sha(content(k)) == v for k,v in old.items() if k not in snapshots)
assert all(sha(content(k)) == v for k,v in closure.items() if k != preview)
current = d/'completion'
before = {str(f.relative_to(current/'before'))[:-4]:f
          for f in (current/'before').rglob('*.txt')}
assert len(before)==10
prior = read(gate/'SHA256.json')
assert before.keys() <= prior.keys()
assert sha(content(before[preview]))==read(gate/'checks.json')['preview']
for k,v in prior.items():
    assert sha(content(before.get(k,k)))==v, k
pins = read(current/'SHA256.json')
assert before.keys() <= pins.keys()
for k,v in pins.items():
    assert sha(content(k))==v, k
fg = d/'fg04'
previous = read(fg/'previous.json')
for k in ('preview','verify','recovery','test_completion'):
    saved = fg/(k+'.before.txt')
    assert sha(content(saved))==previous[str((d if k=='preview' else current)/(k+'.py'))]
assert read(current/'gate.json')['preview']==sha(content(fg/'preview.before.txt'))
retry = d/'fg04b'
first = read(retry/'previous.json')
for k in ('preview','verify','recovery'):
    saved = retry/(k+'.before.txt')
    assert sha(content(saved))==first[str((d if k=='preview' else current)/(k+'.py'))]
assert read(fg/'gate.json')['preview']==sha(content(retry/'preview.before.txt'))
fix = d/'fg04c'
executed = read(fix/'previous.json')
for k in ('preview','verify'):
    saved = fix/(k+'.before.txt')
    assert sha(content(saved))==executed[str((d if k=='preview' else current)/(k+'.py'))]
checks = read(retry/'gate.json')
assert checks['preview']==sha(content(fix/'preview.before.txt')) and checks['status']=='PASS'
checks = read(fix/'gate.json')
assert checks['preview']==sha(content(preview)) and checks['status']=='PASS'
assert checks['positive']==7 and len(checks['negative'])==49 and not checks['audit_violations']
print(json.dumps(dict(candidate=candidate,inputs=len(items),ST05=len(old),ST05_C=len(closure),
                      originals=len(snapshots),FG=len(prior),completion=len(pins),status='PASS'),indent=2))
