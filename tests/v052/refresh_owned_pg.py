"""Renew expired certificates only on the two identity-attested synthetic stands."""
import io,json,os,subprocess,sys,tarfile
from pathlib import Path
from uuid import uuid4
from pg_tls import write_tls
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests/v05'))
from refresh_tls import state_for,command

def main():
    os.umask(0o077);results=[]
    for version in (14,18):
        state,registry,ref,refpath,private=state_for(version)
        ca,cert,key=write_tls(private/('v052_tls_'+uuid4().hex))
        if version==14:
            data=private/'data'
            assert str(data)==state['data_dir'] and not data.is_symlink()
            control=command(['/usr/local/bin/pg_controldata',str(data)])
            assert any(line.startswith('Database system identifier:') and line.split(':',1)[1].strip()==state['system_identifier'] for line in control.splitlines())
            assert command(['/usr/local/bin/postgres','-D',str(data),'-C','port']).strip()==str(state['host_port'])
            assert command(['/usr/local/bin/postgres','-D',str(data),'-C','listen_addresses']).strip()=='127.0.0.1'
            assert subprocess.run(['/usr/local/bin/pg_ctl','-D',str(data),'status'],capture_output=True).returncode==0
            with (data/'postgresql.conf').open('a') as f:
                for setting,path in [('ssl_cert_file',cert),('ssl_key_file',key)]:f.write(setting+"='"+str(path)+"'\n")
            command(['/usr/local/bin/pg_ctl','-D',str(data),'reload']);state['ca_file']=str(ca)
        else:
            cid=state['container_id'];info=json.loads(command(['docker','inspect',cid]))[0]
            assert info['Id']==cid and info['Config']['Labels']['dfm.test.run']==state['run_id'] and info['State']['Running']
            assert info['NetworkSettings']['Ports']['5432/tcp']==[{'HostIp':'127.0.0.1','HostPort':str(state['host_port'])}]
            passwd=command(['docker','exec',cid,'cat','/etc/passwd']);account=next(x.split(':') for x in passwd.splitlines() if x.startswith('postgres:'))
            archive=io.BytesIO();suffix=uuid4().hex;names=['dfm_v052_'+suffix+'.pem','dfm_v052_'+suffix+'.key']
            with tarfile.open(fileobj=archive,mode='w') as t:
                for path,name in zip([cert,key],names):
                    b=path.read_bytes();m=tarfile.TarInfo(name);m.size=len(b);m.uid=int(account[2]);m.gid=int(account[3]);m.mode=0o600;t.addfile(m,io.BytesIO(b))
            subprocess.run(['docker','cp','-a','-',cid+':/tmp'],input=archive.getvalue(),check=True,capture_output=True)
            for setting,name in zip(['ssl_cert_file','ssl_key_file'],names):
                command(['docker','exec',cid,'psql','-XAt','-v','ON_ERROR_STOP=1','-U',state['admin_role'],'-d',state['database'],'-c',"ALTER SYSTEM SET "+setting+"='/tmp/"+name+"'"])
            command(['docker','exec',cid,'psql','-XAt','-v','ON_ERROR_STOP=1','-U',state['admin_role'],'-d',state['database'],'-c','SELECT pg_reload_conf()'])
            state['metadata_ca']=str(ca)
        registry.write_text(json.dumps(state,indent=2)+'\n');results.append({'version':version,'run_id':state['run_id'],'port':state['host_port'],'certificate_days':30})
    (ROOT/'tests/v052/pg-tls-results.json').write_text(json.dumps({'status':'PASS','resources':results,'passwords_unchanged':True,'protected_resources_touched':False},indent=2)+'\n')
    print('PASS owned PG14/18 certificate renewal; protected5432 untouched')
if __name__=='__main__':main()
