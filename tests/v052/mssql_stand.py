"""Own labelled SQL Server Developer fixture; never inspect/change protected PG."""
from datetime import datetime,timedelta,timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import time
from uuid import uuid4
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID
import ipaddress

ROOT=Path(__file__).resolve().parents[2]
REFERENCE=ROOT/'tests/v052/mssql-reference.json'
PRIVATE=ROOT/'tests/v052/.private'

def docker(*args):
    if args and args[0]=='pull':
        PRIVATE.mkdir(parents=True,exist_ok=True,mode=0o700)
        with (PRIVATE/'mssql-image-pull.log').open('wb') as log:
            result=subprocess.run(['docker',*args],stdout=log,stderr=subprocess.STDOUT,timeout=1800)
        if result.returncode:raise RuntimeError('OWNED_MSSQL_IMAGE_PULL_FAILED')
        return ''
    result=subprocess.run(['docker',*args],capture_output=True,timeout=600)
    if result.returncode:raise RuntimeError('OWNED_MSSQL_DOCKER_OPERATION_FAILED')
    return result.stdout.decode().strip()

def load():
    reference=json.loads(REFERENCE.read_text());path=ROOT/reference['registry']
    assert path.is_relative_to(PRIVATE) and not path.is_symlink()
    state=json.loads(path.read_text());assert state['purpose']=='v052_mssql_isolated' and state['run_id']==reference['run_id']
    return state,path

def save(state,path):
    path.write_text(json.dumps(state,indent=2)+'\n')
    REFERENCE.write_text(json.dumps({k:state[k] for k in ('run_id','container_id','image','image_id','port','server_version','purpose') if k in state} |
        {'registry':str(path.relative_to(ROOT)),'protected_resources_touched':False},indent=2)+'\n')

def tls(directory):
    directory.mkdir(mode=0o700);now=datetime.now(timezone.utc);key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'DFM v052 SQLServer CA '+uuid4().hex)])
    ca=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=30)).add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True)
        .sign(key,hashes.SHA256()))
    server_key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    cert=(x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'mssql.test')])).issuer_name(name)
        .public_key(server_key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName('mssql.test'),x509.IPAddress(ipaddress.IPv4Address('127.0.0.1'))]),critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False).sign(key,hashes.SHA256()))
    paths=[directory/n for n in ('ca.pem','server.pem','server.key')]
    for path,data in zip(paths,[ca.public_bytes(serialization.Encoding.PEM),cert.public_bytes(serialization.Encoding.PEM),
        server_key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.TraditionalOpenSSL,serialization.NoEncryption())]):
        path.write_bytes(data);path.chmod(0o600)
    return paths

def create():
    if REFERENCE.exists():return reuse()
    os.umask(0o077);run=uuid4().hex;private=PRIVATE/('mssql_'+run);private.mkdir(parents=True,mode=0o700)
    registry=private/'registry.json';ca,cert,key=tls(private/'tls')
    image='mcr.microsoft.com/mssql/server:2022-latest';docker('pull','--platform','linux/amd64',image)
    info=json.loads(docker('image','inspect',image))[0];pinned=info['RepoDigests'][0]
    password='Aa9!'+uuid4().hex;env=private/'container.env'
    env.write_text('ACCEPT_EULA=Y\nMSSQL_PID=Developer\nMSSQL_SA_PASSWORD='+password+'\nMSSQL_MEMORY_LIMIT_MB=2048\n')
    (private/'sa-password').write_text(password)
    (private/'mssql.conf').write_text('[network]\ntlscert=/etc/dfm/tls/server.pem\ntlskey=/etc/dfm/tls/server.key\ntlsprotocols=1.2\nforceencryption=1\n[telemetry]\ncustomerfeedback=false\n')
    network='dfm_v052_mssql_'+run;docker('network','create','--label','dfm.test.run='+run,network)
    container=docker('create','--name','dfm_v052_mssql_'+run,'--label','dfm.test.run='+run,'--platform','linux/amd64',
        '--network',network,'--memory','3g','--cpus','2','--pids-limit','512','--user','0:0',
        '-p','127.0.0.1::1433','--env-file',str(env),'--mount','type=bind,source='+str(private)+',target=/etc/dfm,readonly',
        '--mount','type=bind,source='+str(private/'mssql.conf')+',target=/var/opt/mssql/mssql.conf,readonly',pinned)
    state={'purpose':'v052_mssql_isolated','run_id':run,'private_dir':str(private),'container_id':container,'network':network,
        'image':pinned,'image_id':info['Id'],'ca_file':str(ca),'protected_resources_touched':False}
    save(state,registry);docker('start',container);return reuse()

def reuse():
    state,path=load();info=json.loads(docker('inspect',state['container_id']))[0]
    assert info['Id']==state['container_id'] and info['Config']['Labels']['dfm.test.run']==state['run_id']
    if not info['State']['Running']:docker('start',state['container_id'])
    for _ in range(120):
        info=json.loads(docker('inspect',state['container_id']))[0];ports=info['NetworkSettings']['Ports'].get('1433/tcp')
        if ports:break
        time.sleep(.5)
    else:raise RuntimeError('OWNED_MSSQL_PORT_NOT_READY')
    assert ports[0]['HostIp']=='127.0.0.1';state['port']=int(ports[0]['HostPort']);save(state,path)
    return state,path

if __name__=='__main__':
    state,_=create();print('OWNED_MSSQL_CREATED '+state['run_id']+' '+str(state['port']))
