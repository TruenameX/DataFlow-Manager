"""Renew expired TLS of the exactly attested v051 CH/MinIO fixtures only.

No container restart: ClickHouse stores data in tmpfs. Its existing config
watcher hot-reloads the new keypair; MinIO's exact attested process is restarted.
Old accepted public references/evidence are never rewritten.
"""
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from ipaddress import ip_address,ip_network
import json
import logging
import os
from pathlib import Path
import shlex
import shutil
import signal
import socket
import subprocess
import time
from uuid import uuid4
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID

ROOT=Path(__file__).resolve().parents[2]
PUBLIC=ROOT/'tests/v051/stand-reference.json'
OUT=ROOT/'tests/v052'


def docker(*args):
    result=subprocess.run(['docker',*args],capture_output=True,timeout=60)
    if result.returncode:raise RuntimeError('OWNED_LEGACY_DOCKER_OPERATION_FAILED')
    return result.stdout


def load():
    ref=json.loads(PUBLIC.read_text());registry=ROOT/ref['registry']
    assert registry.is_relative_to(ROOT/'tests/v051/.private') and not registry.is_symlink()
    state=json.loads(registry.read_text())
    assert state['purpose']=='v051_connector_isolated' and state['run_id']==ref['run_id']
    private=Path(state['private_dir']);assert private==registry.parent and private.name==state['run_id']
    return state,registry,private


def process_args(pid):
    result=subprocess.run(['/bin/ps','-p',str(pid),'-o','command='],capture_output=True,text=True)
    return shlex.split(result.stdout.strip()) if result.returncode==0 else None


def attest(state,private):
    ch=state['resources']['clickhouse'];info=json.loads(docker('inspect',ch['container_id']))[0]
    assert info['Id']==ch['container_id'] and info['Config']['Labels']['dfm.test.run']==state['run_id']
    assert info['State']['Running'] and info['Config']['Image']==ch['image']
    ports=info['NetworkSettings']['Ports']['8443/tcp'];assert len(ports)==1 and ports[0]['HostIp']=='127.0.0.1' and int(ports[0]['HostPort'])==ch['port']
    mounts=info['Mounts'];assert any(m['Source']==str(private) and m['Destination']=='/etc/dfm' and not m['RW'] for m in mounts)
    minio=state['resources']['minio'];binary=ROOT/'tests/v051/.private/bin/minio'
    assert sha256(binary.read_bytes()).hexdigest()==minio['binary_sha256']=='4759080aeef7385aaceaac1131c30aaeb99605921553967dc6d3ef4e16ac64f9'
    data=Path(minio['data_dir']);mdir=private/'minio'
    assert data==mdir/'data' and data.is_dir() and not data.is_symlink()
    expected=[str(binary),'server',str(data),'--address','127.0.0.1:'+str(minio['port']),
        '--console-address','127.0.0.1:'+str(minio['console_port']),'--certs-dir',str(mdir/'certs')]
    assert process_args(minio['pid'])==expected,'MINIO_PID_COMMAND_NOT_OWNED'
    for path in (mdir/'user',mdir/'password',private/'ch-auth.json',private/'s3-auth.json'):
        assert path.is_file() and not path.is_symlink()
    return info,expected


def tls(directory):
    directory.mkdir(mode=0o700)
    now=datetime.now(timezone.utc);ca_key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'DFM v052 owned legacy CA '+uuid4().hex)])
    ski=x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key())
    ca=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=2)).not_valid_after(now+timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True,path_length=0),True).add_extension(ski,False).sign(ca_key,hashes.SHA256()))
    key=ec.generate_private_key(ec.SECP256R1())
    cert=(x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'127.0.0.1')]))
        .issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=2)).not_valid_after(now+timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False,path_length=None),True)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ski),False)
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address('127.0.0.1')),x509.DNSName('storage.test'),x509.DNSName('dfm-synthetic.storage.test')]),False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),False).sign(ca_key,hashes.SHA256()))
    paths=[directory/n for n in ('ca.pem','server.pem','server.key')]
    values=[ca.public_bytes(serialization.Encoding.PEM),cert.public_bytes(serialization.Encoding.PEM),key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())]
    for path,value in zip(paths,values):path.write_bytes(value);path.chmod(0o600)
    return paths,cert


