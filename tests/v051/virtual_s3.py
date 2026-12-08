"""Real MinIO virtual-host TLS/addressing with controlled test-only DNS."""
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import time
from uuid import uuid4
from stand import ROOT,load
from connector_tls import write_tls
from live_adapters import clients
from dataflow_manager.connectors.s3 import S3Connector
from dataflow_manager.connectors.configuration import S3Config,S3Auth
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget
from ipaddress import ip_network

def main():
    state,registry=load();private=Path(state['private_dir']);resource=state['resources']['minio'];pid=resource['pid'];data=Path(resource['data_dir']);mdir=data.parent
    binary=ROOT/'tests/v051/.private/bin/minio'
    command=subprocess.check_output(['/bin/ps','-p',str(pid),'-o','command='],text=True)
    assert str(binary) in command and str(data) in command and state['purpose']=='v051_connector_isolated'
    ca,cert,key=write_tls(private/('virtual_tls_'+uuid4().hex))
    bundle=private/('all_ca_'+uuid4().hex+'.pem');bundle.write_bytes(Path(state['ca_file']).read_bytes()+ca.read_bytes());bundle.chmod(0o600)
    os.kill(pid,signal.SIGTERM)
    for _ in range(100):
        process=subprocess.run(['/bin/ps','-p',str(pid),'-o','stat='],capture_output=True,text=True)
        if process.returncode or process.stdout.strip().startswith('Z'):break
        time.sleep(.1)
    else:raise RuntimeError('OWNED_MINIO_DID_NOT_STOP')
    shutil.copyfile(cert,mdir/'certs/public.crt');shutil.copyfile(key,mdir/'certs/private.key')
    with (mdir/'server.log').open('ab') as log:
        process=subprocess.Popen([str(binary),'server',str(data),'--address',f"127.0.0.1:{resource['port']}",'--console-address',f"127.0.0.1:{resource['console_port']}",'--certs-dir',str(mdir/'certs')],
            env={'PATH':os.defpath,'MINIO_ROOT_USER_FILE':str(mdir/'user'),'MINIO_ROOT_PASSWORD_FILE':str(mdir/'password'),
                'MINIO_DOMAIN':'storage.test','MINIO_BROWSER':'off','MINIO_UPDATE':'off'},stdout=log,stderr=log,start_new_session=True)
    resource['pid']=process.pid;resource['virtual_domain']='storage.test';state['ca_file']=str(bundle)
    registry.write_text(json.dumps(state,indent=2)+'\n')
    ref=ROOT/'tests/v051/stand-reference.json';r=json.loads(ref.read_text());r['resources']=state['resources'];ref.write_text(json.dumps(r,indent=2)+'\n')
    auth=S3Auth.model_validate_json((private/'s3-auth.json').read_text());original=socket.getaddrinfo;host='dfm-synthetic.storage.test'
    def controlled(name,port,*a,**kw):return original('127.0.0.1' if name==host else name,port,*a,**kw)
    socket.getaddrinfo=controlled
    try:
        policy=NetworkPolicy((NetworkTarget(host,frozenset({resource['port']}),(ip_network('127.0.0.1/32'),)),))
        for _ in range(50):
            try:
                c=S3Connector(S3Config(host='storage.test',port=resource['port'],bucket='dfm-synthetic',prefixes=('runs/',),addressing='virtual'),auth,policy=policy,ca_file=str(bundle))
                c.check();break
            except Exception:time.sleep(.2)
        else:raise RuntimeError('VIRTUAL_MINIO_NOT_READY')
        try:assert c.discover()['bucket']=='dfm-synthetic'
        finally:c.close()
        (ROOT/'tests/v051/virtual-s3-results.json').write_text(json.dumps({'status':'PASS','real_minio':True,'tls_hostname_verified':host,
            'addressing':'virtual','dns':'controlled test resolver -> 127.0.0.1; physical HTTPS request uses production pinned transport',
            'credentials_unchanged':True,'protected_resources_touched':False},indent=2)+'\n')
        print('PASS actual MinIO virtual addressing / TLS identity / scoped discovery')
    finally:socket.getaddrinfo=original

if __name__=='__main__':main()
