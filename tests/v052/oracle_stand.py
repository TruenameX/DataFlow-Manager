"""Owned official Oracle Free fixture. Does not touch any PostgreSQL resource."""
from datetime import datetime,timedelta,timezone
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[2]
PRIVATE=ROOT/'tests/v052/.private'
REFERENCE=ROOT/'tests/v052/oracle-reference.json'
IMAGE='container-registry.oracle.com/database/free@sha256:2b54beb4e3cfd0434918c2e43bc1f88da78ecc5e9c16fc7d8bbeb62ecbb62e11'
FULL_IMAGE='container-registry.oracle.com/database/free@sha256:57ef89afd4d84f24515ddb74dd381edda7bdd85088d03008990ef686caecd998'


def docker(*args,input=None,timeout=60):
    result=subprocess.run(['docker',*args],input=input,capture_output=True,timeout=timeout)
    if result.returncode:raise RuntimeError('OWNED_ORACLE_DOCKER_OPERATION_FAILED')
    return result.stdout.decode()


def load():
    ref=json.loads(REFERENCE.read_text());registry=ROOT/ref['registry'];assert registry.is_relative_to(PRIVATE)
    state=json.loads(registry.read_text());assert state['purpose']=='v052_oracle_isolated' and state['run_id']==ref['run_id']
    info=json.loads(docker('inspect',state['container_id']))[0]
    assert info['Id']==state['container_id'] and info['Config']['Labels']['dfm.test.run']==state['run_id']
    return state,registry


def create():
    if REFERENCE.exists():raise RuntimeError('REUSE_EXISTING_OWNED_ORACLE')
    os.umask(0o077);run=uuid4().hex;private=PRIVATE/('oracle_'+run);private.mkdir(mode=0o700,parents=True)
    registry=private/'registry.json';network='dfm_v052_oracle_'+run
    docker('network','create','--label','dfm.test.run='+run,network)
    cid=docker('create','--name','dfm_v052_oracle_'+run,'--label','dfm.test.run='+run,'--network',network,
        '--memory','3g','--cpus','2','--pids-limit','1024','--shm-size','1g','--ulimit','nofile=65536:65536',
        '-p','127.0.0.1::2484',IMAGE).strip()
    state={'purpose':'v052_oracle_isolated','run_id':run,'container_id':cid,'network':network,'image':IMAGE,
        'private_dir':str(private),'registry':str(registry.relative_to(ROOT)),'protected_resources_touched':False}
    registry.write_text(json.dumps(state,indent=2)+'\n')
    REFERENCE.write_text(json.dumps({'run_id':run,'registry':state['registry'],'container_id':cid,'image':IMAGE,'protected_resources_touched':False},indent=2)+'\n')
    docker('start',cid)
    print('CREATED own Oracle Free '+run)


def inspect():
    state,_=load();cid=state['container_id'];private=Path(state['private_dir'])
    info=json.loads(docker('inspect',cid))[0]
    (private/'startup.log').write_text(docker('logs',cid))
    print(json.dumps({'running':info['State']['Running'],'health':info['State'].get('Health',{}).get('Status'),'exit_code':info['State']['ExitCode']}))


def full():
    state,registry=load();private=Path(state['private_dir']);cid=state['container_id'];run=state['run_id']
    if state['image']==FULL_IMAGE:raise RuntimeError('FULL_STAND_ALREADY_CREATED')
    (private/'lite-startup.log').write_text(docker('logs',cid))
    docker('stop','-t','90',cid,timeout=120)
    new=docker('create','--name','dfm_v052_oracle_full_'+run,'--label','dfm.test.run='+run,'--network',state['network'],
        '--memory','3g','--cpus','2','--pids-limit','1024','--shm-size','1g','--ulimit','nofile=65536:65536',
        '-p','127.0.0.1::2484',FULL_IMAGE).strip()
    state['superseded_containers']=[{'container_id':cid,'image':IMAGE,'state':'stopped','reason':'lite lacks wallet/TCPS tools; no TLS acceptance claimed'}]
    state['container_id']=new;state['image']=FULL_IMAGE
    registry.write_text(json.dumps(state,indent=2)+'\n')
    ref=json.loads(REFERENCE.read_text());ref['container_id']=new;ref['image']=FULL_IMAGE;ref['superseded_containers']=state['superseded_containers'];REFERENCE.write_text(json.dumps(ref,indent=2)+'\n')
    docker('start',new);print('CREATED own full Oracle Free; old own lite retained stopped')


def sql(state,body):
    raw=('set echo off verify off heading off feedback off linesize 32767 pagesize 0\nwhenever sqlerror exit failure rollback\n'+body+'\nexit\n').encode()
    return docker('exec','-i',state['container_id'],'bash','-lc','sqlplus -s / as sysdba',input=raw)