def object_digest(data):
    rows=[]
    for path in sorted(data.rglob('*')):
        relative=path.relative_to(data)
        if relative.parts[0].startswith('.') or not path.is_file():continue
        assert not path.is_symlink()
        h=sha256()
        with path.open('rb') as stream:
            for block in iter(lambda:stream.read(1024**2),b''):h.update(block)
        rows.append((str(relative),path.stat().st_size,h.hexdigest()))
    return len(rows),sha256(json.dumps(rows,separators=(',',':')).encode()).hexdigest()


def ch_metadata_digest(cid):
    # Only metadata file paths/content, without user rows or server auth config.
    data=docker('exec',cid,'sh','-c','find /var/lib/clickhouse/metadata -type f -exec sha256sum {} + | sort')
    return sha256(data).hexdigest()


def clients(state,private):
    from dataflow_manager.connectors.clickhouse import ClickHouseConnector
    from dataflow_manager.connectors.s3 import S3Connector
    from dataflow_manager.connectors.configuration import ClickHouseConfig,PasswordAuth,S3Config,S3Auth
    from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget
    ports=[state['resources'][k]['port'] for k in ('clickhouse','minio')]
    policy=NetworkPolicy((NetworkTarget('127.0.0.1',frozenset(ports),(ip_network('127.0.0.1/32'),)),))
    ch=ClickHouseConnector(ClickHouseConfig(host='127.0.0.1',port=ports[0]),PasswordAuth.model_validate_json((private/'ch-auth.json').read_text()),policy=policy,ca_file=state['ca_file'])
    try:
        s3=S3Connector(S3Config(host='127.0.0.1',port=ports[1],bucket='dfm-synthetic',prefixes=('runs/',)),S3Auth.model_validate_json((private/'s3-auth.json').read_text()),policy=policy,ca_file=state['ca_file'])
    except BaseException:ch.close();raise
    return ch,s3


def verify_existing_schemas(ch,s3):
    page=ch.discover(limit=1)
    assert page['items'] and ch.metadata(page['items'][0]['name'])['columns']
    prefixes=['runs/'];seen=set();key=None
    while prefixes and len(seen)<128:
        prefix=prefixes.pop(0)
        if prefix in seen:continue
        seen.add(prefix);page=s3.discover(prefix=prefix,limit=500)
        key=next((x['key'] for x in page['items'] if x['key'].endswith('.parquet')),None)
        if key:break
        prefixes.extend(page['prefixes'])
    assert key
    schema,_=s3.parquet_schema(key);assert len(schema)>0


