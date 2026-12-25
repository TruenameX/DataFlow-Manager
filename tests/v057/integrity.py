"""Preserve the previous project manifest algorithm and include the separate gateway tree."""
from pathlib import Path
import hashlib,json,subprocess,sys
def sha(p):
    p=Path(p)
    assert p.is_file() and not p.is_symlink()
    return hashlib.sha256(p.read_bytes()).hexdigest()

paths=subprocess.check_output(['git','ls-files','-co','--exclude-standard','-z','--','src','frontend',
    'migrations','scripts','alembic.ini','pyproject.toml','uv.lock','gateway']).decode().split('\0')
files={p:sha(p) for p in sorted(set(paths)) if p}
candidate=hashlib.sha256(json.dumps(files,sort_keys=True,separators=(',',':')).encode()).hexdigest()
manifest=dict(candidate=candidate,sha256=files,packages={str(f):sha(f) for f in [
    Path('dist/dataflow_manager-0.5.7.dev0-py3-none-any.whl'),Path('dist/dataflow_manager-0.5.7.dev0.tar.gz')]})
path=Path('tests/v057/integrity.json')
if sys.argv[1:]==['--record']:
    path.write_text(json.dumps(manifest,indent=2)+'\n')
assert json.loads(path.read_text())==manifest
print(candidate,len(files))
