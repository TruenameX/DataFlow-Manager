"""Owned, labelled, loopback-only real MySQL/MariaDB synthetic TLS fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[2]
PRIVATE=ROOT/'tests/v052/.private'
REFERENCE=ROOT/'tests/v052/mysql-stand-reference.json'


def docker(*args):
    result=subprocess.run(['docker',*args],capture_output=True,timeout=120)
    if result.returncode:raise RuntimeError('OWNED_MYSQL_DOCKER_OPERATION_FAILED')
    return result.stdout.decode().strip()


def save(state,registry):
    registry.write_text(json.dumps(state,indent=2)+'\n')
    REFERENCE.write_text(json.dumps({'purpose':state['purpose'],'run_id':state['run_id'],
        'registry':str(registry.relative_to(ROOT)),'resources':state['resources'],'protected_resources_touched':False},indent=2)+'\n')


def load():
    ref=json.loads(REFERENCE.read_text());registry=ROOT/ref['registry']
    assert registry.is_relative_to(PRIVATE) and not registry.is_symlink()
    state=json.loads(registry.read_text());assert state['purpose']=='v052_mysql_mariadb_isolated' and state['run_id']==ref['run_id']
    return state,registry


def create():
    if REFERENCE.exists():raise RuntimeError('USE_REGISTERED_MYSQL_STAND')
    os.umask(0o077);run=uuid4().hex;private=PRIVATE/('mysql_'+run);private.mkdir(parents=True,mode=0o700)
    registry=private/'registry.json';state={'purpose':'v052_mysql_mariadb_isolated','run_id':run,'private_dir':str(private),'resources':{},'protected_resources_touched':False}
    save(state,registry)
    # Existing TLS helper generates a new private CA/key; old fixtures untouched.
    sys.path.insert(0,str(ROOT/'tests/v051'))
    from connector_tls import write_tls
    ca,cert,key=write_tls(private/'tls');(private/'tls').chmod(0o755)
    for path in (ca,cert,key):path.chmod(0o644)
    state['ca_file']=str(ca);save(state,registry)
    network='dfm_v052_mysql_'+run;docker('network','create','--label','dfm.test.run='+run,network)
    state['network']=network;save(state,registry)
    for ident,image in [('mysql','mysql:8.4'),('mariadb','mariadb:11.4')]:
        own=private/ident;own.mkdir(mode=0o700);init=own/'init';init.mkdir(mode=0o755)
        root_password=uuid4().hex;password=uuid4().hex;admin_password=uuid4().hex
        (own/'root_password').write_text(root_password);(own/'auth.json').write_text(json.dumps({'username':'synthetic','password':password}))
        (own/'admin-auth.json').write_text(json.dumps({'username':'fixture_admin','password':admin_password}))
        (own/'root_password').chmod(0o644)
        (init/'fixture.sql').write_text("CREATE DATABASE synthetic CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;\n"+
            "CREATE USER 'synthetic'@'%' IDENTIFIED BY '"+password+"' REQUIRE SSL;\n"+
            "GRANT SELECT, INSERT, UPDATE, SHOW VIEW ON synthetic.* TO 'synthetic'@'%';\n"+
            "CREATE USER 'fixture_admin'@'%' IDENTIFIED BY '"+admin_password+"' REQUIRE SSL;\nGRANT ALL ON synthetic.* TO 'fixture_admin'@'%';\n"+
            "CREATE USER 'readonly'@'%' IDENTIFIED BY '"+password+"' REQUIRE SSL;\nGRANT SELECT, SHOW VIEW ON synthetic.* TO 'readonly'@'%';\n")
        (init/'fixture.sql').chmod(0o644)
        config=own/'server.cnf'
        config.write_text('''[mysqld]
ssl-ca=/etc/dfm/tls/ca.pem
ssl-cert=/etc/dfm/tls/server.pem
ssl-key=/etc/dfm/tls/server.key
require_secure_transport=ON
skip-name-resolve=ON
character-set-server=utf8mb4
collation-server=utf8mb4_bin
max_connections=30
max_allowed_packet=16M
innodb_buffer_pool_size=64M
performance_schema=OFF
'''+('innodb_redo_log_capacity=32M\n' if ident=='mysql' else 'innodb_log_file_size=32M\n'))
        config.chmod(0o644)
        digest=json.loads(docker('image','inspect',image))[0]['RepoDigests'][0]
        prefix='MYSQL' if ident=='mysql' else 'MARIADB'
        cid=docker('create','--name','dfm_v052_'+ident+'_'+run,'--label','dfm.test.run='+run,
            '--network',network,'--memory','1024m','--cpus','1','--pids-limit','256',
            '-p','127.0.0.1::3306','--env',prefix+'_ROOT_PASSWORD_FILE=/run/secrets/root_password',
            '--mount','type=bind,source='+str(own/'root_password')+',target=/run/secrets/root_password,readonly',
            '--mount','type=bind,source='+str(private/'tls')+',target=/etc/dfm/tls,readonly',
            '--mount','type=bind,source='+str(config)+',target=/etc/mysql/conf.d/dfm.cnf,readonly',
            '--mount','type=bind,source='+str(init)+',target=/docker-entrypoint-initdb.d,readonly',
            '--tmpfs','/var/lib/mysql:rw,size=805306368',digest)
        state['resources'][ident]={'container_id':cid,'image':digest,'architecture':'linux/amd64','database':'synthetic','tls':'required certificate+hostname; TLS>=1.2'};save(state,registry)
        docker('start',cid)
        info=json.loads(docker('inspect',cid))[0];port=info['NetworkSettings']['Ports']['3306/tcp'][0]
        assert port['HostIp']=='127.0.0.1' and int(port['HostPort']) not in {5432,3306}
        state['resources'][ident]['port']=int(port['HostPort']);save(state,registry)
    wait()


def wait():
    import pymysql
    from ipaddress import ip_network
    from dataflow_manager.connectors.configuration import MySQLConfig,MariaDBConfig,PasswordAuth
    from dataflow_manager.connectors.mysql import MySQLConnector,MariaDBConnector
    from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget
    state,registry=load();private=Path(state['private_dir'])
    for ident,resource in state['resources'].items():
        info=json.loads(docker('inspect',resource['container_id']))[0]
        assert info['Id']==resource['container_id'] and info['Config']['Labels']['dfm.test.run']==state['run_id']
        policy=NetworkPolicy((NetworkTarget('127.0.0.1',frozenset({resource['port']}),(ip_network('127.0.0.1/32'),)),))
        cls,conf=(MySQLConnector,MySQLConfig) if ident=='mysql' else (MariaDBConnector,MariaDBConfig)
        auth=PasswordAuth.model_validate_json((private/ident/'auth.json').read_text())
        for _ in range(150):
            try:
                with cls(conf(host='127.0.0.1',port=resource['port'],database='synthetic'),auth,policy=policy,ca_file=state['ca_file']) as connector:
                    connector.check();resource['server_version']=connector.server_version
                break
            except Exception:time.sleep(.4)
        else:raise RuntimeError('OWNED_MYSQL_STAND_NOT_READY')
        save(state,registry)
    print('PASS actual MySQL/MariaDB TLS authenticated readiness; versions recorded')


if __name__=='__main__':
    try:
        if '--create' in sys.argv:create()
        else:wait()
    except Exception:
        import traceback
        if REFERENCE.exists():
            state,_=load();(Path(state['private_dir'])/'stand-error.txt').write_text(traceback.format_exc())
        print('MYSQL_STAND_FAILED');raise SystemExit(1)
