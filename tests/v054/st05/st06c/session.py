"""One owner-controlled ST06 session, reusing the pinned FG04c supervisor."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from types import ModuleType
from uuid import uuid4

HERE=Path(__file__).resolve().parent
ST=HERE.parent
ROOT=ST.parents[2]
MARK=HERE/'admission'
ENV=dict(PATH='/usr/local/bin:/usr/bin:/bin')
LIFETIME=4*3600
IMAGE_ID='sha256:107127087bab983e534546e8c30085e2ae04e4d805da656d1aee9340e5957fac'
NAME='dfm-st06c'
SOCK=Path(pwd.getpwuid(os.getuid()).pw_dir)/'.docker/run/docker.sock'


def require(ok):
    if not ok: raise RuntimeError('ST06 validation failed')


def read(file):
    require(file.resolve(strict=True)==file and file.is_file())
    return json.loads(file.read_bytes())


def load():
    pins=read(ST/'completion/SHA256.json')
    own=read(HERE/'pins.json')
    def verified(path):
        data=path.read_bytes()
        require(path.resolve(strict=True)==path and hashlib.sha256(data).hexdigest()==
                (own[path.name] if path.parent==HERE else pins[str(path.relative_to(ROOT))]))
        return data.decode()
    verified(HERE/'session.py')
    verified(HERE/'uat')
    for key in ('assets.json','verify.py','build.mjs'):
        verified(HERE/key)
    sources={k:verified(ST/name) for k,name in dict(preview='preview.py',tree='completion/tree.py',
        recovery='completion/recovery.py',relay='fg04b/relay.py',smoke='fg04/smoke.py',demo='st06c/demo.py').items()}
    # Preserve the exact owner predicate with the new session's owner.
    old="plan['owner']=='ST05-F'"
    require(sources['recovery'].count(old)==1)
    sources['recovery']=sources['recovery'].replace(old,"plan['owner']=='ST06'")
    require(hashlib.sha256(sources['recovery'].encode()).hexdigest()==own['adapted_recovery'])
    p=ModuleType('preview')
    p.__file__=str(ST/'preview.py')
    exec(compile(sources['preview'],p.__file__,'exec'),vars(p))
    p.profile()
    tree,recovery=p.helpers(sources)
    return p,tree,recovery,sources


def cli_check():
    cli=Path('/usr/local/bin/docker').resolve(strict=True)
    require(str(cli)=='/Applications/Docker.app/Contents/Resources/bin/docker')
    subprocess.run(['/usr/bin/codesign','--verify','--strict',str(cli)],check=True,capture_output=True)
    sig=subprocess.run(['/usr/bin/codesign','-dv',str(cli)],capture_output=True,check=True)
    require(b'TeamIdentifier=9BNSXJN65R' in sig.stderr)


def gate(p,r):
    previous=read(ST/'st06/admission')
    require(previous=='5da9f03ec34e47188a342555ade434f1')
    cleanup=read(ST/'completion'/('operation-'+previous)/'cleanup')
    require(cleanup['status']=='PASS' and cleanup['remaining']==0)
    subprocess.run([sys.executable,'-ISB',str(HERE/'verify.py')],env=ENV,check=True)
    for key,digest in read(HERE/'assets.json').items():
        p.checked(HERE/'build'/key,digest)
    require('**CLOSED' in (ST/'SEC-054-001.md').read_text())
    for name in ('fg04','fg04b','fg04c'):
        require(read(ST/name/'cleanup.json')['status']=='PASS')
    last=ST/'completion'/('operation-'+read(ST/'fg04c/admission'))
    require(read(last/'execution')['target']=='PUBLISHED' and read(last/'independent')['status']=='PASS')
    cli_check()
    identity=r.endpoint(SOCK)
    cli=r.Docker(SOCK,identity,HERE)
    require(cli('image','inspect','--format','{{.Id}}',p.IMAGE)==IMAGE_ID)
    return identity


def journal():
    sid=read(MARK)
    require(re.fullmatch('[a-f0-9]{32}',sid))
    root=ST/'completion'/('operation-'+sid)
    require(root.resolve(strict=True)==root and root.stat().st_uid==os.getuid() and root.stat().st_mode&0o777==0o700)
    plan=read(root/'intent')
    require(plan['session']==sid and plan['owner']=='ST06' and plan['uid']==os.getuid()
            and plan['socket']==str(SOCK) and plan['image']==IMAGE_ID)
    return root,plan


BOOT="""import sys,json,types
sources,plan,filename=json.load(sys.stdin)
p=types.ModuleType('preview')
p.__file__=filename
exec(compile(sources['preview'],filename,'exec'),vars(p))
demo=types.ModuleType('demo')
exec(compile(sources['demo'],'demo.py','exec'),vars(demo))
p.serve=lambda *args:demo.serve(p,*args)
p.launch(sources,plan)
"""


def observe(p,tree,r,sources):
    identity=gate(p,r)
    sid=uuid4().hex
    root=ST/'completion'/('operation-'+sid)
    r.record(HERE,'admission',sid)
    root.mkdir(mode=0o700)
    deadline=time.monotonic()+LIFETIME+60
    abort=root/'abort'
    stop=root/'stop'
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig,lambda *_:stop.touch())
    base=Path(tempfile.mkdtemp(dir='/private/tmp',prefix='dfm-st06-'+sid+'-'))
    st=base.lstat()
    require(base.resolve()==base and st.st_uid==os.getuid() and st.st_mode&0o777==0o700)
    plan=dict(session=sid,owner='ST06',observer=os.getpid(),uid=os.getuid(),transport='exec-loopback',
        deadline=deadline,socket=str(SOCK),endpoint=identity,image=IMAGE_ID,base=str(base),
        until=time.strftime('%Y-%m-%d %H:%M:%S %z',time.localtime(time.time()+LIFETIME)))
    cli=r.Docker(SOCK,identity,base)
    try:
        r.record(root,'intent',plan)
        # Keep the B checks intact, replace only the newly staged private static directory.
        runtime=base/'runtime'
        p.validate(runtime)
        target=runtime/'src/dataflow_manager/static'
        require(target.resolve(strict=True)==target and runtime.is_relative_to(base))
        pinned=read(HERE/'pins.json')
        assets=json.loads(p.checked(HERE/'assets.json',pinned['assets.json']))
        require('index.html' in assets and len(assets)==7)
        shutil.rmtree(target)
        for key,digest in assets.items():
            require(re.fullmatch(r'index\.html|assets/[a-zA-Z0-9_-]+\.(js|css)',key))
            dest=target/key
            dest.parent.mkdir(parents=True,exist_ok=True)
            with dest.open('xb') as f:
                f.write(p.checked(HERE/'build'/key,digest))
            p.checked(dest,digest)
        r.record(root,'assets',assets)
        tree.prepare(base,base/'runtime',p.SITE,p.DEPS,deadline,sources['tree'].encode())
        require(not abort.exists() and not stop.exists() and time.monotonic()<deadline)
        with tempfile.TemporaryFile(dir=base) as channel:
            channel.write(json.dumps([sources,plan,p.__file__]).encode())
            channel.seek(0)
            proc=subprocess.Popen([sys.executable,'-ISB','-c',BOOT],stdin=channel,
                env=ENV,close_fds=True,start_new_session=True)
            tree.supervise(base,proc,deadline,abort.exists,lambda:r.record(root,'launcher',proc.pid))
    finally:
        require(os.path.samestat(st,base.lstat()))
        if (base/'lease').exists():
            tree.drain(base)
            require(read(root/'intent')==plan)
            if (base/'members').exists():
                (root/'members').write_bytes((base/'members').read_bytes())
            if (root/'network.pending').exists():
                r.recover(root,cli,p)
        require(os.path.samestat(st,base.lstat()))
        shutil.rmtree(base)
        require(not os.path.lexists(base))
        r.record(root,'workspace_removed',True)


def verify_clean(root,plan,r):
    require(read(root/'workspace_removed') and not os.path.lexists(plan['base']))
    cli_check()
    require(r.endpoint(SOCK)==plan['endpoint'])
    cli=r.Docker(SOCK,plan['endpoint'],HERE)
    removed=read(root/'removed')
    for kind in ('container','network'):
        require(not r.discover(cli,kind,plan['session']))
        ident=r.identifier(removed[kind])
        require(ident==read(root/(kind+'.id'))==read(root/('identified.'+kind)))
        opts=['-a'] if kind=='container' else []
        require(not cli(kind,'ls',*opts,'--no-trunc','--filter','id='+ident,'--format','{{.ID}}'))
    pids={plan['observer'],read(root/'launcher')}
    pids.update(int(line.split()[0]) for line in (root/'members').read_text().splitlines())
    if (root/'relay_pids').exists():
        pids.update(map(int,(root/'relay_pids').read_text().splitlines()))
    for pid in pids:
        result=subprocess.run(['/bin/ps','-p',str(pid),'-o','pid='],capture_output=True)
        require(result.returncode==1 and not result.stdout.strip() and not result.stderr)
    for name in ('ready','relay'):
        if not (root/name).exists():continue
        port=read(root/name)['port']
        require(1024<=port<=65535 and port!=5432)
        result=subprocess.run(['/usr/sbin/lsof','-nP','-iTCP@127.0.0.1:'+str(port),'-Fp'],capture_output=True)
        require(result.returncode==1 and not result.stdout and not result.stderr)
    if not (root/'cleanup').exists():
        r.record(root,'cleanup',dict(status='PASS',registered_pids=len(pids),remaining=0))
    print('CLEANUP PASS',plan['session'])


def wait_for(path,seconds):
    end=time.monotonic()+seconds
    while not path.exists() and time.monotonic()<end:
        time.sleep(.25)
    require(path.exists())


def main(action):
    p,tree,r,sources=load()
    if action=='preflight':
        gate(p,r)
        print('PREFLIGHT PASS')
        return
    if action=='observe':
        observe(p,tree,r,sources)
        return
    if action=='start' and not MARK.exists():
        gate(p,r)
        subprocess.run(['/usr/bin/screen','-c','/dev/null','-dmS',NAME,'/usr/bin/env','-i',
            'PATH='+ENV['PATH'],sys.executable,'-ISB',str(HERE/'session.py'),'observe'],
            check=True,env=dict(ENV,HOME=str(HERE),TERM='xterm-256color'))
        wait_for(MARK,45)
        wait_for(ST/'completion'/('operation-'+read(MARK))/'intent',5)
        root,plan=journal()
        for _ in range(600):
            if (root/'ready').exists() or (root/'workspace_removed').exists():break
            time.sleep(.5)
    root,plan=journal()
    if action=='cleanup':
        verify_clean(root,plan,r)
        return
    if (root/'workspace_removed').exists():
        require(action!='start')
        print('STOPPED',plan['session'])
        return
    if action in ('stop','abort'):
        (root/action).touch()
        wait_for(root/'workspace_removed',90)
        time.sleep(1)
        verify_clean(root,plan,r)
        return
    require((root/'ready').is_file() and (Path(plan['base'])/'open').is_file())
    url=read(root/'ready')['url']
    demo=ModuleType('demo')
    exec(compile(sources['demo'],'demo.py','exec'),vars(demo))
    require(demo.request(url,'/health')=={'status':'ok'})
    if action in ('start','status'):
        print('ST06',plan['session'],url,'until',plan['until'])
        print('DEMO_ROOT',Path(plan['base'])/'files')
    elif action in ('files','sql'):
        key=uuid4().hex
        r.record(root,'ask-'+key,action)
        reply=root/('reply-'+key)
        wait_for(reply,30)
        print(json.dumps(read(reply),ensure_ascii=False))
    else:raise ValueError


if __name__=='__main__':
    if not __debug__ or len(sys.argv)!=2:raise SystemExit(2)
    try:
        main(sys.argv[1])
    except Exception as exc:
        import traceback
        report=[type(exc).__name__]+[Path(f.filename).name+' '+str(f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        if sys.argv[1]=='observe':
            (HERE/'observer-error.txt').write_text('\n'.join(report)+'\n')
        print('ST06 validation failed',*report)
        raise SystemExit(1)