def main():
    os.umask(0o077);logging.disable(logging.CRITICAL);state,registry,private=load();info,expected=attest(state,private)
    public_digest=sha256(PUBLIC.read_bytes()).hexdigest();cid=state['resources']['clickhouse']['container_id']
    now=datetime.now(timezone.utc);ch_cert=private/'tls/server.pem';minio_cert=private/'minio/certs/public.crt'
    old=[x509.load_pem_x509_certificate(p.read_bytes()) for p in (ch_cert,minio_cert)]
    assert all(c.not_valid_after_utc<now for c in old),'ONLY_EXPIRED_OWNED_CERTIFICATES_MAY_BE_REFRESHED'
    auth_paths=[private/'ch-auth.json',private/'s3-auth.json',private/'minio/user',private/'minio/password']
    auth_before=[sha256(p.read_bytes()).digest() for p in auth_paths]
    data=Path(state['resources']['minio']['data_dir']);objects_before=object_digest(data);ch_before=ch_metadata_digest(cid)
    fresh=OUT/'.private'/('legacy_tls_'+uuid4().hex);fresh.mkdir(mode=0o700)
    generated,certificate=tls(fresh/'new');ca,cert,key=generated
    for i,path in enumerate((ch_cert,private/'tls/server.key',minio_cert,private/'minio/certs/private.key')):
        shutil.copyfile(path,fresh/('previous_'+str(i)+path.suffix))
    # Replace the keypair files then notify the existing config watcher by mtime.
    # No restart: /var/lib/clickhouse is tmpfs and must remain mounted untouched.
    shutil.copyfile(cert,ch_cert);shutil.copyfile(key,private/'tls/server.key')
    os.utime(private/'clickhouse.xml',None)
    state['ca_file']=str(ca);registry.write_text(json.dumps(state,indent=2)+'\n')
    from dataflow_manager.connectors.clickhouse import ClickHouseConnector
    from dataflow_manager.connectors.configuration import ClickHouseConfig,PasswordAuth
    from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget
    policy=NetworkPolicy((NetworkTarget('127.0.0.1',frozenset({state['resources']['clickhouse']['port']}),(ip_network('127.0.0.1/32'),)),))
    for _ in range(150):
        try:
            with ClickHouseConnector(ClickHouseConfig(host='127.0.0.1',port=state['resources']['clickhouse']['port']),PasswordAuth.model_validate_json((private/'ch-auth.json').read_text()),policy=policy,ca_file=str(ca)) as ch:ch.check()
            break
        except Exception:time.sleep(.2)
    else:raise RuntimeError('OWNED_CLICKHOUSE_HOT_RELOAD_NOT_READY')
    assert ch_metadata_digest(cid)==ch_before,'OWNED_CLICKHOUSE_METADATA_CHANGED'
    # Re-attest immediately before signalling to avoid stale/reused PID actions.
    m=state['resources']['minio'];assert process_args(m['pid'])==expected
    os.kill(m['pid'],signal.SIGTERM)
    for _ in range(100):
        result=subprocess.run(['/bin/ps','-p',str(m['pid']),'-o','stat='],capture_output=True,text=True)
        if result.returncode or result.stdout.strip().startswith('Z'):break
        time.sleep(.1)
    else:raise RuntimeError('OWNED_MINIO_DID_NOT_STOP')
    mdir=private/'minio';shutil.copyfile(cert,minio_cert);shutil.copyfile(key,mdir/'certs/private.key')
    with (mdir/'server.log').open('ab') as log:
        process=subprocess.Popen(expected,env={'PATH':os.defpath,'MINIO_ROOT_USER_FILE':str(mdir/'user'),
            'MINIO_ROOT_PASSWORD_FILE':str(mdir/'password'),'MINIO_DOMAIN':'storage.test',
            'MINIO_BROWSER':'off','MINIO_UPDATE':'off'},stdout=log,stderr=log,start_new_session=True)
    m['pid']=process.pid;registry.write_text(json.dumps(state,indent=2)+'\n')
    for _ in range(100):
        try:
            ch,s3=clients(state,private)
            try:ch.check();s3.check();ch.databases();s3.discover(limit=1);verify_existing_schemas(ch,s3)
            finally:ch.close();s3.close()
            break
        except Exception:time.sleep(.2)
    else:raise RuntimeError('OWNED_MINIO_TLS_NOT_READY')
    assert object_digest(data)==objects_before,'MINIO_CONFIRMED_OBJECT_FILES_CHANGED'
    assert [sha256(p.read_bytes()).digest() for p in auth_paths]==auth_before
    assert sha256(PUBLIC.read_bytes()).hexdigest()==public_digest
    current=json.loads(docker('inspect',cid))[0];assert current['State']['StartedAt']==info['State']['StartedAt'],'CLICKHOUSE_RESTARTED'
    reference={'purpose':'v052_reused_owned_v051_connectors','run_id':state['run_id'],
        'private_registry':str(registry.relative_to(ROOT)),'resources':state['resources'],'protected_resources_touched':False}
    (OUT/'legacy-reference.json').write_text(json.dumps(reference,indent=2)+'\n')
    report={'status':'PASS','clickhouse_tls_hot_reload_without_restart':True,'minio_exact_attested_pid_restarted':True,
        'old_public_reference_unchanged':True,'credentials_unchanged':True,'ports_unchanged':True,
        'clickhouse_metadata_digest_unchanged':True,'minio_user_object_files_unchanged':True,
        'minio_user_object_file_count':objects_before[0],'minio_user_object_digest':objects_before[1],
        'real_authenticated_tls_check_and_discovery':True,'certificate_not_after':certificate.not_valid_after_utc.isoformat(),
        'clickhouse_existing_table_schema_verified':True,'minio_existing_parquet_footer_schema_verified':True,
        'san':['127.0.0.1','storage.test','dfm-synthetic.storage.test'],'protected_resources_touched':False}
    (OUT/'legacy-tls-refresh-results.json').write_text(json.dumps(report,indent=2)+'\n')
    print('PASS owned ClickHouse hot TLS reload / MinIO exact PID restart / credentials and objects preserved')


if __name__=='__main__':
    try:main()
    except Exception:
        import traceback
        state,_,private=load();(private/'v052-refresh-error.txt').write_text(traceback.format_exc())
        print('OWNED_LEGACY_TLS_REFRESH_FAILED');raise SystemExit(1)
