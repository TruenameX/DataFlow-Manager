"""Known fixture-secret and immutable-baseline checks; never print secret bytes."""
import hashlib
import re
import json
from pathlib import Path
import subprocess
import tarfile
import zipfile
ROOT=Path(__file__).resolve().parents[2]
def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT).decode().strip()
def fixture_secrets():
    secrets=set()
    roots=[ROOT/'tests/v051/.private',ROOT/'tests/v052/.private',ROOT/'tests/v053/.private',ROOT/'.secrets']
    roots += [p for p in (ROOT/'tests/integration').iterdir() if p.is_dir() and p.name.startswith(('.pg14_','.pg18_'))]
    def values(value):
        if isinstance(value,dict):
            for key,v in value.items():
                if key.lower() in {'password','secret_key','access_key','session_token','fernet_key'} and isinstance(v,str) and len(v)>=16:secrets.add(v.encode())
                elif isinstance(v,(dict,list)):values(v)
        elif isinstance(value,list):
            for v in value:values(v)
    for root in roots:
        if not root.exists():continue
        for path in root.rglob('*'):
            if not path.is_file() or path.is_symlink() or 'data' in path.relative_to(root).parts or path.stat().st_size>1048576:continue
            name=path.name.lower()
            if name in {'admin_password','admin-password','test_password','fernet_key'} or path.suffix=='.key':
                value=path.read_bytes().strip()
                if len(value)>=16:secrets.add(value)
            if path.suffix=='.json':
                values(json.loads(path.read_text()))
    assert len(secrets)>10,'SECRET_INPUT_COLLECTION_INCOMPLETE'
    return secrets

def main(output_name="integrity-results.json"):
    old=['tests/v05','tests/v04','tests/v03','tests/v02','tests/release_acceptance','tests/ui_scaling']
    assert not git('diff','--name-only','v0.5.2','--',*old),'BASELINE_EVIDENCE_CHANGED'
    assert not git('diff','--name-only','v0.5.2','--','tests/v051'),'V051_EVIDENCE_CHANGED'
    assert git('diff','--name-only','v0.5.2','--','tests/v052') in {'','tests/v052/test_sdk.py'},'V052_ACCEPTED_EVIDENCE_CHANGED'
    refs={tag:git('rev-parse',tag+'^{}') for tag in ['v0.1.0','v0.2.0','v0.3.0','v0.4.0','v0.5.0','v0.5.1','v0.5.2']}
    assert refs['v0.5.0'].startswith('842dffb') and git('branch','--show-current')=='develop/v0.5.3'
    expected=json.loads((ROOT/'tests/v052/release-integrity.json').read_text())['stable_release_commits']
    assert all(refs[tag]==commit for tag,commit in expected.items()),'STABLE_TAG_CHANGED'
    assert refs['v0.5.2'].startswith('4aef22a') and git('cat-file','-t','v0.5.2')=='tag','RELEASE_BASELINE_IDENTITY'
    secrets=fixture_secrets()
    files=set(git('ls-files','--cached','--others','--exclude-standard').splitlines())
    hits=[]
    def check(label,data):
        if re.search(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----',data) or any(s in data for s in secrets):hits.append(label)
    for name in files:
        path=ROOT/name
        if path.is_file():check(name,path.read_bytes())
    archives=[]
    for path in (ROOT/'dist').glob('*0.5.3.dev0*'):
        archives.append({'path':str(path.relative_to(ROOT)),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
        if path.suffix=='.whl':
            with zipfile.ZipFile(path) as z:
                for name in z.namelist():check('wheel/'+name,z.read(name))
        else:
            with tarfile.open(path) as t:
                for member in t.getmembers():
                    if member.isfile():check('sdist/'+member.name,t.extractfile(member).read())
    assert not hits,'KNOWN_SECRET_IN_PUBLIC_ARTIFACT: '+repr(hits)
    assert len(archives)==2
    output={'status':'PASS','baseline_evidence_unchanged':True,'stable_release_commits':refs,'known_fixture_secrets_checked':len(secrets),
        'public_files_checked':len(files),'known_secret_matches':0,'archives':archives,
        'scope':'Exact known fixture credentials/private keys in Git-visible files, images and unpacked distribution members; not a claim about all conceivable secrets.',
        'push_publication_or_final_tag_performed':False}
    (ROOT/'tests/v053'/output_name).write_text(json.dumps(output,indent=2)+'\n')
    print('PASS immutable baseline evidence / known fixture secrets / distribution scan')
if __name__=='__main__':main()
