"""Resume only the attested e401 disposable stand and restore stopped state.

No existing stand schema/configuration or target certificates are changed.
Public results are aggregate; potentially sensitive subprocess output remains
only in the stand's owner-only directory.
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'tests/integration'
RUN = 'e401f3ef1f594977801e4ce6c0321c85'
REGISTRY = BASE / ('pg18_resources_' + RUN + '.json')
OUT = Path(__file__).resolve().parent


def require(value, code):
    if not value:
        raise RuntimeError(code)


def command(args, **kw):
    r = subprocess.run(args, capture_output=True, timeout=kw.pop('timeout', 30), **kw)
    require(r.returncode == 0, 'COMMAND_FAILED_' + Path(args[0]).name)
    return r.stdout


def inspect(state):
    return json.loads(command(['docker', 'inspect', state['container_id']]))[0]


def main():
    state = json.loads(REGISTRY.read_text())
    private = Path(state['private_dir'])
    require(private == BASE / ('.pg18_' + RUN) and private.is_dir() and not private.is_symlink()
            and private.stat().st_uid == os.getuid() and private.stat().st_mode & 0o077 == 0, 'PRIVATE_DIR')
    info = inspect(state)
    name = 'dfm_pg18_' + RUN
    require(info['Id'] == state['container_id'] and info['Name'] == '/' + name
            and info['Config']['Labels'].get('dfm.test.run') == RUN
            and info['Image'] == state['image_id'] and info['State']['Status'] == 'exited', 'STOPPED_IDENTITY')
    bindings = info['HostConfig']['PortBindings']['5432/tcp']
    require(len(bindings) == 1 and bindings[0]['HostIp'] == '127.0.0.1'
            and bindings[0]['HostPort'] in ('', str(state['host_port']))
            and state['host_port'] != 5432, 'PORT_IDENTITY')
    require(any(m.get('Name') == state['volume'] and m.get('Destination') == '/var/lib/postgresql' for m in info['Mounts']), 'VOLUME')
    require(set(info['NetworkSettings']['Networks']) == {state['network']}, 'NETWORK')
    for kind in ('volume', 'network'):
        resource = json.loads(command(['docker', kind, 'inspect', state[kind]]))[0]
        require(resource['Labels'].get('dfm.test.run') == RUN, 'RESOURCE_LABEL')
    target = ROOT / 'tests/spike003_86d346a49a7e493a8e200143e77f401d'
    require(subprocess.run(['/usr/local/bin/pg_ctl','-D',str(target/'data'),'status'],capture_output=True).returncode == 3, 'PG14_NOT_STOPPED')
    env = {k:v for k,v in os.environ.items() if not k.startswith('PG')}
    env.update(DFM_DB_HOST='127.0.0.1',DFM_DB_PORT=str(state['host_port']),DFM_DB_NAME=state['database'],
        DFM_DB_USER=state['test_role'],DFM_DB_PASSWORD=(private/'test_password').read_text().strip(),
        DFM_DB_POOL_SIZE='2',DFM_DB_MAX_OVERFLOW='1',DFM_DB_POOL_TIMEOUT='5',DFM_DB_CONNECT_TIMEOUT='3',
        DFM_DB_POOL_PRE_PING='true',DFM_DB_POOL_RECYCLE='1800',DFM_DB_ISOLATION_LEVEL='READ COMMITTED',
        DFM_TEST_INTEGRATION='YES',DFM_TEST_OWNER_APPROVED='YES',DFM_TEST_ISOLATED_SERVER='YES',
        DFM_TEST_SQL_APPROVED='YES',DFM_TEST_INVENTORY_VERIFIED='YES',DFM_TEST_APPROVED_DATABASE=state['database'],
        DFM_TEST_APPROVED_TEST_ROLE=state['test_role'],DFM_TEST_PREPARATION_ROLE=state['preparation_role'],
        DFM_TEST_EXCLUDED_RESOURCES='dataflow_pgdata,task004_4ad4a493c281,dataflow_app,dataflow_test',
        DFM_TEST_RUN_ID=str(UUID(hex=RUN)),DFM_TEST_EXPECTED_SERVER_ADDRESS=state['server_address'],
        DFM_TEST_APPROVED_CLIENT_PORT=str(state['host_port']),DFM_TEST_STAND_REGISTRY=str(REGISTRY),
        DFM_TEST_LEDGER_PATH=str(BASE/('task005_ledger_'+RUN+'.jsonl')))
    spec=importlib.util.spec_from_file_location('_release_gate',BASE/'isolated_pg18_gate.py')
    gate=importlib.util.module_from_spec(spec); spec.loader.exec_module(gate)
    evidence={'run_id':RUN,'container_id':state['container_id'],'host_port':state['host_port'],
              'initial_pg18':'exited','initial_pg14':'stopped','results':[]}
    def save():
        (OUT/'live_results.json').write_text(json.dumps(evidence,indent=2)+'\n')
    started=False
    try:
        command(['docker','start',state['container_id']]); started=True
        running = inspect(state)
        require(running['Id'] == state['container_id'] and running['State']['Running']
                and running['Config']['Labels'].get('dfm.test.run') == RUN, 'RUNNING_IDENTITY')
        ports = running['NetworkSettings']['Ports']['5432/tcp']
        require(len(ports) == 1 and ports[0]['HostIp'] == '127.0.0.1', 'RUNNING_BINDING')
        port = int(ports[0]['HostPort'])
        require(1024 <= port <= 65535 and port != 5432, 'RUNNING_PORT')
        address = running['NetworkSettings']['Networks'][state['network']]['IPAddress']
        evidence['previous_endpoint'] = {'host_port':state['host_port'],'server_address':state['server_address']}
        state['host_port'], state['server_address'] = port, address
        state['release_endpoint_refresh'] = {'previous':evidence['previous_endpoint'],'host_port':port,'server_address':address}
        REGISTRY.write_text(json.dumps(state,indent=2)+'\n')
        env.update(DFM_DB_PORT=str(port),DFM_TEST_APPROVED_CLIENT_PORT=str(port),DFM_TEST_EXPECTED_SERVER_ADDRESS=address)
        evidence.update(host_port=port,server_address=address)
        for _ in range(90):
            r=subprocess.run(['docker','exec',state['container_id'],'pg_isready','-U',state['admin_role'],'-d','postgres'],capture_output=True)
            if r.returncode==0: break
            time.sleep(.25)
        else: raise RuntimeError('PG18_START_TIMEOUT')
        gate.verify_stand(env)
        evidence['running_identity']='PASS';save()
        runs=[('integration',[sys.executable,'-m','pytest','-q','tests/integration','--tb=short']),
              ('e2e',[sys.executable,'tests/e2e_pg18_pg14.py',RUN]),
              ('runbook',[sys.executable,'tests/runbook_live_validation.py',RUN]),
              ('backup_restore',[sys.executable,'tests/backup_restore_live.py',RUN])]
        if len(sys.argv) > 1:
            requested = set(sys.argv[1:])
            require(requested <= {label for label, _ in runs}, 'UNKNOWN_SCENARIO')
            runs = [(label, args) for label, args in runs if label in requested]
        for label,args in runs:
            gate.verify_stand(env)
            r=subprocess.run(args,cwd=ROOT,env=env if label=='integration' else {k:v for k,v in os.environ.items() if not k.startswith('PG')},capture_output=True,timeout=600)
            raw=r.stdout+r.stderr
            rawfile=private/('release_'+label+'_'+uuid4().hex+'.log')
            fd=os.open(rawfile,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as stream:stream.write(raw)
            report=raw.decode('utf-8','replace')
            # Never emit raw failure diagnostics from a DB/HTTP harness.
            summary=re.findall(r'\d+ (?:passed|failed|skipped|errors?|warnings?)',report)
            lines=[v for v in report.splitlines() if v.startswith(('PASS ','E2E FAILED:','BACKUP_RESTORE_FAILED','RUNBOOK_FAILED'))]
            evidence['results'].append({'scenario':label,'returncode':r.returncode,'status':'PASS' if r.returncode==0 else 'FAIL','summary':summary,'safe_output':lines,'private_log':str(rawfile)})
            save();print(label,evidence['results'][-1]['status'],summary,flush=True)
            if r.returncode:raise RuntimeError('LIVE_'+label.upper()+'_FAILED')
    finally:
        if started:
            gate.verify_stand(env)
            command(['docker','stop','--time','15',state['container_id']],timeout=30)
        evidence['final_pg18']=inspect(state)['State']['Status']
        evidence['final_pg14']='stopped' if subprocess.run(['/usr/local/bin/pg_ctl','-D',str(target/'data'),'status'],capture_output=True).returncode==3 else 'NOT_STOPPED'
        save()
        require(evidence['final_pg18']=='exited' and evidence['final_pg14']=='stopped','FINAL_CLEANUP')

if __name__=='__main__':
    try:main()
    except Exception as error:
        print('LIVE_ACCEPTANCE_FAILED',type(error).__name__,str(error) if isinstance(error,RuntimeError) else '',file=sys.stderr)
        sys.exit(1)
