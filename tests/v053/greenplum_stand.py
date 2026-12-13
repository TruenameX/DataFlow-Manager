"""Identity registered real GPDB7 source-build fixture, never protected PG5432.

The image's stock bootstrap passes a password to gpinitsystem -e. This fixture
replaces it: initialize without -e, then configure password via private stdin SQL
and enable hostssl/SCRAM before declaring readiness. No password in process argv.
"""
import json,os,subprocess,sys,time
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2]
PRIVATE=ROOT/'tests/v053/.private';REF=ROOT/'tests/v053/greenplum-reference.json'
IMAGE='woblerr/greenplum@sha256:48039697ee35216a7e3685072bf949379506da4b06a398c55ee2da97a9a8eae5'


def docker(*args,input=None,timeout=120):
    p=subprocess.run(['docker',*args],input=input,capture_output=True,timeout=timeout)
    if p.returncode:raise RuntimeError('OWNED_GREENPLUM_DOCKER_FAILED')
    return p.stdout.decode().strip()


def save(state,path):
    path.write_text(json.dumps(state,indent=2)+'\n')
    REF.write_text(json.dumps({k:state[k] for k in ('purpose','run_id','container_id','image','port','server_version','architecture','tls') if k in state}|{'registry':str(path.relative_to(ROOT)),'protected_resources_touched':False},indent=2)+'\n')


def load():
    ref=json.loads(REF.read_text());path=(ROOT/ref['registry']).resolve()
    assert path.is_relative_to(PRIVATE) and not path.is_symlink()
    state=json.loads(path.read_text());assert state['purpose']=='v053_greenplum_isolated' and state['run_id']==ref['run_id']
    if state.get('container_id'):
        d=json.loads(docker('inspect',state['container_id']))[0]
        assert d['Config']['Labels']['dfm.test.run']==state['run_id'] and d['Id']==state['container_id']
    return state,path


def sql(state,body):
    return docker('exec','-i','--user','gpadmin',state['container_id'],'/bin/bash','-c',
        'source /usr/local/greenplum-db/greenplum_path.sh; psql -X -v ON_ERROR_STOP=1 -d synthetic',input=body.encode())


