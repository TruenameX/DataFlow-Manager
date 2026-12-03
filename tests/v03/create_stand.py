"""Provision one new registered disposable PG18 using the existing gated factory.

This never selects an existing container/volume/database. The factory uses a new
UUID and the pinned image; migrations and TLS changes apply only to that UUID.
"""
import importlib.util
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'))
spec=importlib.util.spec_from_file_location('stand_factory',ROOT/'tests/integration/isolated_pg18.py')
factory=importlib.util.module_from_spec(spec);spec.loader.exec_module(factory)
from e2e_concurrent_snapshot import write_ephemeral_tls


def main():
    os.umask(0o077)
    registry=factory.main(revision='0003_metadata_snapshots')
    state=json.loads(registry.read_text())
    private=Path(state['private_dir'])
    ca,cert,key=write_ephemeral_tls(private/'metadata_tls')
    cid=state['container_id']
    info=json.loads(factory.docker('inspect',cid))[0]
    assert info['Config']['Labels']['dfm.test.run']==state['run_id']
    assert info['Id']==cid and state['host_port']!=5432
    for source,dest in [(cert,'/tmp/dfm_metadata_cert.pem'),(key,'/tmp/dfm_metadata_key.pem')]:
        factory.docker('cp',str(source),cid+':'+dest)
        factory.docker('exec','--user','root',cid,'chown','postgres:postgres',dest)
        factory.docker('exec','--user','root',cid,'chmod','600',dest)
    for statement in ["ALTER SYSTEM SET ssl_cert_file='/tmp/dfm_metadata_cert.pem'", "ALTER SYSTEM SET ssl_key_file='/tmp/dfm_metadata_key.pem'", "ALTER SYSTEM SET ssl=on", 'SELECT pg_reload_conf()']:
        factory.sql(cid,state['admin_role'],'postgres',statement)
    state.update(metadata_ca=str(ca),metadata_revision='0003_metadata_snapshots',purpose='v03_metadata_isolated',tls=True)
    registry.write_text(json.dumps(state,indent=2)+'\n')
    (ROOT/'tests/v03/stand-reference.json').write_text(json.dumps({'registry':str(registry.relative_to(ROOT)),'run_id':state['run_id'],'container_id':cid,'host_port':state['host_port'],'purpose':'new isolated v03 service/PG18 target','protected_resources_touched':False},indent=2)+'\n')
    print('PASS new registered v03 PG18 migrated/TLS configured')

if __name__=='__main__':
    try:main()
    except Exception as error:
        print('STAND_FAILED',type(error).__name__,file=sys.stderr);sys.exit(1)
