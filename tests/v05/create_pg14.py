"""Create a NEW private PG14 cluster; never select a pre-existing server."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from uuid import uuid4

import psycopg

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'))
from tls import write_tls


def main():
    os.umask(0o077)
    binaries=Path('/usr/local/bin')
    version=subprocess.run([str(binaries/'postgres'),'--version'],capture_output=True,check=True).stdout.decode()
    if '14.17' not in version:raise RuntimeError('PG14_BINARY_IDENTITY')
    if len(sys.argv)==3 and sys.argv[1]=='--resume':
        from uuid import UUID
        run=UUID(sys.argv[2]).hex
        registry=ROOT/'tests/integration'/('pg14_resources_'+run+'.json')
        state=json.loads(registry.read_text());private=ROOT/'tests/integration'/('.pg14_'+run)
        if state['run_id']!=run or state['private_dir']!=str(private) or state['purpose']!='v05_execution_isolated' or state['state']!='initialized' or state['host_port']==5432:raise RuntimeError('RESUME_IDENTITY')
        status=subprocess.run([str(binaries/'pg_ctl'),'-D',str(private/'data'),'status'],capture_output=True)
        if status.returncode!=3:raise RuntimeError('RESUME_NOT_STOPPED')
        with (private/'data/postgresql.conf').open('a') as stream:stream.write("unix_socket_directories=''\n")
        started=subprocess.run([str(binaries/'pg_ctl'),'-D',str(private/'data'),'-l',str(private/'server.log'),'-w','start'],capture_output=True)
        if started.returncode:raise RuntimeError('RESUME_START_FAILED')
        attest(state,registry,private)
        return
    run=uuid4().hex;private=ROOT/'tests/integration'/('.pg14_'+run);private.mkdir(mode=0o700)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    if port==5432:raise RuntimeError('PROTECTED_PORT')
    admin='e05_admin_'+run[:12];password=uuid4().hex
    (private/'admin_password').write_text(password+'\n')
    ca,cert,key=write_tls(private/'tls')
    def command(args):
        result=subprocess.run(args,capture_output=True)
        if result.returncode:raise RuntimeError('PG14_COMMAND_FAILED')
    command([str(binaries/'initdb'),'-D',str(private/'data'),'--username='+admin,'--pwfile='+str(private/'admin_password'),
        '--auth=scram-sha-256','--encoding=UTF8','--locale=C'])
    (private/'socket').mkdir(mode=0o700)
    config=(private/'data/postgresql.conf')
    with config.open('a') as stream:
        for line in ["listen_addresses='127.0.0.1'",f'port={port}',"unix_socket_directories=''",
            'max_connections=25',"shared_buffers='32MB'","work_mem='4MB'",'ssl=on',f"ssl_cert_file='{cert}'",f"ssl_key_file='{key}'",
            "log_error_verbosity='terse'",'log_parameter_max_length=0','log_parameter_max_length_on_error=0']:
            stream.write(line+'\n')
    (private/'data/pg_hba.conf').write_text('hostssl all all 127.0.0.1/32 scram-sha-256\nhostnossl all all 127.0.0.1/32 reject\n')
    registry=ROOT/'tests/integration'/('pg14_resources_'+run+'.json')
    state={'run_id':run,'purpose':'v05_execution_isolated','private_dir':str(private),'data_dir':str(private/'data'),
        'host_port':port,'admin_role':admin,'database':'postgres','ca_file':str(ca),'state':'initialized','protected_resources_touched':False}
    registry.write_text(json.dumps(state,indent=2)+'\n')
    command([str(binaries/'pg_ctl'),'-D',str(private/'data'),'-l',str(private/'server.log'),'-w','start'])
    attest(state,registry,private)


def attest(state,registry,private):
    with psycopg.connect(host='127.0.0.1',hostaddr='127.0.0.1',port=state['host_port'],dbname='postgres',user=state['admin_role'],password=(private/'admin_password').read_text().strip(),
        sslmode='verify-full',sslrootcert=state['ca_file'],sslcertmode='disable',require_auth='scram-sha-256',gssencmode='disable',passfile=os.devnull) as conn:
        require=conn.execute('SELECT system_identifier::text FROM pg_control_system()').fetchone()[0]
        if conn.info.server_version//10000!=14:raise RuntimeError('PG14_SERVER_IDENTITY')
        state.update(system_identifier=require,pid=int((private/'data/postmaster.pid').read_text().splitlines()[0]),state='running')
    registry.write_text(json.dumps(state,indent=2)+'\n')
    (ROOT/'tests/v05/pg14-reference.json').write_text(json.dumps({'registry':str(registry.relative_to(ROOT)),'run_id':state['run_id'],
        'host_port':state['host_port'],'version':'14.17','purpose':'new isolated v05 execution fixture','protected_resources_touched':False},indent=2)+'\n')
    print('PASS new registered private PG14.17 TLS fixture')


if __name__=='__main__':
    try:main()
    except Exception as error:
        print('PG14_CREATION_FAILED '+(str(error) if isinstance(error,RuntimeError) else type(error).__name__),file=sys.stderr);sys.exit(1)