def create():
    if REF.exists():raise RuntimeError('USE_REGISTERED_GREENPLUM_STAND')
    os.umask(0o077);run=uuid4().hex;private=PRIVATE/('greenplum_'+run);private.mkdir(parents=True,mode=0o700)
    path=private/'registry.json';state={'purpose':'v053_greenplum_isolated','run_id':run,'private_dir':str(private),
        'image':IMAGE,'architecture':'linux/amd64','tls':'TLS1.2+ CA + original hostname, SCRAM-SHA-256; one coordinator',
        'database':'synthetic','schema':'etl','protected_resources_touched':False};save(state,path)
    sys.path.insert(0,str(ROOT/'tests/v051'));from connector_tls import write_tls
    ca,cert,key=write_tls(private/'tls');state['ca_file']=str(ca)
    # Host dir stays owner-only; key copied with tar to exact labelled container.
    auth={'username':'synthetic','password':uuid4().hex};admin={'username':'fixture_admin','password':uuid4().hex}
    for name,value in [('auth.json',auth),('admin-auth.json',admin)]:
        (private/name).write_text(json.dumps(value));(private/name).chmod(0o600)
    own=private/'bootstrap';own.mkdir(mode=0o755)
    (own/'root.sh').write_text('''#!/bin/bash
set -Eeuo pipefail
mkdir -p /run/sshd
ssh-keygen -A
/usr/sbin/sshd
chown -R gpadmin:gpadmin /data /run/dfm
exec gosu gpadmin /bin/bash /run/dfm/start.sh
''')
    (own/'start.sh').write_text('''#!/bin/bash
set -Eeuo pipefail
source /usr/local/greenplum-db/greenplum_path.sh
export COORDINATOR_DATA_DIRECTORY=/data/coordinator/gpseg-1
if [ ! -f "$COORDINATOR_DATA_DIRECTORY/PG_VERSION" ]; then
 mkdir -p /data/coordinator /data/seg0 /data/seg1
 rm -f /home/gpadmin/.ssh/id_rsa /home/gpadmin/.ssh/id_rsa.pub
 ssh-keygen -q -t ed25519 -N '' -f /home/gpadmin/.ssh/id_ed25519
 cat /home/gpadmin/.ssh/id_ed25519.pub > /home/gpadmin/.ssh/authorized_keys
 chmod 600 /home/gpadmin/.ssh/authorized_keys
 ssh-keyscan -t ed25519 "$(hostname)" > /home/gpadmin/.ssh/known_hosts
 echo "$(hostname)" > /data/hostfile
 cat > /data/gpinitsystem_config <<CFG
ARRAY_NAME="DataFlow synthetic isolated GP7"
SEG_PREFIX=gpseg
PORT_BASE=6000
COORDINATOR_HOSTNAME=$(hostname)
COORDINATOR_DIRECTORY=/data/coordinator
COORDINATOR_PORT=5432
TRUSTED_SHELL=ssh
CHECK_POINT_SEGMENTS=8
ENCODING=UNICODE
MACHINE_LIST_FILE=/data/hostfile
declare -a DATA_DIRECTORY=(/data/seg0 /data/seg1)
DATABASE_NAME=synthetic
CFG
 gpinitsystem -a -c /data/gpinitsystem_config > /data/init.log 2>&1
 # Credentials exist only in this private file and stdin to psql.
 psql -X -v ON_ERROR_STOP=1 -d synthetic < /run/dfm/auth.sql > /data/auth.log 2>&1
 cp /run/dfm/server.pem "$COORDINATOR_DATA_DIRECTORY/server.pem"
 cp /run/dfm/server.key "$COORDINATOR_DATA_DIRECTORY/server.key"
 chmod 600 "$COORDINATOR_DATA_DIRECTORY/server.key"
 cat >> "$COORDINATOR_DATA_DIRECTORY/postgresql.conf" <<CFG
ssl=on
ssl_cert_file='server.pem'
ssl_key_file='server.key'
ssl_min_protocol_version='TLSv1.2'
log_statement='none'
log_min_error_statement=panic
log_connections=off
log_disconnections=off
max_connections=60
shared_buffers='32MB'
CFG
 # Keep only local/internal coordinator/segment trusted access. Published
 # network clients must use the dedicated SCRAM users over TLS.
 cat > "$COORDINATOR_DATA_DIRECTORY/pg_hba.conf" <<CFG
local all all trust
host all gpadmin 127.0.0.1/32 trust
host all gpadmin ::1/128 trust
host all gpadmin $(hostname -i | awk '{print $1}')/32 trust
hostssl synthetic synthetic 0.0.0.0/0 scram-sha-256
hostssl synthetic fixture_admin 0.0.0.0/0 scram-sha-256
host all all 0.0.0.0/0 reject
host all all ::0/0 reject
CFG
 gpstop -a -M fast > /data/stop.log 2>&1
fi
gpstart -a > /data/start.log 2>&1
trap 'gpstop -a -M fast >/data/stop.log 2>&1; exit 0' TERM INT
while true; do sleep 1 & wait $!; done
''')
    # Passwords are random hex; fixture DDL is never application writer SQL.
    (own/'auth.sql').write_text("SET log_statement='none'; SET log_min_error_statement='panic'; SET password_encryption='scram-sha-256';\nCREATE ROLE fixture_admin LOGIN PASSWORD '"+admin['password']+"';\nCREATE ROLE synthetic LOGIN PASSWORD '"+auth['password']+"';\nCREATE SCHEMA etl AUTHORIZATION fixture_admin;\nGRANT USAGE ON SCHEMA etl TO synthetic;\nALTER DEFAULT PRIVILEGES FOR ROLE fixture_admin IN SCHEMA etl GRANT SELECT,INSERT,UPDATE ON TABLES TO synthetic;\nALTER DEFAULT PRIVILEGES FOR ROLE fixture_admin IN SCHEMA etl GRANT USAGE,SELECT ON SEQUENCES TO synthetic;\n")
    for src,name in [(cert,'server.pem'),(key,'server.key')]: (own/name).write_bytes(src.read_bytes())
    for p in own.iterdir():p.chmod(0o600)
    state['network']='dfm_v053_gp_'+run;docker('network','create','--label','dfm.test.run='+run,state['network'])
    cid=docker('create','--name','dfm_v053_greenplum_'+run,'--hostname','dfm-gp-'+run[:12],
        '--label','dfm.test.run='+run,'--label','dfm.test.purpose=v053_greenplum_isolated',
        '--network',state['network'],'--memory','3g','--cpus','2','--pids-limit','512','--shm-size','256m',
        '-p','127.0.0.1::5432','--entrypoint','/bin/bash',IMAGE,'/run/dfm/root.sh')
    state['container_id']=cid;save(state,path)
    docker('cp',str(own)+ '/.',cid+':/run/dfm')
    docker('start',cid)
    d=json.loads(docker('inspect',cid))[0];port=d['NetworkSettings']['Ports']['5432/tcp'][0]
    assert port['HostIp']=='127.0.0.1' and int(port['HostPort'])!=5432
    state['port']=int(port['HostPort']);save(state,path)
    wait()


def wait():
    import psycopg
    state,path=load();private=Path(state['private_dir']);auth=json.loads((private/'auth.json').read_text())
    error=None
    for _ in range(180):
        try:
            with psycopg.connect(host='127.0.0.1',hostaddr='127.0.0.1',port=state['port'],dbname=state['database'],
                user=auth['username'],password=auth['password'],sslmode='verify-full',sslrootcert=state['ca_file'],
                sslcertmode='disable',require_auth='scram-sha-256',gssencmode='disable',connect_timeout=2,passfile=os.devnull) as c:
                raw=c.execute('SELECT version()').fetchone()[0]
                import re
                match=re.search(r'Greenplum Database\s+(\d+\.\d+\.\d+)',raw)
                assert match and match[1]=='7.1.0' and c.info.server_version//10000==12
                state['server_version']=match[1];state['native_server_version']=raw
                state['segments']=c.execute('SELECT count(*) FROM gp_segment_configuration WHERE content>=0 AND role=\'p\'').fetchone()[0]
                state['tls_protocol']=c.execute('SELECT version FROM pg_stat_ssl WHERE pid=pg_backend_pid()').fetchone()[0]
                assert state['segments']==2
                save(state,path);print('PASS real Greenplum7.1.0 TLS/SCRAM / 2segments readiness');return
        except Exception as e:error=e;time.sleep(.5)
    (private/'readiness-error.txt').write_text(repr(error));raise RuntimeError('GREENPLUM_NOT_READY')


if __name__=='__main__':
    try:
        if '--create' in sys.argv:create()
        else:wait()
    except BaseException:
        import traceback
        if REF.exists():
            try:s,_=load();(Path(s['private_dir'])/'stand-error.txt').write_text(traceback.format_exc())
            except Exception:pass
        print('GREENPLUM_STAND_FAILED');raise SystemExit(1)
