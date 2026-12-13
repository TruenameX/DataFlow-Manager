"""Own official StarRocks 4.0.18 fixture, prepared stopped by default.

Heavy start is an explicit managed-profile action. Never touches other containers,
networks, data volumes, PostgreSQL5432 or system security settings. All credentials
and PEM/private config are kept in .private; no password is a process argument.
"""
import argparse,json,os,ssl,subprocess,sys,time
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
from ipaddress import ip_address
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID
from pydantic import SecretStr
ROOT=Path(__file__).resolve().parents[2]
REF=ROOT/'tests/v053/starrocks-reference.json'
IMAGE='starrocks/allin1-ubuntu@sha256:f9a3195ac5dea99e7017e8bb8f51583783d7432f878df2018225e64e0ff697ba'
PURPOSE='v053_starrocks_isolated'
SR_HOME='/data/deploy/starrocks'


def docker(*args):
    result=subprocess.run(['docker',*args],capture_output=True,check=True,timeout=45)
    return result.stdout.decode().strip()


def load():
    reference=json.loads(REF.read_text());registry=(ROOT/reference['registry']).resolve()
    if not registry.is_relative_to(ROOT/'tests/v053/.private') or registry.is_symlink():raise RuntimeError('STARROCKS_REGISTRY_IDENTITY')
    state=json.loads(registry.read_text())
    if state['run_id']!=reference['run_id'] or state['purpose']!=PURPOSE:raise RuntimeError('STARROCKS_RUN_IDENTITY')
    return state,reference


def owned(state):
    info=json.loads(docker('inspect',state['container_id']))[0];labels=info['Config']['Labels']
    if labels.get('dataflow.purpose')!=PURPOSE or labels.get('dataflow.run_id')!=state['run_id']:raise RuntimeError('STARROCKS_CONTAINER_IDENTITY')
    if info['HostConfig']['Memory']!=4*1024**3:raise RuntimeError('STARROCKS_MEMORY_LIMIT')
    for items in (info['HostConfig'].get('PortBindings') or {}).values():
        if any(p['HostIp']!='127.0.0.1' for p in items):raise RuntimeError('STARROCKS_NON_LOOPBACK_PUBLISH')
    return info


def save(state):
    private=Path(state['private_dir']);(private/'registry.json').write_text(json.dumps(state,indent=2)+'\n')
    public={k:state[k] for k in ('purpose','run_id','container_id','image','network','architecture','database','port','load_port','server_version','state')}
    public.update(registry=str((private/'registry.json').relative_to(ROOT)),tls='native FE MySQL VERIFY-FULL + co-located fixed-upstream HTTPS load gateway; TLS>=1.2',memory_limit_gib=4,cpus=2,protected_resources_touched=False)
    REF.write_text(json.dumps(public,indent=2)+'\n')


