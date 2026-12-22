"""Fresh ST05 TA06 profile. Run from root with env -i PATH=/usr/local/bin:/usr/bin:/bin .venv/bin/python -ISB tests/v056/integration.py"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from types import ModuleType
from uuid import UUID, uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ST = ROOT/'tests/v054/st05'
RAW = subprocess.run
PYTHON = sys.executable
IMAGE = 'postgres:18.6-bookworm'
EXPECTED = 'sha256:107127087bab983e534546e8c30085e2ae04e4d805da656d1aee9340e5957fac'
ENV = {'PATH':'/usr/local/bin:/usr/bin:/bin'}
LABELS = '"Labels":{"dfm.test.run":{{json (index .Labels "dfm.test.run")}},"dfm.v056":{{json (index .Labels "dfm.v056")}}}'
C = '[{"Id":{{json .Id}},"Name":{{json .Name}},"Image":{{json .Image}},"Config":{'+LABELS.replace('.Labels ','.Config.Labels ')+'},"State":{"Running":{{json .State.Running}}},"HostConfig":{"NetworkMode":{{json .HostConfig.NetworkMode}},"Privileged":{{json .HostConfig.Privileged}},"PortBindings":{{json .HostConfig.PortBindings}},"Memory":{{json .HostConfig.Memory}},"MemorySwap":{{json .HostConfig.MemorySwap}},"NanoCpus":{{json .HostConfig.NanoCpus}},"PidsLimit":{{json .HostConfig.PidsLimit}}},"Mounts":{{json .Mounts}},"NetworkSettings":{"Networks":{{json .NetworkSettings.Networks}},"Ports":{{json .NetworkSettings.Ports}}}}]'
N = '[{"Id":{{json .Id}},"Name":{{json .Name}},"Driver":{{json .Driver}},"Containers":{{json .Containers}},'+LABELS+'}]'
V = '[{"Name":{{json .Name}},"Driver":{{json .Driver}},"Options":{{json .Options}},'+LABELS+'}]'
I = '[{"Id":{{json .Id}},"RepoDigests":{{json .RepoDigests}}}]'


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    with path.open('x') as out:
        json.dump(data, out, sort_keys=True, indent=2)
        out.flush()
        os.fsync(out.fileno())


def digest(path):
    assert path.resolve(strict=True)==path and path.is_file()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def modules():
    session=ModuleType('session')
    entry=ST/'st06c/session.py'
    assert digest(entry)=='2f637f4afcaf83ef669970ff7e65e7e734918bed6291d74b19c57ed0bfcb6b5b'
    session.__file__=str(entry)
    exec(compile(entry.read_bytes(),str(entry),'exec'),vars(session))
    p,tree,r,sources=session.load()
    return session,p,tree,r,sources


class Adapter:
    def __init__(self, plan, r, work, cleanup=False):
        self.plan, self.r, self.work, self.cleanup = plan,r,work,cleanup
        self.uid=plan['uid']
        self.n='dfm_pg18_'+self.uid
        self.names=dict(container=self.n,network=self.n+'_net',volume=self.n+'_vol')
        self.labels={'dfm.test.run':self.uid,'dfm.v056':plan['nonce']}
        self.journal=Path(plan['journal'])
        self.ids={k:read(self.journal/k) for k in self.names if (self.journal/k).exists()}
        self.endpoint=Path(plan['socket'])

    def check(self):
        assert self.r.endpoint(self.endpoint)==self.plan['endpoint']
        if not self.cleanup:
            assert (self.work/'open').exists()
            assert time.time()<self.plan['wall'] and time.monotonic()<self.plan['monotonic']

    def invoke(self, *args, data=None):
        self.check()
        with (self.work/'lease').open('rb') as guard:
            fcntl.flock(guard,fcntl.LOCK_SH|fcntl.LOCK_NB)
            self.check()
            result=RAW(['/usr/local/bin/docker','--host','unix://'+str(self.endpoint),*args],
                env=dict(ENV,HOME=str(self.work),DOCKER_CONFIG=str(self.work/'docker'),TMPDIR=str(self.work)),
                input=data,stdin=subprocess.DEVNULL if data is None else None,capture_output=True,timeout=60,
                close_fds=True,pass_fds=(guard.fileno(),))
        self.check()
        return result

    def cli(self,*args):
        result=self.invoke(*args)
        if result.returncode:
            raise RuntimeError('docker '+args[0])
        return result.stdout.decode().strip()

    def inspect(self,kind):
        key=self.ids[kind]
        fmt={'container':C,'network':N,'volume':V}[kind]
        v,=json.loads(self.cli(kind,'inspect','--format',fmt,key))
        assert v.get('Config',v)['Labels']==self.labels
        if kind=='container':
            assert v['Name']=='/'+self.n and v['Id']==key and v['Image']==EXPECTED
            cfg=v['HostConfig']
            assert cfg['NetworkMode']==self.names['network'] and not cfg['Privileged']
            assert cfg['Memory']==cfg['MemorySwap']==768*1024**2
            assert cfg['NanoCpus']==10**9 and cfg['PidsLimit']==128
            assert cfg['PortBindings']=={'5432/tcp':[dict(HostIp='127.0.0.1',HostPort='')]}
            mount,=v['Mounts']
            assert (mount['Type'],mount['Name'],mount['Destination'])==('volume',self.names['volume'],'/var/lib/postgresql')
            if v['State']['Running']:
                net=v['NetworkSettings']
                assert set(net['Networks'])=={self.names['network']}
                assert net['Networks'][self.names['network']]['NetworkID']==self.ids['network']
                port,=net['Ports']['5432/tcp']
                assert port['HostIp']=='127.0.0.1' and 1024<=int(port['HostPort'])<=65535 and int(port['HostPort'])!=5432
        elif kind=='network':
            assert v['Id']==key and v['Name']==self.names[kind] and v['Driver']=='bridge'
            assert set(v['Containers'] or {})<=set([self.ids.get('container')])
        else:
            assert v['Name']==key==self.names[kind] and v['Driver']=='local'
            assert v['Options']==dict(type='tmpfs',device='tmpfs',o='size=256m')
        return v

    def create(self,kind,*args):
        assert not self.cleanup and kind not in self.ids
        save(self.journal/(kind+'.pending'),self.names[kind])
        key=self.cli(kind,'create','--label','dfm.v056='+self.plan['nonce'],*args)
        if kind=='volume':
            assert key==self.names[kind]
        else:
            self.r.identifier(key)
        self.ids[kind]=key
        save(self.journal/kind,key)
        self.inspect(kind)
        return key

    def run(self, cmd, **kw):
        args=tuple(cmd)
        if args==(sys.executable,'-m','pytest','-q','tests/integration'):
            assert Path(kw['cwd'])==self.work and kw['env']['DFM_TEST_RUN_ID']==str(UUID(self.uid))
            self.check()
            return RAW([PYTHON,'-ISB',str(self.work/'integration.py'),'pytest'],**kw)
        if args[0]!='docker':
            return RAW(cmd,**kw)
        a=args[1:]
        data=kw.get('input')
        if a==('image','inspect',IMAGE):
            out=self.cli('image','inspect','--format',I,IMAGE)
            assert json.loads(out)[0]['Id']==EXPECTED
        elif a[:2] in [('network','create'),('volume','create')]:
            assert a[-1]==self.names[a[0]]
            opts=['--opt','type=tmpfs','--opt','device=tmpfs','--opt','o=size=256m'] if a[0]=='volume' else []
            out=self.create(a[0],*opts,*a[2:])
        elif a[0]=='run':
            password=self.work/'tests/integration'/('.pg18_'+self.uid)/'admin_password'
            assert password.resolve(strict=True)==password and password.stat().st_mode&0o777==0o600
            idx=a.index(str(password)+':/run/dfm_admin_password:ro')
            assert a[idx-1]=='-v' and a.count('-v')==2 and EXPECTED in a and a[1:4]==('-d','--name',self.n)
            out=self.create('container','--pull=never','--memory=768m','--memory-swap=768m','--cpus=1',
                '--pids-limit=128','--log-driver=json-file','--log-opt=max-size=1m','--log-opt=max-file=1',
                *a[2:idx-1],*a[idx+1:])
            assert not self.inspect('network')['Containers']
            self.inspect('volume')
            self.cli('cp',str(password),out+':/run/dfm_admin_password')
            self.cli('start',out)
            info=self.inspect('container')
            save(self.journal/'port',int(info['NetworkSettings']['Ports']['5432/tcp'][0]['HostPort']))
        elif a[:2]==('network','inspect'):
            assert a[2]==self.names['network']
            out=json.dumps([self.inspect('network')])
        elif a[0]=='inspect':
            assert a[-1]==self.ids['container']
            info=self.inspect('container')
            if len(a)==2:
                out=json.dumps([info])
            else:
                assert a[1:3]==('--format','{{.State.Running}}')
                out=str(info['State']['Running']).lower()
        elif a[0] in ('logs','exec','stop'):
            assert self.ids['container'] in a
            if a[0]=='stop':self.inspect('container')
            return self.invoke(*a,data=data)
        else:
            assert a in [('ps','-aq','--filter','name=^/'+self.n+'$'),
                ('volume','ls','-q','--filter','name=^'+self.names['volume']+'$'),
                ('network','ls','-q','--filter','name=^'+self.names['network']+'$')]
            out=self.cli(*a)
        return subprocess.CompletedProcess(args,0,out.encode(),b'')

    def discover(self,kind):
        opts=['-a'] if kind=='container' else []
        if kind!='volume':opts.append('--no-trunc')
        fmt='{{.Name}}' if kind=='volume' else '{{.ID}}'
        result=self.cli(kind,'ls',*opts,'--filter','label=dfm.test.run='+self.uid,'--format',fmt).splitlines()
        assert len(result)<=1
        if not result:return None
        return result[0] if kind=='volume' else self.r.identifier(result[0])

    def remove(self):
        assert self.cleanup
        for kind in ('network','volume','container'):
            pending=(self.journal/(kind+'.pending')).exists()
            for _ in range(10):
                value=self.discover(kind)
                if value or not pending:break
                time.sleep(.2)
            assert pending==bool(value) and self.ids.get(kind,value)==value
            if value:self.ids[kind]=value
        for kind in self.ids:self.inspect(kind)
        for kind in ('container','volume','network'):
            if kind not in self.ids:continue
            obj=self.inspect(kind)
            key=self.ids[kind]
            if kind=='container' and obj['State']['Running']:
                self.cli('stop',key)
                assert not self.inspect(kind)['State']['Running']
            if kind=='network':assert not obj['Containers']
            self.cli(kind,'rm',key)
            assert not self.discover(kind)
            if kind=='volume':
                assert not self.cli(kind,'ls','-q','--filter','name=^'+key+'$')
            else:
                opts=['-a'] if kind=='container' else []
                assert not self.cli(kind,'ls',*opts,'--filter','id='+key,'-q')
        save(self.journal/'removed',self.ids)


def child(mode):
    import runpy
    base=Path.cwd()
    assert base==HERE and base.parent==Path('/private/tmp') and base.name.startswith('dfm-ta06-')
    plan=read(base/'intent')
    assert plan['work']==str(base) and plan['uid'] in base.name
    assert digest(base/'integration.py')==plan['launcher']
    for name in ('tree','recovery'):
        assert digest(base/(name+'.py'))==plan[name]
    from types import SimpleNamespace
    tree=SimpleNamespace(**runpy.run_path(str(base/'tree.py')))
    r=SimpleNamespace(**runpy.run_path(str(base/'recovery.py')))
    tree.admit(base,mode)
    adapter=Adapter(plan,r,base)
    adapter.check()
    if mode=='pytest':
        import pytest
        subprocess.run=adapter.run
        raise SystemExit(pytest.main(['-q','-p','no:cacheprovider','--tb=no','tests/integration']))
    assert mode=='stand' and os.getppid()==plan['observer']
    legacy=ModuleType('legacy')
    entry=base/'tests/v054/legacy_integration.py'
    legacy.__file__=str(entry)
    exec(compile(entry.read_bytes(),str(entry),'exec'),vars(legacy))
    legacy.uuid4=lambda:UUID(plan['uid'])
    legacy.subprocess=adapter
    legacy.run()


def main():
    s,p,tree,r,sources=modules()
    s.cli_check()
    uid=uuid4().hex
    journal=HERE/'integration'/uid
    journal.mkdir(mode=0o700,parents=True)
    print('admission',uid,flush=True)
    plan=dict(uid=uid,observer=os.getpid(),nonce=uuid4().hex,socket=str(s.SOCK),endpoint=r.endpoint(s.SOCK),
              monotonic=time.monotonic()+720,wall=time.time()+720,journal=str(journal),launcher=digest(Path(__file__)),
              image=EXPECTED,profile='v056 TA06',revision='0010_storage')
    cancelled=[]
    for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):
        signal.signal(sig,lambda *_: cancelled.append(True))
    def expired():
        return bool(cancelled) or time.time()>=plan['wall'] or time.monotonic()>=plan['monotonic']
    base=Path(tempfile.mkdtemp(dir='/private/tmp',prefix='dfm-ta06-'+uid+'-'))
    st=base.lstat()
    assert base.resolve()==base and st.st_uid==os.getuid() and st.st_mode&0o777==0o700
    plan['work']=str(base)
    runtime=base/'runtime'
    result=dict(run_id=uid,tests='NOT RUN',cleanup='NOT VERIFIED')
    try:
        for name in ('tree','recovery'):
            body=sources[name].encode()
            (base/(name+'.py')).write_bytes(body)
            plan[name]=hashlib.sha256(body).hexdigest()
        (base/'integration.py').write_bytes(p.checked(Path(__file__),plan['launcher']))
        save(journal/'intent',plan)
        save(base/'intent',plan)
        manifest=json.loads(p.checked(ST/'CANDIDATE_MANIFEST.json',
            '69484f7e37b7a22a097ce41bde1327862e0dd85426063d27c2cd8cb6e80da991'))['sha256']
        pins={k:v for k,v in manifest.items() if k in ('alembic.ini','pyproject.toml','tests/task005_profile.py',
            'tests/task005_readiness.py','tests/v054/legacy_integration.py',
            'tests/spike003_86d346a49a7e493a8e200143e77f401d/ca.pem') or
            (k.startswith(('migrations/','tests/integration/')) and k.endswith('.py'))}
        project=(ROOT/'pyproject.toml').read_bytes()
        assert hashlib.sha256(project.replace(b'0.5.6.dev0',b'0.5.4.dev0').replace(b'lakehouse = ["pyiceberg==0.12.0","pyarrow==26.0.1","fastavro>=1.12"]\n',b'')).hexdigest()==manifest['pyproject.toml']
        pins['pyproject.toml']=digest(ROOT/'pyproject.toml')
        pins.update({str(f.relative_to(ROOT)):digest(f) for f in (ROOT/'src').rglob('*.py') if f.is_file()})
        save(journal/'inputs',pins)
        for k,v in pins.items():
            p.stage(runtime if k.startswith('src/') else base,k,v)
        tree.prepare(base,runtime,p.SITE,p.DEPS,plan['monotonic'],sources['tree'].encode())
        assert not expired()
        env=dict(ENV,HOME=str(base),TMPDIR=str(base),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',NO_PROXY='127.0.0.1')
        proc=subprocess.Popen([PYTHON,'-ISB',str(base/'integration.py'),'stand'],env=env,cwd=base,
            stdin=subprocess.DEVNULL,close_fds=True,start_new_session=True)
        try:
            tree.supervise(base,proc,plan['monotonic'],expired,lambda:save(journal/'launcher',proc.pid))
        finally:
            outcome=base/'tests/v054/integration-results.json'
            if outcome.exists():
                status=read(outcome)
                assert status['run_id']==uid
                result.update(tests=status.get('pytest_summary',[]),audit=status.get('posttest_log_audit'),
                              stopped=status.get('stopped'),status=status['status'])
        assert not expired() and result['tests']==['22 passed'] and result['status']=='PASS'
    finally:
        try:
            assert os.path.samestat(st,base.lstat()) and read(journal/'intent')==plan
            if (base/'lease').exists():
                tree.drain(base,timeout=70)
                Adapter(plan,r,base,cleanup=True).remove()
            pids=set()
            if (base/'members').exists():
                pids={int(line.split()[0]) for line in (base/'members').read_text().splitlines()}
                save(journal/'members',sorted(pids))
            for pid in pids:
                state=RAW(['/bin/ps','-p',str(pid),'-o','pid='],capture_output=True)
                assert state.returncode==1 and not state.stdout.strip() and not state.stderr
            if (journal/'port').exists():
                port=read(journal/'port')
                assert port!=5432
                state=RAW(['/usr/sbin/lsof','-nP','-iTCP@127.0.0.1:'+str(port),'-Fp'],capture_output=True)
                assert state.returncode==1 and not state.stdout and not state.stderr
            assert os.path.samestat(st,base.lstat())
            shutil.rmtree(base)
            assert not os.path.lexists(base)
            result.update(cleanup='PASS',registered_pids=len(pids),remaining=0,wall_elapsed=round(time.time()+720-plan['wall'],2),
                          monotonic_elapsed=round(time.monotonic()+720-plan['monotonic'],2))
        finally:
            save(journal/'result.json',result)
            print(json.dumps(result),flush=True)


if __name__=='__main__':
    if not (__debug__ and sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
        raise SystemExit(77)
    try:
        if len(sys.argv)==1:main()
        else:child(sys.argv[1])
    except Exception as exc:
        print(type(exc).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)])
        raise SystemExit(1)
