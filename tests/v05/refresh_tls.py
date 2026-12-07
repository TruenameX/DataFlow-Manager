"""Renew only the two registered v05 synthetic fixtures when their CA expires."""
from datetime import datetime,timedelta,timezone
import json
import os
from pathlib import Path
import subprocess
from uuid import UUID,uuid4

from cryptography import x509
from tls import write_tls

ROOT=Path(__file__).resolve().parents[2]


def command(args):
    result=subprocess.run(args,capture_output=True,timeout=30)
    if result.returncode:raise RuntimeError('OWNED_FIXTURE_COMMAND_FAILED')
    return result.stdout.decode()


def state_for(version):
    refpath=ROOT/('tests/v05/pg14-reference.json' if version==14 else 'tests/v05/stand-reference.json')
    ref=json.loads(refpath.read_text());run=UUID(ref['run_id']).hex
    registry=ROOT/ref['registry'];expected=ROOT/'tests/integration'/f'pg{version}_resources_{run}.json'
    if registry!=expected:raise RuntimeError('TLS_REGISTRY_IDENTITY')
    state=json.loads(registry.read_text());private=ROOT/'tests/integration'/f'.pg{version}_{run}'
    if (state['purpose']!='v05_execution_isolated' or state['run_id']!=run or state['private_dir']!=str(private)
            or private.is_symlink() or private.stat().st_uid!=os.getuid() or private.stat().st_mode&0o077 or state['host_port']==5432):
        raise RuntimeError('TLS_FIXTURE_IDENTITY')
    return state,registry,ref,refpath,private


def refresh():
    os.umask(0o077)
    for version in (14,18):
        state,registry,ref,refpath,private=state_for(version)
        ca_path=Path(state['ca_file' if version==14 else 'metadata_ca'])
        renew=x509.load_pem_x509_certificate(ca_path.read_bytes()).not_valid_after_utc<datetime.now(timezone.utc)+timedelta(hours=2)
        if version==14:
            if '14.17' not in command(['/usr/local/bin/postgres','--version']):raise RuntimeError('PG14_BINARY_IDENTITY')
            data=private/'data'
            if str(data)!=state['data_dir'] or data.is_symlink():raise RuntimeError('PG14_DATA_IDENTITY')
            control=command(['/usr/local/bin/pg_controldata',str(data)])
            if not any(line.startswith('Database system identifier:') and line.split(':',1)[1].strip()==state['system_identifier'] for line in control.splitlines()):raise RuntimeError('PG14_SYSTEM_IDENTITY')
            for setting,wanted in [('port',str(state['host_port'])),('listen_addresses','127.0.0.1')]:
                if command(['/usr/local/bin/postgres','-D',str(data),'-C',setting]).strip()!=wanted:raise RuntimeError('PG14_ENDPOINT_IDENTITY')
            running=subprocess.run(['/usr/local/bin/pg_ctl','-D',str(data),'status'],capture_output=True,timeout=5).returncode
            if running not in (0,3):raise RuntimeError('PG14_STATUS')
            if renew:
                ca,cert,key=write_tls(private/('renew_tls_'+uuid4().hex))
                with (data/'postgresql.conf').open('a') as stream:
                    for field,path in [('ssl_cert_file',cert),('ssl_key_file',key)]:stream.write(field+"='"+str(path).replace("'","''")+"'\n")
                state['ca_file']=str(ca)
            if running==3:command(['/usr/local/bin/pg_ctl','-D',str(data),'-l',str(private/'server.log'),'-w','start'])
            elif renew:command(['/usr/local/bin/pg_ctl','-D',str(data),'reload'])
        else:
            cid=state['container_id'];info=json.loads(command(['docker','inspect',cid]))[0]
            if info['Id']!=cid or info['Config']['Labels']['dfm.test.run']!=state['run_id']:raise RuntimeError('PG18_CONTAINER_IDENTITY')
            if not info['State']['Running']:
                command(['docker','start',cid]);info=json.loads(command(['docker','inspect',cid]))[0]
            ports=info['NetworkSettings']['Ports']['5432/tcp']
            if len(ports)!=1 or ports[0]['HostIp']!='127.0.0.1' or int(ports[0]['HostPort'])==5432:raise RuntimeError('PG18_LOOPBACK_IDENTITY')
            state['host_port']=int(ports[0]['HostPort']);ref['host_port']=state['host_port']
            state['server_address']=info['NetworkSettings']['Networks'][state['network']]['IPAddress']
            if renew:
                ca,cert,key=write_tls(private/('renew_tls_'+uuid4().hex))
                for source,dest in [(cert,'/tmp/dfm_metadata_cert.pem'),(key,'/tmp/dfm_metadata_key.pem')]:
                    command(['docker','cp',str(source),cid+':'+dest]);command(['docker','exec','--user','root',cid,'chown','postgres:postgres',dest]);command(['docker','exec','--user','root',cid,'chmod','600',dest])
                command(['docker','exec',cid,'psql','-XAt','-v','ON_ERROR_STOP=1','-U',state['admin_role'],'-d',state['database'],'-c','SELECT pg_reload_conf()'])
                state['metadata_ca']=str(ca)
        registry.write_text(json.dumps(state,indent=2)+'\n');refpath.write_text(json.dumps(ref,indent=2)+'\n')


if __name__=='__main__':
    try:refresh();print('PASS registered v05 fixture startup/TLS readiness')
    except Exception as error:print('FIXTURE_REFRESH_FAILED '+type(error).__name__);raise SystemExit(1)