def tls():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes,serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID
    import ipaddress
    state,registry=load();cid=state['container_id'];private=Path(state['private_dir']);directory=private/'tls';directory.mkdir(mode=0o700,exist_ok=True)
    if 'ca_file' not in state:
        now=datetime.now(timezone.utc);ca_key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'DFM Oracle CA '+state['run_id'])])
        ca=x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(ca_key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=2)).not_valid_after(now+timedelta(days=14)).add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True).sign(ca_key,hashes.SHA256())
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        cert=x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'127.0.0.1')])).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=2)).not_valid_after(now+timedelta(days=14)).add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True).add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address('127.0.0.1')),x509.DNSName('127.0.0.1'),x509.DNSName('oracle.test')]),critical=False).add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False).sign(ca_key,hashes.SHA256())
        password=('W'+uuid4().hex+'z9').encode();(directory/'wallet_password').write_bytes(password)
        (directory/'identity.p12').write_bytes(pkcs12.serialize_key_and_certificates(b'dfm-oracle',key,cert,[ca],serialization.BestAvailableEncryption(password)))
        (directory/'ca.pem').write_bytes(ca.public_bytes(serialization.Encoding.PEM))
        for path in directory.iterdir():path.chmod(0o600)
        state['ca_file']=str(directory/'ca.pem');registry.write_text(json.dumps(state,indent=2)+'\n')
    docker('cp',str(directory/'identity.p12'),cid+':/tmp/dfm_identity.p12')
    docker('exec','--user','0',cid,'chown','oracle:oinstall','/tmp/dfm_identity.p12')
    docker('exec',cid,'mkdir','-p','/opt/oracle/dfm_wallet')
    # Auto-login-only wallet has no password; PKCS12 password is stdin-only.
    if not (private/'wallet-import.log').exists():
        output=docker('exec','-i',cid,'bash','-lc','orapki wallet create -wallet /opt/oracle/dfm_wallet -auto_login_only')
        (private/'wallet-create.log').write_text(output)
        output=docker('exec','-i',cid,'bash','-lc','orapki wallet import_pkcs12 -wallet /opt/oracle/dfm_wallet -auto_login_only -pkcs12file /tmp/dfm_identity.p12',input=(directory/'wallet_password').read_bytes()+b'\n')
        (private/'wallet-import.log').write_text(output)
    listener='''LISTENER=(DESCRIPTION_LIST=(DESCRIPTION=(ADDRESS=(PROTOCOL=IPC)(KEY=EXTPROC1))(ADDRESS=(PROTOCOL=TCPS)(HOST=0.0.0.0)(PORT=2484))))
WALLET_LOCATION=(SOURCE=(METHOD=FILE)(METHOD_DATA=(DIRECTORY=/opt/oracle/dfm_wallet)))
SSL_CLIENT_AUTHENTICATION=FALSE
SSL_VERSION=1.2
'''
    sqlnet='''WALLET_LOCATION=(SOURCE=(METHOD=FILE)(METHOD_DATA=(DIRECTORY=/opt/oracle/dfm_wallet)))
SSL_CLIENT_AUTHENTICATION=FALSE
SSL_VERSION=1.2
NAMES.DIRECTORY_PATH=(EZCONNECT,TNSNAMES)
DISABLE_OOB=ON
'''
    docker('exec','-i',cid,'bash','-lc','cat > "$ORACLE_HOME/network/admin/listener.ora"',input=listener.encode())
    docker('exec','-i',cid,'bash','-lc','cat > "$ORACLE_HOME/network/admin/sqlnet.ora"',input=sqlnet.encode())
    try:stop=docker('exec',cid,'bash','-lc','lsnrctl stop')
    except RuntimeError:
        try:stop=docker('exec',cid,'bash','-lc',"lsnrctl stop '(ADDRESS=(PROTOCOL=TCP)(HOST=127.0.0.1)(PORT=1521))'")
        except RuntimeError:stop='No prior owned listener endpoint reachable; start result checked below.'
    (private/'listener-stop.log').write_text(stop)
    (private/'listener-start.log').write_text(docker('exec',cid,'bash','-lc','lsnrctl start'))
    sql(state,"alter system set local_listener='(ADDRESS=(PROTOCOL=IPC)(KEY=EXTPROC1))' scope=memory;\nalter system register;")
    info=json.loads(docker('inspect',cid))[0];port=info['NetworkSettings']['Ports']['2484/tcp'][0]
    assert port['HostIp']=='127.0.0.1';state['port']=int(port['HostPort']);registry.write_text(json.dumps(state,indent=2)+'\n')
    ref=json.loads(REFERENCE.read_text());ref['port']=state['port'];ref['tls']='TCPS TLS1.2 custom CA strict hostname';REFERENCE.write_text(json.dumps(ref,indent=2)+'\n')
    print('CONFIGURED own Oracle TCPS; connection not yet verified')


if __name__=='__main__':
    if '--create' in sys.argv:create()
    elif '--full' in sys.argv:full()
    elif '--tls' in sys.argv:tls()
    else:inspect()
