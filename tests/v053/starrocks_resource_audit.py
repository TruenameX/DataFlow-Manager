"""Read-only own-stand resource/secret audit; never emits known secrets."""
import json,re,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(Path(__file__).parent))
from starrocks_stand import load,owned


def main():
    state,_=load();info=owned(state);private=Path(state['private_dir']);limits=info['HostConfig']
    assert info['State']['Running'] and limits['Memory']==4*1024**3
    assert limits['NanoCpus']==2*10**9 and limits['PidsLimit']==512
    assert set(info['NetworkSettings']['Ports'])=={'9030/tcp','8443/tcp'}
    assert all(v['HostIp']=='127.0.0.1' for ports in info['NetworkSettings']['Ports'].values() for v in ports)
    secrets={json.loads((private/n).read_text())['password'].encode() for n in ('auth.json','admin-auth.json')}
    secrets.update(s.encode() for s in re.findall(r'ssl_(?:key|keystore)_password\s*=\s*(\S+)',(private/'fe.conf').read_text()))
    assert len(secrets)==3 and all(len(s)>=16 for s in secrets)
    arguments=subprocess.check_output(['docker','top',state['container_id'],'-eo','pid,args'],timeout=10)
    environment=json.dumps(info['Config']['Env']).encode()
    assert not any(s in arguments or s in environment for s in secrets),'OWNED_SECRET_IN_PROCESS_TRANSPORT'
    logs=[]
    for folder in ('fe-log','be-log','supervisor-log'):
        for path in (private/folder).rglob('*'):
            if not path.is_file() or path.is_symlink():continue
            if path.stat().st_size>64*1024**2:raise RuntimeError('OWN_LOG_AUDIT_BUDGET')
            raw=path.read_bytes()
            assert not any(s in raw for s in secrets),'OWNED_SECRET_IN_NATIVE_LOG'
            logs.append(str(path.relative_to(private)))
    stat=subprocess.check_output(['docker','stats','--no-stream','--format','{{.MemUsage}}',state['container_id']],timeout=15).decode().strip()
    result={'status':'PASS','run_id':state['run_id'],'container_id':state['container_id'],'memory_limit_bytes':limits['Memory'],
        'cpus':2,'pid_limit':512,'actual_memory_observation':stat,'loopback_only_sqltls_and_https_ports':True,
        'known_fixture_secrets_checked':len(secrets),'known_secret_matches':0,'native_log_files_checked':len(logs),
        'known_secrets_absent_from_arguments_and_docker_environment':True,'native_logs_scope':'Current own native FE/BE/supervisor logs only; private credential/config/TLS files intentionally not public.',
        'synthetic_only':True,'protected_resources_touched':False}
    (ROOT/'tests/v053/starrocks-resource-audit.json').write_text(json.dumps(result,indent=2)+'\n')
    print('PASS StarRocks owned resource limits / fixed ingress / known-secret args/environment/native-log audit')
if __name__=='__main__':main()
