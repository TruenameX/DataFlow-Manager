"""Create/reuse only registered v051 synthetic ClickHouse and native MinIO."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[2]
PRIVATE=ROOT/'tests/v051/.private'
REFERENCE=ROOT/'tests/v051/stand-reference.json'
sys.path.insert(0,str(ROOT/'tests/v05'))
from tls import write_tls


def docker(*args):
    result=subprocess.run(['docker',*args],capture_output=True,timeout=60)
    if result.returncode:raise RuntimeError('OWNED_DOCKER_OPERATION_FAILED')
    return result.stdout.decode().strip()


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));return sock.getsockname()[1]


def load():
    ref=json.loads(REFERENCE.read_text());path=ROOT/ref['registry']
    assert path.is_relative_to(PRIVATE) and not path.is_symlink()
    state=json.loads(path.read_text());assert state['purpose']=='v051_connector_isolated' and state['run_id']==ref['run_id']
    return state,path


def create():
    if REFERENCE.exists():raise RuntimeError('USE_EXISTING_REGISTERED_STAND')
    os.umask(0o077);run=uuid4().hex;private=PRIVATE/run;private.mkdir(mode=0o700,parents=True)
    registry=private/'registry.json';ca,cert,key=write_tls(private/'tls')
    state={'purpose':'v051_connector_isolated','run_id':run,'private_dir':str(private),
        'ca_file':str(ca),'resources':{},'protected_resources_touched':False}
    def save():
        registry.write_text(json.dumps(state,indent=2)+'\n')
        REFERENCE.write_text(json.dumps({'run_id':run,'registry':str(registry.relative_to(ROOT)),
            'resources':state['resources'],'protected_resources_touched':False},indent=2)+'\n')
    save()
    image='clickhouse/clickhouse-server@sha256:0152dd511befe6a2c2ef53e930726179669b08116da78500b37c51c96ff5ee77'
    password=uuid4().hex;auth={'username':'synthetic','password':password};(private/'ch-auth.json').write_text(json.dumps(auth))
    config=private/'clickhouse.xml'
    config.write_text(f'''<clickhouse>
      <logger><level>warning</level><console>true</console></logger>
      <https_port>8443</https_port><listen_host>0.0.0.0</listen_host>
      <path>/var/lib/clickhouse/</path><tmp_path>/var/lib/clickhouse/tmp/</tmp_path>
      <user_directories><users_xml><path>/etc/dfm/users.xml</path></users_xml></user_directories>
      <openSSL><server><certificateFile>/etc/dfm/tls/server.pem</certificateFile><privateKeyFile>/etc/dfm/tls/server.key</privateKeyFile></server></openSSL>
      <max_server_memory_usage>1073741824</max_server_memory_usage>
      <mark_cache_size>67108864</mark_cache_size><uncompressed_cache_size>16777216</uncompressed_cache_size>
    </clickhouse>''')
    (private/'users.xml').write_text(f'''<clickhouse><profiles><default><max_memory_usage>268435456</max_memory_usage><log_queries>0</log_queries></default></profiles>
      <users><synthetic><password_sha256_hex>{sha256(password.encode()).hexdigest()}</password_sha256_hex>
      <networks><ip>::/0</ip></networks><profile>default</profile><quota>default</quota><access_management>1</access_management></synthetic></users>
      <quotas><default><interval><duration>3600</duration><queries>0</queries><errors>0</errors><result_rows>0</result_rows><read_rows>0</read_rows><execution_time>0</execution_time></interval></default></quotas></clickhouse>''')
    network='dfm_v051_'+run;docker('network','create','--internal','--label','dfm.test.run='+run,network)
    state['resources']['network']=network;save()
    cid=docker('create','--name','dfm_v051_ch_'+run,'--label','dfm.test.run='+run,'--network',network,
        '--user','0:0','--memory','1536m','--cpus','2','--pids-limit','512','-p','127.0.0.1::8443',
        '--mount','type=bind,source='+str(private)+',target=/etc/dfm,readonly',
        '--tmpfs','/var/lib/clickhouse:rw,size=536870912,uid=0,gid=0',
        '--entrypoint','/usr/bin/clickhouse-server',image,'--config-file=/etc/dfm/clickhouse.xml')
    state['resources']['clickhouse']={'container_id':cid,'image':image};save();docker('start',cid)
    finish()


def finish():
    state,registry=load();private=Path(state['private_dir']);cid=state['resources']['clickhouse']['container_id']
    info=json.loads(docker('inspect',cid))[0]
    assert info['Id']==cid and info['Config']['Labels']['dfm.test.run']==state['run_id']
    config=private/'clickhouse.xml';text=config.read_text()
    if '<background_schedule_pool_size>' not in text:
        text=text.replace('</clickhouse>','<background_schedule_pool_size>8</background_schedule_pool_size><background_buffer_flush_schedule_pool_size>4</background_buffer_flush_schedule_pool_size><background_message_broker_schedule_pool_size>4</background_message_broker_schedule_pool_size><background_distributed_schedule_pool_size>4</background_distributed_schedule_pool_size><background_pool_size>8</background_pool_size></clickhouse>')
        config.write_text(text)
    config.write_text(config.read_text().replace('<background_pool_size>8</background_pool_size>', '<background_pool_size>16</background_pool_size>'))
    if not info['State']['Running']:docker('start',cid)
    for _ in range(100):
        info=json.loads(docker('inspect',cid))[0];ports=info['NetworkSettings']['Ports'].get('8443/tcp')
        if ports:break
        time.sleep(.2)
    else:raise RuntimeError('CLICKHOUSE_PORT_NOT_READY')
    port=ports[0]
    assert port['HostIp']=='127.0.0.1' and int(port['HostPort'])!=5432
    state['resources']['clickhouse']['port']=int(port['HostPort'])
    def save():
        registry.write_text(json.dumps(state,indent=2)+'\n')
        ref=json.loads(REFERENCE.read_text());ref['resources']=state['resources'];REFERENCE.write_text(json.dumps(ref,indent=2)+'\n')
    save()
    if 'minio' in state['resources']:return
    cert=private/'tls/server.pem';key=private/'tls/server.key'
    binary=PRIVATE/'bin/minio';expected=(PRIVATE/'bin/minio.sha256sum').read_text().split()[0]
    assert sha256(binary.read_bytes()).hexdigest()==expected
    version=subprocess.check_output([str(binary),'--version'],text=True).splitlines()[0]
    mdir=private/'minio';mdir.mkdir();(mdir/'data').mkdir();(mdir/'certs').mkdir()
    shutil.copyfile(cert,mdir/'certs/public.crt');shutil.copyfile(key,mdir/'certs/private.key')
    user=uuid4().hex;secret=uuid4().hex+uuid4().hex
    (private/'s3-auth.json').write_text(json.dumps({'access_key':user,'secret_key':secret}))
    (mdir/'user').write_text(user);(mdir/'password').write_text(secret)
    port=free_port();console=free_port()
    with (mdir/'server.log').open('wb') as log:
        process=subprocess.Popen([str(binary),'server',str(mdir/'data'),'--address',f'127.0.0.1:{port}',
            '--console-address',f'127.0.0.1:{console}','--certs-dir',str(mdir/'certs')],
            env={'PATH':os.defpath,'MINIO_ROOT_USER_FILE':str(mdir/'user'),'MINIO_ROOT_PASSWORD_FILE':str(mdir/'password'),
                 'MINIO_BROWSER':'off','MINIO_UPDATE':'off'},stdout=log,stderr=log,start_new_session=True)
    state['resources']['minio']={'pid':process.pid,'port':port,'console_port':console,'binary_sha256':expected,
        'version':version,'data_dir':str(mdir/'data')};save()
    print('CREATED v051 registered synthetic ClickHouse/MinIO; readiness verified separately')


if __name__=='__main__':finish() if REFERENCE.exists() else create()
