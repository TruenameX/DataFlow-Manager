"""From root: env -i PATH=/usr/local/bin:/usr/bin:/bin .venv/bin/python -ISB tests/v056/live.py"""
import hashlib,json,os,pwd,sys,subprocess,tempfile,time,signal,shutil
from pathlib import Path
from types import ModuleType
from uuid import uuid4

HERE=Path(__file__).resolve().parent
ST=HERE.parent/'v054/st05'
ROOT=ST.parents[2]
ENV=dict(PATH='/usr/local/bin:/usr/bin:/bin')
SOCK=Path(pwd.getpwuid(os.getuid()).pw_dir)/'.docker/run/docker.sock'
PG='sha256:107127087bab983e534546e8c30085e2ae04e4d805da656d1aee9340e5957fac'
BOOT="""import sys,json,types
sources,plan,filename=json.load(sys.stdin)
p=types.ModuleType('preview')
p.__file__=filename
exec(compile(sources['preview'],filename,'exec'),vars(p))
demo=types.ModuleType('demo')
exec(compile(sources['demo'],'demo.py','exec'),vars(demo))
p.serve=lambda *args:demo.serve(p,sources,*args)
p.launch(sources,plan)
"""
def read(path):return json.loads(path.read_bytes())
def checked(path,sha):
    assert path.resolve(strict=True)==path and path.is_file()
    data=path.read_bytes()
    assert hashlib.sha256(data).hexdigest()==sha
    return data.decode()

def main():
    s=ModuleType('session')
    s.__file__=str(ST/'st06c/session.py')
    exec(checked(ST/'st06c/session.py','2f637f4afcaf83ef669970ff7e65e7e734918bed6291d74b19c57ed0bfcb6b5b'),vars(s))
    p,tree,r,sources=s.load()
    # Local metadata requests use this additional application module in the same pinned runtime.
    marker="'metadata.worker', 'execution.worker'"
    assert sources['tree'].count(marker)==1
    sources['tree']=sources['tree'].replace(marker,marker+", 'connectors.worker'")
    s.cli_check()
    identity=r.endpoint(SOCK)
    uid=uuid4().hex
    journal=HERE/('operation-'+uid)
    journal.mkdir(mode=0o700)
    print('admission',uid,flush=True)
    sid='L056'
    sources['recovery']=sources['recovery'].replace("plan['owner']=='ST06'","plan['owner']=='L056'")
    sources['preview']=sources['preview'].replace("HERE/'completion'/('operation-'+plan['session'])","Path(plan['journal'])")
    sources['fixture']=(HERE/'fixture.py').read_text()
    sources['tree']=sources['tree'].replace('        runpy.run_module', '''        def trace(event, args):
            if event=='open' and type(args[0]) is str and args[0].endswith('.parquet'):
                with (base/'parquet.log').open('a') as log:
                    print(Path(args[0]).name,file=log)
        sys.addaudithook(trace)
        runpy.run_module''')
    p.SITE=ROOT/'.venv056/lib/python3.12/site-packages'
    p.DEPS='d0971d41a585fb62c448c7589be36663475ec077ae8ac68d7e225e74743f7af4'
    sources['tools']=sources['demo']
    sources['demo']=(HERE/'scenarios.py').read_text()
    tree,r=p.helpers(sources)
    cli=r.Docker(SOCK,identity,journal)
    assert cli('image','inspect','--format','{{.Id}}',p.IMAGE)==PG
    cancelled=[]
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):signal.signal(sig,lambda *_:cancelled.append(True))
    deadline=time.monotonic()+720
    wall=time.time()+720
    def expired():return bool(cancelled) or time.time()>=wall or time.monotonic()>=deadline
    base=Path(tempfile.mkdtemp(dir='/private/tmp',prefix='dfm-l056-'+uid+'-'))
    st=base.lstat()
    assert base.resolve()==base and st.st_uid==os.getuid() and st.st_mode&0o777==0o700
    plan=dict(session=uid,owner=sid,observer=os.getpid(),uid=os.getuid(),transport='exec-loopback',journal=str(journal),
        deadline=deadline,wall=wall,socket=str(SOCK),endpoint=identity,image=PG,base=str(base),nonce=uuid4().hex)
    cli=r.Docker(SOCK,identity,base)
    try:
        r.record(journal,'intent',plan)
        runtime=base/'runtime'
        files=[ROOT/'alembic.ini']+[f for folder in ('src','migrations') for f in (ROOT/folder).rglob('*') if f.is_file() and '__pycache__' not in f.parts]
        pins={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
        r.record(journal,'pins',pins)
        for k,digest in pins.items():p.stage(runtime,k,digest)
        tree.prepare(base,runtime,p.SITE,p.DEPS,deadline,sources['tree'].encode())
        assert not expired()
        with tempfile.TemporaryFile(dir=base) as channel:
            channel.write(json.dumps([sources,plan,p.__file__]).encode())
            channel.seek(0)
            proc=subprocess.Popen([sys.executable,'-ISB','-c',BOOT],stdin=channel,env=ENV,close_fds=True,start_new_session=True)
            tree.supervise(base,proc,deadline,expired,lambda:r.record(journal,'launcher',proc.pid))
    finally:
        assert os.path.samestat(st,base.lstat())
        if (base/'lease').exists():
            tree.drain(base)
            assert read(journal/'intent')==plan
            if (base/'members').exists():(journal/'members').write_bytes((base/'members').read_bytes())
            if (journal/'network.pending').exists():r.recover(journal,cli,p)
        assert os.path.samestat(st,base.lstat())
        shutil.rmtree(base)
        assert not os.path.lexists(base)
        r.record(journal,'workspace_removed',True)
        pids=set(int(line.split()[0]) for line in (journal/'members').read_text().splitlines()) if (journal/'members').exists() else set()
        if (journal/'relay_pids').exists():pids.update(map(int,(journal/'relay_pids').read_text().splitlines()))
        for pid in pids:
            status=subprocess.run(['/bin/ps','-p',str(pid),'-o','pid='],capture_output=True)
            assert status.returncode==1 and not status.stdout.strip() and not status.stderr
        for key in ('ready','relay','hdfs_port'):
            if (journal/key).exists():
                port=read(journal/key)['port']
                assert port!=5432
                status=subprocess.run(['/usr/sbin/lsof','-nP','-iTCP@127.0.0.1:'+str(port),'-Fp'],capture_output=True)
                assert status.returncode==1 and not status.stdout and not status.stderr
        r.record(journal,'cleanup',dict(registered_pids=len(pids),remaining=0))
        print('cleanup PASS',len(pids),flush=True)

if __name__=='__main__':main()
