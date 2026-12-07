"""Read-only release-tree/evidence/known-fixture-secret verification.

No credentials are emitted. This checks exact known private fixture secrets,
not an unsupported claim to detect every possible sensitive string.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import tomllib
import zipfile

ROOT=Path(__file__).resolve().parents[2]
def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT).decode().strip()
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    expected={'v0.1.0':'3da93cf9290b9f3a3ea47392a6689b689350d003','v0.2.0':'3b5dd468c08d012a32ad1695e405a46ccf627b62',
        'v0.3.0':'8dc9ea31ccb1048805fe4471233c556f6e781c05','v0.4.0':'c946a4b7d0a92548e68cfd68dd3b32b32d713ad0'}
    for tag,wanted in expected.items():assert git('rev-parse',tag+'^{commit}')==wanted
    assert git('branch','--show-current')=='develop/v0.5' and git('rev-parse','HEAD')==expected['v0.4.0']
    assert not git('tag','--list','v0.5.0')
    history=['tests/release_acceptance','tests/ui_scaling','tests/v02','tests/v03','tests/v04','docs/v0.2','docs/v0.3','docs/v0.4']
    assert not git('diff','v0.4.0','--',*history),'Accepted historical artifacts changed'
    old=tomllib.loads(git('show','v0.4.0:uv.lock'));current=tomllib.loads((ROOT/'uv.lock').read_text())
    versions=lambda doc:{p['name']:p['version'] for p in doc['package'] if p['name']!='dataflow-manager'}
    before,after=versions(old),versions(current)
    assert all(after.get(name)==version for name,version in before.items())
    assert set(after)-set(before)=={'duckdb'} and after['duckdb']=='2.0.1'
    paths=[ROOT/p for p in git('ls-files','--cached','--others','--exclude-standard').splitlines()]
    assert all(p.is_relative_to(ROOT) and not p.is_symlink() for p in paths if p.exists())
    secrets=set()
    for reference in ('stand-reference.json','pg14-reference.json'):
        ref=json.loads((ROOT/'tests/v05'/reference).read_text());state=json.loads((ROOT/ref['registry']).read_text())
        private=Path(state['private_dir']);assert private.is_relative_to(ROOT/'tests/integration')
        for name in ('admin_password','test_password'):
            path=private/name
            if path.exists():secrets.add(path.read_bytes().strip())
        for path in private.glob('browser_*/fernet_key'):secrets.add(path.read_bytes().strip())
        for path in private.glob('browser_*/synthetic_source.json'):
            secrets.add(json.loads(path.read_text())['password'].encode())
        assert git('check-ignore',str(private.relative_to(ROOT)))
    assert secrets and all(len(secret)>=16 for secret in secrets)
    public=[p for p in paths if p.is_file()]
    for path in public:
        raw=path.read_bytes()
        assert not any(secret in raw for secret in secrets),'Known fixture secret in public file '+str(path.relative_to(ROOT))
    version=tomllib.loads((ROOT/'pyproject.toml').read_text())['project']['version'];archive_hashes={}
    for suffix in ('-py3-none-any.whl','.tar.gz'):
        archive=ROOT/'dist'/('dataflow_manager-'+version+suffix);archive_hashes[archive.name]=sha(archive)
        if suffix.endswith('.whl'):
            with zipfile.ZipFile(archive) as z:
                for name in z.namelist():
                    assert not any(secret in z.read(name) for secret in secrets),'Known private fixture secret in wheel'
        else:
            with tarfile.open(archive) as t:
                for item in t.getmembers():
                    if item.isfile():assert not any(secret in t.extractfile(item).read() for secret in secrets),'Known private fixture secret in sdist'
    build=json.loads((ROOT/'tests/v05/release-build.json').read_text())
    for path,value in build['python_sha256'].items():assert sha(ROOT/'src'/path)==value
    for path,value in build['assets_sha256'].items():assert sha(ROOT/'frontend/dist'/path)==value
    output={'status':'PASS','stable_release_commits':expected,'stable_tag_objects':{tag:git('rev-parse',tag) for tag in expected},
        'branch':'develop/v0.5','new_release_commit_or_tag_created':False,'accepted_historical_artifacts_unchanged':True,
        'previous_locked_dependency_versions_unchanged':True,'added_dependency':'duckdb==2.0.1',
        'known_private_fixture_secrets_absent_from_public_tree_wheel_sdist':True,'known_secret_values_checked':len(secrets),
        'public_files_checked':len(public),'build_matches_current_source_assets':True,'archive_sha256':archive_hashes,
        'production_sha256':{str(p.relative_to(ROOT)):sha(p) for p in public if str(p.relative_to(ROOT)).startswith(('src/','frontend/src/','migrations/'))}}
    (ROOT/'tests/v05/release-integrity.json').write_text(json.dumps(output,indent=2)+'\n')
    print('PASS stable tags/evidence/dependency locks/source-build hashes/known private fixture secret scan')

if __name__=='__main__':main()
