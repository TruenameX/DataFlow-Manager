"""Read-only acceptance integrity and secret cross-check, aggregate output only."""
import hashlib
import json
from pathlib import Path
import subprocess
import tomllib

ROOT=Path(__file__).resolve().parents[2]
def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT)
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
old='v0.2.0'
assert git('rev-parse','v0.1.0^{commit}').decode().strip()=='3da93cf9290b9f3a3ea47392a6689b689350d003'
assert git('rev-parse','v0.2.0^{commit}').decode().strip().startswith('3b5dd46')
assert git('cat-file','-t','v0.2.0').strip()==b'tag'
assert not git('diff','--name-only',old,'--','tests/v02','tests/ui_scaling','tests/release_acceptance','tests/RELEASE_AC_MATRIX.md').strip()
security=[]
for path in (ROOT/'src/dataflow_manager/security').glob('*.py'):
 name=str(path.relative_to(ROOT));assert git('show',old+':'+name)==path.read_bytes();security.append(name)
previous=tomllib.loads(git('show',old+':pyproject.toml').decode())
current=tomllib.loads((ROOT/'pyproject.toml').read_text())
assert previous['project']['dependencies']==current['project']['dependencies']
for migration in ['0001_data_sources.py','0002_host_policy.py']:
 path='migrations/versions/'+migration;assert git('show',old+':'+path)==(ROOT/path).read_bytes()
ref=json.loads((ROOT/'tests/v03/stand-reference.json').read_text());state=json.loads((ROOT/ref['registry']).read_text());private=Path(state['private_dir'])
assert private.parent==ROOT/'tests/integration' and private.name=='.pg18_'+state['run_id'] and not private.is_symlink()
secret_files=[private/name for name in ['admin_password','prep_password','test_password']]+[ROOT/'tests/spike003_86d346a49a7e493a8e200143e77f401d/synthetic_password']+list(private.glob('metadata*/*.key'))
secrets=[p.read_bytes().strip() for p in secret_files if p.is_file()]
secrets=[s for s in secrets if len(s)>=16]
changed=set(git('diff','--name-only',old).decode().splitlines())|set(git('ls-files','--others','--exclude-standard').decode().splitlines())
checked=0
for name in changed:
 path=ROOT/name
 if not path.is_file():continue
 data=path.read_bytes();assert all(s not in data for s in secrets),'SECRET_MATCH_IN_OUTGOING_FILE';checked+=1
live=json.loads((ROOT/'tests/v03/live-results.json').read_text())
assert all(value=='PASS' for value in live['results'].values())
assert live['cleanup_errors']==[] and live['cleanup']['pg18']=='exited' and live['cleanup']['pg14']=='stopped'
assert all(digest(ROOT/name)==value for name,value in live['production_sha256'].items())
build=json.loads((ROOT/'tests/v03/build.json').read_text())
assert build['wheel_python_matches']
assert all(digest(ROOT/'src'/name)==value for name,value in build['python_sha256'].items())
frontend=json.loads((ROOT/'tests/v03/frontend-results.json').read_text());assert frontend['numPassedTests']==38 and not frontend['numFailedTests']
result={'status':'PASS','stable_tags_preserved':True,'accepted_evidence_unchanged':True,'legacy_security_modules_unchanged':security,'backend_dependencies_unchanged':True,'old_migrations_unchanged':True,'outgoing_files_scanned':checked,'private_credential_values_checked':len(secrets),'credential_matches':0,'live_source_hashes_match':True,'wheel_python_hashes_match':True,'git_commit_tag_push_v03':False}
(ROOT/'tests/v03/integrity.json').write_text(json.dumps(result,indent=2)+'\n')
print('PASS stable tags/evidence/security/dependencies/source hashes/outgoing credential cross-check')
