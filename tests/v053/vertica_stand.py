"""Labelled, limited, loopback-only native Vertica fixture; no shared resources."""
import json,os,subprocess,sys
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2];REFERENCE=ROOT/'tests/v053/vertica-reference.json';PRIVATE=ROOT/'tests/v053/.private'
IMAGE='opentext/vertica-k8s@sha256:dd1383aac8db63c9faaca3c0e524c31a143612e4fed6d5ed3708efd277225360'

def docker(*args,input=None,timeout=300):
    p=subprocess.run(['docker',*args],input=input,capture_output=True,timeout=timeout)
    if p.returncode:
        # Docker diagnostics can contain inline TLS keys. Never persist raw output.
        raise RuntimeError('OWNED_VERTICA_DOCKER_OPERATION_FAILED')
    if b'PRIVATE KEY' in p.stdout:
        raise RuntimeError('SENSITIVE_VERTICA_OUTPUT_SUPPRESSED')
    return p.stdout.decode().strip()
def load():
    ref=json.loads(REFERENCE.read_text());path=(ROOT/ref['registry']).resolve()
    assert path.is_relative_to(PRIVATE) and not path.is_symlink()
    state=json.loads(path.read_text());assert state['purpose']=='v053_vertica_isolated' and state['run_id']==ref['run_id'];return state,path
def save(s,p):
    p.write_text(json.dumps(s,indent=2)+'\n');REFERENCE.write_text(json.dumps({k:s[k] for k in ('purpose','run_id','container_id','image','port','server_version','database') if k in s}|{'registry':str(p.relative_to(ROOT)),'protected_resources_touched':False},indent=2)+'\n')
def attest(s):
    info=json.loads(docker('inspect',s['container_id']))[0];assert info['Id']==s['container_id'] and info['Config']['Labels']['dfm.test.run']==s['run_id'];return info
def sql(s,text):
    attest(s)
    return docker('exec','-i','--user','dbadmin',s['container_id'],'/opt/vertica/bin/vsql','-U','dbadmin','-d',s['database'],'-X','-v','ON_ERROR_STOP=1','-At',input=text.encode())
def create():
    if REFERENCE.exists():return load()
    os.umask(0o077);run=uuid4().hex;private=PRIVATE/('vertica_'+run);private.mkdir(parents=True,mode=0o700);registry=private/'registry.json'
    network='dfm_v053_vertica_'+run;docker('network','create','--label','dfm.test.run='+run,network)
    volume='dfm_v053_vertica_'+run;docker('volume','create','--label','dfm.test.run='+run,volume)
    cid=docker('create','--name','dfm_v053_vertica_'+run,'--label','dfm.test.run='+run,'--platform','linux/amd64','--network',network,
        '--memory','3g','--cpus','2','--pids-limit','512','--ulimit','nofile=65536:65536','--user','0:0','-p','127.0.0.1::5433',
        '--mount','type=volume,source='+volume+',target=/data','--mount','type=bind,source='+str(private)+',target=/etc/dfm',
        '--entrypoint','/bin/bash',IMAGE,'-c','exec sleep infinity')
    s={'purpose':'v053_vertica_isolated','run_id':run,'container_id':cid,'network':network,'volume':volume,'image':IMAGE,
        'private_dir':str(private),'database':'dfm_v053','protected_resources_touched':False};save(s,registry);docker('start',cid)
    info=attest(s);port=info['NetworkSettings']['Ports']['5433/tcp'][0];assert port['HostIp']=='127.0.0.1';s['port']=int(port['HostPort']);save(s,registry)
    return s,registry
if __name__=='__main__':
 s,_=create();print('OWNED_VERTICA_CONTAINER '+s['run_id']+' '+str(s['port']))
