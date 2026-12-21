"""Fingerprint product, locked build inputs and pre-ST05 tests. Keep editorial state separate."""
if not __debug__:
    raise RuntimeError('Assertions required for ST05')
import hashlib, json, subprocess
from pathlib import Path
out=Path(__file__).parent/'CANDIDATE_MANIFEST.json'
def git(*args):
    return subprocess.check_output(['git','--no-optional-locks',*args]).decode().splitlines()
def digest(data):
    return hashlib.sha256(data).hexdigest()
files=git('ls-files')+git('ls-files','--others','--exclude-standard','--','src','tests/v054')
items={f:digest(Path(f).read_bytes()) for f in sorted(files) if not f.startswith('tests/v054/st05/') and f.startswith(('src/','tests/','frontend/','scripts/','migrations/','uv.lock','pyproject.toml','alembic.ini'))}
candidate=digest(json.dumps(items,sort_keys=True,separators=(',',':')).encode())
old=json.loads(Path('tests/v054/resource-results.json').read_text())
state=json.loads(out.read_text())
key='src/dataflow_manager/security/resource_limits.py'
if 'initial' not in state:
    assert all(state['sha256'][f]==v for f,v in old['scan']['files'].items())
    assert {k for k in set(items)|set(state['sha256']) if items.get(k)!=state['sha256'].get(k)}=={key}
    state['initial']={'candidate':state['candidate'],'changed_after_initial':key,'initial_sha256':state['sha256'][key]}
    state['sha256']=items
    state['candidate']=candidate
    state['scope']='Sorted SHA256 by relative path, JSON compact sorted keys. ST05 harness/evidence and editorial documents tracked separately.'
    out.write_text(json.dumps(state,indent=2)+'\n')
assert state['candidate']==candidate and state['sha256']==items
print(candidate,len(items))
