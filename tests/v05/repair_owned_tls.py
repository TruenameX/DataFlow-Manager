"""Repair TLS ownership in the stopped, identity-checked v05 container only."""
import io
import json
from pathlib import Path
import subprocess
import tarfile
import sys
sys.path.insert(0,str(Path(__file__).parent))
from refresh_tls import state_for
from tls import write_tls
from uuid import uuid4

def main():
    state,registry,ref,refpath,private=state_for(18)
    cid=state['container_id']
    info=json.loads(subprocess.check_output(['docker','inspect',cid]))[0]
    assert info['Id']==cid and info['Config']['Labels']['dfm.test.run']==state['run_id']
    assert not info['State']['Running']
    # Read the account database from this exact stopped container; no guessed UID.
    raw=subprocess.check_output(['docker','cp',cid+':/etc/passwd','-'])
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        members=archive.getmembers();assert len(members)==1
        accounts=archive.extractfile(members[0]).read().decode().splitlines()
    account=next(line.split(':') for line in accounts if line.startswith('postgres:'))
    uid,gid=int(account[2]),int(account[3])
    ca,cert,key=write_tls(private/('renew_tls_'+uuid4().hex))
    output=io.BytesIO()
    with tarfile.open(fileobj=output,mode='w') as archive:
        for path,name in [(cert,'dfm_metadata_cert.pem'),(key,'dfm_metadata_key.pem')]:
            value=Path(path).read_bytes();item=tarfile.TarInfo(name)
            item.uid=uid;item.gid=gid;item.mode=0o600;item.size=len(value)
            archive.addfile(item,io.BytesIO(value))
    subprocess.run(['docker','cp','-a','-',cid+':/tmp'],input=output.getvalue(),check=True,stdout=subprocess.DEVNULL)
    state['metadata_ca']=str(ca);registry.write_text(json.dumps(state,indent=2)+'\n')
    subprocess.run(['docker','start',cid],check=True,stdout=subprocess.DEVNULL)
    print('PASS owned stopped PG18 TLS ownership repaired')

if __name__=='__main__':main()
