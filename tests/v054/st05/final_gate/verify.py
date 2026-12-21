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
assert items == manifest['sha256']
candidate = sha(json.dumps(items,sort_keys=True,separators=(',',':')).encode())
assert candidate == manifest['candidate'] == '8838e474ee5b18e5bfd6f37976f5deb40c37dee6022cca91004dd3148cb05bb6'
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
assert sha(content(preview)) == read(gate/'checks.json')['preview']
for k,v in read(gate/'SHA256.json').items():
    assert sha(content(k)) == v
print(json.dumps(dict(candidate=candidate,inputs=len(items),ST05=len(old),ST05_C=len(closure),
                      originals=len(snapshots),status='PASS'),indent=2))
