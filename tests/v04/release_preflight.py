"""Validate stable version against accepted development evidence before release."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tomllib
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2]


def git(*args):
    return subprocess.check_output(['git',*args],cwd=ROOT)


def development_text(path):
    value=(ROOT/path).read_text()
    if path=='pyproject.toml':return value.replace('version = "0.4.0"','version = "0.4.0.dev0"',1)
    if path=='uv.lock':return value.replace('name = "dataflow-manager"\nversion = "0.4.0"','name = "dataflow-manager"\nversion = "0.4.0.dev0"',1)
    if path in ('frontend/package.json','frontend/package-lock.json'):
        value=value.replace('  "version": "0.4.0",','  "version": "0.4.0-dev.0",',1)
        if path.endswith('package-lock.json'):
            value=value.replace('      "version": "0.4.0",','      "version": "0.4.0-dev.0",',1)
        return value
    if path=='src/dataflow_manager/main.py':return value.replace('version="0.4.0"','version="0.4.0.dev0"',1)
    if path=='frontend/src/app/App.tsx':return value.replace('<span>v0.4.0</span>','<span>v0.4.0-dev.0</span>',1)
    if path=='frontend/src/features/Settings.tsx':return value.replace('DataFlow Manager 0.4.0 ·','DataFlow Manager 0.4.0-dev.0 ·',1)
    return value


def main():
    baseline=json.loads((ROOT/'tests/v04/release-baseline.json').read_text())
    for path,digest in baseline.items():
        assert hashlib.sha256(development_text(path).encode()).hexdigest()==digest,path
    live=json.loads((ROOT/'tests/v04/live-results.json').read_text())
    changes=[]
    for path,digest in live['production_sha256'].items():
        raw=(ROOT/path).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=digest:
            assert path in baseline,path
            assert hashlib.sha256(development_text(path).encode()).hexdigest()==digest,path
            changes.append(path)
    assert len(changes)==3
    build=json.loads((ROOT/'tests/v04/release-build.json').read_text())
    assert build['status']=='PASS'
    for path,digest in build['python_sha256'].items():
        assert hashlib.sha256((ROOT/'src'/path).read_bytes()).hexdigest()==digest,path
    for path,digest in build['assets_sha256'].items():
        assert hashlib.sha256((ROOT/'frontend/dist'/path).read_bytes()).hexdigest()==digest,path
    assert tomllib.loads((ROOT/'pyproject.toml').read_text())['project']['version']=='0.4.0'
    assert json.loads((ROOT/'frontend/package.json').read_text())['version']=='0.4.0'
    frontend=json.loads((ROOT/'tests/v04/release-frontend.json').read_text())
    assert frontend['numPassedTests']==55 and frontend['numFailedTests']==0
    suites=ET.parse(ROOT/'tests/v04/release-backend.xml').getroot().findall('testsuite')
    assert sum(int(s.attrib['tests']) for s in suites)==118
    assert all(int(s.attrib.get(k,0))==0 for s in suites for k in ('failures','errors','skipped'))
    assert len(re.findall(r'^\| AC\d+ .*\| PASS \|', (ROOT/'tests/v04/ACCEPTANCE.md').read_text(),re.M))==22
    for path in ('tests/v03','tests/v02','tests/ui_scaling','tests/release_acceptance','src/dataflow_manager/security','src/dataflow_manager/metadata','src/dataflow_manager/services/connection_check.py','src/dataflow_manager/api/browser_security.py'):
        assert not git('diff','v0.3.0','--',path),path
    secrets=[]
    for path in list((ROOT/'tests/integration').glob('.pg18_*/*password'))+list((ROOT/'tests').glob('spike003_*/synthetic_password')):
        value=path.read_bytes().strip()
        if len(value)>=16:secrets.append(value)
    files=set(git('ls-files').decode().splitlines())|set(git('ls-files','--others','--exclude-standard').decode().splitlines())
    scanned=0
    for path in files:
        p=ROOT/path
        if not p.is_file():continue
        assert not any(part.startswith('.pg18_') or part in ('node_modules','.secrets','.uv-cache') for part in p.relative_to(ROOT).parts)
        assert p.suffix not in ('.key','.dump','.backup')
        if p.suffix=='.pem':
            assert path=='tests/spike003_86d346a49a7e493a8e200143e77f401d/ca.pem'
            assert p.read_bytes()==git('show','v0.3.0:'+path)
            assert p.read_bytes().startswith(b'-----BEGIN CERTIFICATE-----')
        assert p.name!='.env'
        assert not any(secret in p.read_bytes() for secret in secrets),'SECRET_IN_RELEASE_TREE'
        scanned+=1
    # Inspect unpushed ancestor blobs, including files deleted before this tree.
    commits=git('rev-list','HEAD','^8ac9bd27729c51abaccf9c95fd51fb5344e7e67d').decode().splitlines()
    blobs=set()
    for commit in commits:
        for line in git('ls-tree','-r',commit).splitlines():
            meta,_,path=line.partition(b'\t');fields=meta.split()
            if fields[1]==b'blob':blobs.add(fields[2].decode())
    for blob in blobs:
        data=git('cat-file','blob',blob)
        assert not any(secret in data for secret in secrets),'SECRET_IN_OUTGOING_HISTORY'
    old=json.loads((ROOT/'tests/v04/accepted-development-integrity.json').read_text())['stable_tags']
    for tag,commit in old.items():assert git('rev-parse',tag+'^{commit}').decode().strip()==commit
    report={'status':'PASS','phase':'before_release_commit','version':'0.4.0','acceptance':'22/22 PASS',
        'runtime_changes_from_accepted_live':'version strings only','changed_production_files':changes,
        'metadata_files_verified':len(baseline),'release_frontend_passed':55,'release_backend_passed':118,
        'release_build':'release-build.json','preserved_development_build':'accepted-development-build.json',
        'files_scanned':scanned,'outgoing_ancestor_commits_scanned':len(commits),'history_blobs_scanned':len(blobs),
        'known_fixture_secrets_checked':len(secrets),'secret_matches':0,'stable_tags_preserved':old,
        'authorized_push_refs':['refs/heads/develop/v0.4','refs/tags/v0.4.0']}
    (ROOT/'tests/v04/release-preflight.json').write_text(json.dumps(report,indent=2)+'\n')
    print('PASS stable version/build/tests/secrets/outgoing history and prior tags')


if __name__=='__main__':main()
