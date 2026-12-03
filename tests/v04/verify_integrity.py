"""Bind final evidence to source/assets and scan outgoing files for fixture secrets."""
import hashlib
import json
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[2]


def main():
    build=json.loads((ROOT/'tests/v04/build.json').read_text())
    live=json.loads((ROOT/'tests/v04/live-results.json').read_text())
    for path,digest in build['python_sha256'].items():
        assert hashlib.sha256((ROOT/'src'/path).read_bytes()).hexdigest()==digest
    for path,digest in live['production_sha256'].items():
        assert hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==digest
    for path,digest in build['assets_sha256'].items():
        assert hashlib.sha256((ROOT/'frontend/dist'/path).read_bytes()).hexdigest()==digest
    assert live['cleanup_errors']==[] and all(live['cleanup'].values())
    assert live['results']['real_browser_e2e_offline_source']=='PASS'
    # Existing credentials/check/policy/browser security must remain byte-identical.
    unchanged=['src/dataflow_manager/security','src/dataflow_manager/services/connection_check.py',
        'src/dataflow_manager/api/browser_security.py','src/dataflow_manager/metadata',
        'tests/v03','tests/v02','tests/ui_scaling','tests/release_acceptance']
    for path in unchanged:
        assert not subprocess.check_output(['git','diff','v0.3.0','--',path],cwd=ROOT)
    secrets=[]
    for path in (ROOT/'tests/integration').glob('.pg18_*/*password'):
        value=path.read_bytes().strip()
        if len(value)>=16:secrets.append(value)
    for path in (ROOT/'tests').glob('spike003_*/synthetic_password'):
        value=path.read_bytes().strip()
        if len(value)>=16:secrets.append(value)
    files=set(subprocess.check_output(['git','diff','--name-only','v0.3.0'],cwd=ROOT).decode().splitlines())
    files.update(subprocess.check_output(['git','ls-files','--others','--exclude-standard'],cwd=ROOT).decode().splitlines())
    scanned=0
    for relative in files:
        path=ROOT/relative
        if not path.is_file():continue
        data=path.read_bytes();assert not any(secret in data for secret in secrets),'SECRET_IN_OUTGOING_FILE'
        scanned+=1
    tags={tag:subprocess.check_output(['git','rev-parse',tag+'^{commit}'],cwd=ROOT).decode().strip() for tag in ('v0.1.0','v0.2.0','v0.3.0')}
    assert tags['v0.3.0'].startswith('8dc9ea3')
    assert tags['v0.1.0']=='3da93cf9290b9f3a3ea47392a6689b689350d003'
    assert tags['v0.2.0']=='3b5dd468c08d012a32ad1695e405a46ccf627b62'
    assert not subprocess.check_output(['git','tag','--list','v0.4.0'],cwd=ROOT).strip()
    result={'status':'PASS','python_and_frontend_source_match_live':True,'python_and_static_match_wheel_build':True,
        'prior_security_and_metadata_unchanged':True,'outgoing_files_scanned':scanned,'known_fixture_secrets_checked':len(secrets),
        'secret_matches':0,'stable_tags':tags,'v04_release_tag_created':False,'push_or_publication':False}
    (ROOT/'tests/v04/integrity.json').write_text(json.dumps(result,indent=2)+'\n')
    (ROOT/'tests/v04/changed-files.txt').write_text('\n'.join(sorted(files))+'\n')
    print('PASS final source/build/live/secret/tag integrity')


if __name__=='__main__':main()