def certificates(private,password):
    tls=private/'tls';tls.mkdir(mode=0o700)
    ca_key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'DataFlow own StarRocks test CA')]);now=datetime.now(timezone.utc)
    ca=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=2)).not_valid_after(now+timedelta(days=30)).add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True).sign(ca_key,hashes.SHA256()))
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048);subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'127.0.0.1')])
    cert=(x509.CertificateBuilder().subject_name(subject).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=2)).not_valid_after(now+timedelta(days=30))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address('127.0.0.1')),x509.DNSName('localhost')]),critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False)
        .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True).sign(ca_key,hashes.SHA256()))
    (tls/'ca.pem').write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (tls/'server.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM)+ca.public_bytes(serialization.Encoding.PEM))
    (tls/'server.key').write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    (tls/'server.p12').write_bytes(pkcs12.serialize_key_and_certificates(b'starrocks',key,cert,[ca],serialization.BestAvailableEncryption(password.encode())))
    return tls/'ca.pem'


def prepare():
    if REF.exists():
        state,_=load();owned(state);print('REUSED owned StarRocks '+state['state']);return
    os.umask(0o077);run=uuid4().hex;private=ROOT/'tests/v053/.private'/('starrocks_'+run);private.mkdir(parents=True,mode=0o700)
    password=uuid4().hex;ca=certificates(private,password)
    app={'username':'dfm_'+run[:12],'password':uuid4().hex};admin={'username':'root','password':uuid4().hex}
    (private/'auth.json').write_text(json.dumps(app));(private/'admin-auth.json').write_text(json.dumps(admin))
    for name in ('fe-meta','be-storage','fe-log','be-log','supervisor-log'):(private/name).mkdir(mode=0o700)
    fe='''LOG_DIR = ${STARROCKS_HOME}/log
JAVA_OPTS="-Dlog4j2.formatMsgNoLookups=true -Xms256m -Xmx1024m -XX:+UseG1GC -XX:ActiveProcessorCount=2"
sys_log_level = WARN
http_port = 8030
rpc_port = 9020
query_port = 9030
edit_log_port = 9010
mysql_service_nio_enabled = true
priority_networks = 127.0.0.1/32
default_replication_num = 1
default_bucket_num = 1
enable_udf = false
audit_log_modules = slow_query
qe_slow_log_ms = 2147483647
sys_log_roll_num = 2
sys_log_roll_size_mb = 10
ssl_keystore_location = /dfm/tls/server.p12
ssl_force_secure_transport = true
'''
    fe+='ssl_keystore_password = '+password+'\nssl_key_password = '+password+'\n'
    (private/'fe.conf').write_text(fe)
    (private/'be.conf').write_text('''sys_log_level = WARNING
be_port = 9060
be_http_port = 8040
heartbeat_service_port = 9050
brpc_port = 8060
starlet_port = 9070
priority_networks = 127.0.0.1/32
mem_limit = 2048m
be_http_num_workers = 4
brpc_num_threads = 4
num_scanner_threads = 4
pipeline_scan_thread_pool_thread_num = 4
pipeline_prepare_thread_pool_thread_num = 2
fragment_pool_thread_num_min = 2
fragment_pool_thread_num_max = 8
flush_thread_num_per_store = 2
base_compaction_num_threads_per_disk = 1
cumulative_compaction_num_threads_per_disk = 1
streaming_load_max_mb = 8
JAVA_OPTS="-Xms64m -Xmx256m -XX:ActiveProcessorCount=2 --add-opens=java.base/java.util=ALL-UNNAMED --add-opens=java.base/java.nio=ALL-UNNAMED --add-opens=java.base/sun.nio.ch=ALL-UNNAMED"
''')
    (private/'gateway.json').write_text(json.dumps({'database':'synthetic','certificate':'/dfm/tls/server.pem','private_key':'/dfm/tls/server.key'}))
    supervisor='''[unix_http_server]
file=/tmp/dfm-supervisor.sock
[supervisord]
logfile=/dfm/supervisor-log/supervisord.log
logfile_maxbytes=1MB
logfile_backups=1
loglevel=warn
pidfile=/tmp/dfm-supervisord.pid
user=root
nodaemon=true
[rpcinterface:supervisor]
supervisor.rpcinterface_factory=supervisor.rpcinterface:make_main_rpcinterface
[supervisorctl]
serverurl=unix:///tmp/dfm-supervisor.sock
'''
    for name,command,directory in [('fe',SR_HOME+'/fe/bin/start_fe.sh',SR_HOME+'/fe'),('be',SR_HOME+'/be/bin/start_be.sh',SR_HOME+'/be'),('load_gateway','/usr/bin/python3 /dfm/gateway.py /dfm/gateway.json','/dfm')]:
        supervisor+='\n[program:'+name+']\ncommand='+command+'\ndirectory='+directory+'\nautostart=true\nautorestart=true\nstartsecs=5\nstartretries=3\nstopasgroup=true\nkillasgroup=true\nredirect_stderr=true\nstdout_logfile=/dfm/supervisor-log/'+name+'.log\nstdout_logfile_maxbytes=1MB\nstdout_logfile_backups=1\n'
    (private/'supervisord.conf').write_text(supervisor)
    network='dfm_v053_starrocks_'+run
    docker('network','create','--label','dataflow.purpose='+PURPOSE,'--label','dataflow.run_id='+run,network)
    args=['create','--name','dfm_v053_starrocks_'+run,'--hostname','dfm-starrocks-'+run[:12],'--label','dataflow.purpose='+PURPOSE,'--label','dataflow.run_id='+run,
        '--network',network,'--memory','4g','--cpus','2','--pids-limit','512','--ulimit','nofile=65536:65536','--security-opt','no-new-privileges','--cap-drop','ALL','--log-driver','none',
        '-p','127.0.0.1::9030','-p','127.0.0.1::8443']
    mounts=[(private/'tls','/dfm/tls',True),(ROOT/'tests/v053/gateway.py','/dfm/gateway.py',True),(private/'gateway.json','/dfm/gateway.json',True),
        (private/'fe.conf',SR_HOME+'/fe/conf/fe.conf',True),(private/'be.conf',SR_HOME+'/be/conf/be.conf',True),
        (private/'fe-meta',SR_HOME+'/fe/meta',False),(private/'be-storage',SR_HOME+'/be/storage',False),
        (private/'fe-log',SR_HOME+'/fe/log',False),(private/'be-log',SR_HOME+'/be/log',False),(private/'supervisor-log','/dfm/supervisor-log',False),
        (private/'supervisord.conf','/dfm/supervisord.conf',True)]
    for source,dest,readonly in mounts:args+=['--mount','type=bind,src='+str(source)+',dst='+dest+(',readonly' if readonly else '')]
    args+=['--entrypoint','/usr/bin/supervisord',IMAGE,'-n','-c','/dfm/supervisord.conf']
    cid=docker(*args)
    state={'purpose':PURPOSE,'run_id':run,'private_dir':str(private),'container_id':cid,'network':network,'image':IMAGE,
        'architecture':'linux/amd64','database':'synthetic','port':None,'load_port':None,'server_version':'NOT VERIFIED',
        'ca_file':str(ca),'state':'prepared_stopped','bootstrapped':False,'protected_resources_touched':False}
    save(state);owned(state);print('PREPARED owned stopped StarRocks '+run)


@contextmanager
def connect(state=None,*,role='app',database='synthetic',bootstrap=False):
    if state is None:state,_=load()
    if state['port'] in (None,5432):raise RuntimeError('STARROCKS_PORT_IDENTITY')
    from dataflow_manager.connectors.mysql import MySQLConnector
    holder=MySQLConnector.__new__(MySQLConnector)
    auth=json.loads((Path(state['private_dir'])/('admin-auth.json' if role=='admin' else 'auth.json')).read_text())
    holder.config=SimpleNamespace(host='127.0.0.1',port=state['port'],database=database)
    holder.auth=SimpleNamespace(username=SecretStr(auth['username']),password=SecretStr('' if bootstrap else auth['password']))
    holder.destination=SimpleNamespace(hostaddr='127.0.0.1',port=state['port'])
    holder._tls=ssl.create_default_context(cafile=state['ca_file']);holder._tls.minimum_version=ssl.TLSVersion.TLSv1_2
    conn=holder._connect()
    try:yield conn
    finally:conn.close()


def start():
    state,_=load();info=owned(state)
    if not info['State']['Running']:docker('start',state['container_id'])
    info=owned(state);ports=info['NetworkSettings']['Ports'];state['port']=int(ports['9030/tcp'][0]['HostPort']);state['load_port']=int(ports['8443/tcp'][0]['HostPort']);state['state']='starting';save(state)
    for _ in range(120):
        if not owned(state)['State']['Running']:
            state['state']='failed_start';save(state);raise RuntimeError('STARROCKS_OWN_CONTAINER_EXITED')
        try:
            with connect(state,role='admin',database=None,bootstrap=not state['bootstrapped']) as c:
                with c.cursor() as cur:
                    cur.execute('SHOW FRONTENDS');names=[item[0] for item in cur.description];frontends=[dict(zip(names,row)) for row in cur.fetchall()]
                    if not frontends:raise RuntimeError('STARROCKS_FE_CATALOG_NOT_READY')
                    state['server_version']=str(frontends[0]['Version']);break
        except Exception as error:
            (Path(state['private_dir'])/'fe-connection-error.txt').write_text(repr(error))
            time.sleep(2)
    else:state['state']='failed_start';save(state);raise RuntimeError('STARROCKS_FE_TLS_NOT_READY; private logs retained')
    if not state['bootstrapped']:
        private=Path(state['private_dir']);auth=json.loads((private/'auth.json').read_text());admin=json.loads((private/'admin-auth.json').read_text())
        with connect(state,role='admin',database=None,bootstrap=True) as c:
            with c.cursor() as cur:
                cur.execute('CREATE DATABASE synthetic')
                cur.execute('ALTER SYSTEM ADD BACKEND "127.0.0.1:9050"')
                cur.execute("CREATE USER '"+auth['username']+"' IDENTIFIED BY '"+auth['password']+"'")
                cur.execute("GRANT SELECT, INSERT ON ALL TABLES IN DATABASE synthetic TO USER '"+auth['username']+"'")
                cur.execute("SET PASSWORD FOR 'root' = PASSWORD('"+admin['password']+"')")
            c.commit()
        state['bootstrapped']=True;save(state)
    for _ in range(90):
        try:
            with connect(state,role='admin',database='synthetic') as c:
                with c.cursor() as cur:
                    cur.execute('SHOW BACKENDS');names=[d[0] for d in cur.description];rows=[dict(zip(names,row)) for row in cur.fetchall()]
                    if rows and all(str(r.get('Alive','')).lower()=='true' for r in rows):break
        except Exception:pass
        time.sleep(2)
    else:state['state']='failed_backend';save(state);raise RuntimeError('STARROCKS_BE_NOT_READY; private logs retained')
    with connect(state) as c:
        with c.cursor() as cur:cur.execute('SELECT 1');assert cur.fetchone()==(1,)
    state['state']='running';save(state)
    print('READY StarRocks '+state['server_version']+' SQLTLS '+str(state['port'])+' HTTPSload '+str(state['load_port']))


def stop():
    state,_=load();info=owned(state)
    if info['State']['Running']:docker('stop','-t','30',state['container_id'])
    state['state']='stopped';save(state);print('STOPPED exact owned StarRocks; data retained')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['prepare','start','stop','status']);args=parser.parse_args()
    if args.action=='prepare':prepare()
    elif args.action=='start':start()
    elif args.action=='stop':stop()
    else:
        state,_=load();info=owned(state);print(json.dumps({'run_id':state['run_id'],'running':info['State']['Running'],'state':state['state'],'port':state['port'],'load_port':state['load_port'],'version':state['server_version']}))
if __name__=='__main__':
    try:main()
    except Exception:
        import traceback
        folder=ROOT/'tests/v053/.private';folder.mkdir(exist_ok=True,mode=0o700);(folder/'starrocks-stand-error.txt').write_text(traceback.format_exc());print('STARROCKS_STAND_FAILED; private diagnostics retained');raise SystemExit(1)
