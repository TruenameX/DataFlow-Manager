"""Local synthetic preview only. No old registries, no application credentials."""
if not __debug__:
    raise RuntimeError("Assertions required")
import asyncio
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
IMAGE = 'postgres@sha256:f1ea2a1a4fb7b68d4836be1fdcb8a6466a89b072158bf9d97663600538c294c5'
HOST = '127.0.0.1'


# Only byte-identical reviewed fixtures. Never add a test directory to sys.path.
PINS = {
    'postgres': ('tests/v054/postgres.py', '39db8beebda1b498dc425cff0942ceb8089a3337f28a127431802288d9f5e5fc'),
    'browser_server': ('tests/v054/browser_server.py', '1af12b64fbd00e881fd3d2ea83017a4d115932e6ad5bf81e401b4f51cfe5dd51'),
    'tls': ('tests/v05/tls.py', '4fa5a8895ccd6b8c77aad4e8c32773b93ee6f305b8e32f11c7fb3269b4a284ee'),
}
FORBIDDEN = {'live', 'live_support', 'remote_stand', *PINS}
SITE = ROOT/'.venv/lib/python3.12/site-packages'
PATH = '/usr/local/bin:/usr/bin:/bin'


def require(ok):
    if not ok:
        raise RuntimeError('Preview isolation check failed')


def checked(path, expected):
    require(path.resolve(strict=True) == path and path.is_file())
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == expected)
    return data


def startup(root, cwd, env, paths, modules, stdlib):
    require(cwd == root and not set(env) - {'PATH', 'LC_CTYPE', '__CF_USER_TEXT_ENCODING'})
    require(env.get('PATH') == PATH and not FORBIDDEN.intersection(modules))
    require(tuple(paths) == (str(stdlib.parent/'python312.zip'), str(stdlib), str(stdlib/'lib-dynload')))
    require(not any(k.split('.')[0] == 'dataflow_manager' for k in modules))


EXECUTED = {'postgres': '4136ded8204f9ac61d6fe3a62b86740a9ede366a47c9bdb4a6eade485b5dfc3d', 'browser_server': '8a903b6b64621037fa97f19e3a5e25f7b56eada6c5537f8d691a17b47adf8a0e', 'tls': '4fa5a8895ccd6b8c77aad4e8c32773b93ee6f305b8e32f11c7fb3269b4a284ee'}


def adapted(key, source):
    edits = {
        'tls': (),
        'postgres': (
            ('from remote_stand import docker, HERE', ''),
            ("sys.path.insert(0,str(HERE.parent/'v05'))", ''),
            ('from tls import write_tls', ''),
            ("BASE=HERE.parents[1]/'.secrets'/'pg-v054'", ''),
        ),
        'browser_server': (
            ('from postgres import HERE', ''),
            ('import subprocess', ''),
            ('if server.poll() is None:server.terminate()\n        server.wait(timeout=20)', 'stop_api(server)'),
        ),
    }
    for old, new in edits[key]:
        require(source.count(old) == 1)
        source = source.replace(old, new)
    require(hashlib.sha256(source.encode()).hexdigest() == EXECUTED[key])
    return source


def stop_api(server):
    if server.poll() is None:
        server.terminate()
    try:
        server.wait(timeout=20)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=5)
        raise RuntimeError('API forced stop')


def fixtures(root):
    from types import ModuleType
    sources = {key: checked(root/name, pin).decode() for key, (name, pin) in PINS.items()}
    # Bind dependencies directly. No remote_stand, global aliases or legacy search path.
    tls, pg, server = (ModuleType('_st05_' + key) for key in ('tls','postgres','browser_server'))
    for key, module in [('tls',tls), ('postgres',pg), ('browser_server',server)]:
        path = root/PINS[key][0]
        module.__file__ = str(path)
        source = sources[key]
        if key == 'postgres':
            module.HERE = path.parent
            module.write_tls = tls.write_tls
        if key == 'browser_server':
            module.HERE = path.parent
            module.stop_api = stop_api
            from types import SimpleNamespace
            module.subprocess = SimpleNamespace(Popen=api_process, DEVNULL=subprocess.DEVNULL)
        source = adapted(key, source)
        exec(compile(source, str(path), 'exec'), vars(module))
    return pg, server


def api_process(args, *, env, **kwargs):
    # Avoid site startup hooks and implicit editable-install discovery in uvicorn.
    require(args[:5] == [sys.executable, '-I', '-m', 'uvicorn', 'dataflow_manager.main:app'])
    home = os.environ['HOME']
    env.update(HOME=home, TMPDIR=home, NO_PROXY=HOST)
    require(args[5]=='--fd' and args[7:]==['--log-level','warning'])
    return subprocess.Popen([sys.executable, 'api', args[6]], cwd=home, env=env, stdin=subprocess.DEVNULL, close_fds=True, **kwargs)


def endpoint(info, port):
    require(type(port) is int and 1024 <= port <= 65535 and port != 5432)
    require(info['NetworkSettings']['Ports']['5432/tcp'] == [
        dict(HostIp=HOST, HostPort=str(port))])


def local_file(path):
    import stat
    s = path.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_uid == os.getuid()
            and not s.st_mode & 0o077 and path.resolve(strict=True) == path)


def verify_config(base, uid, cid, info, port, listener=None):
    if listener is None:
        endpoint(info,port)
    else:
        unpublished_ports(info)
        listener.check(port)
    require(len(uid) == 12 and uid.isalnum() and info['Id'] == cid and info['Config']['Labels']['dfm.v054'] == uid)
    private = base/'private'/uid
    for folder in (base, private.parent, private):
        s = folder.lstat()
        require(folder.resolve(strict=True) == folder and folder.is_dir()
                and s.st_uid == os.getuid() and s.st_mode & 0o777 == 0o700)
    registry = private/'registry.json'
    local_file(registry)
    require(registry.stat().st_size <= 1024)
    require(json.loads(registry.read_bytes()) == dict(run_id=uid, container=cid, port=port))
    for name in ('password','test_password','tls/ca.pem'):
        local_file(private/name)


def stage(runtime, key, expected):
    # Only checked bytes in a fresh private tree, without old import caches.
    data = checked(ROOT/key, expected)
    target = runtime/key
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('xb') as stream:
        stream.write(data)


def validate(runtime):
    global RUNTIME
    RUNTIME = runtime
    # Do not let untracked test files or repository hooks become startup inputs.
    manifest = json.loads(checked(HERE/'CANDIDATE_MANIFEST.json',
        '69484f7e37b7a22a097ce41bde1327862e0dd85426063d27c2cd8cb6e80da991'))
    for key, expected in manifest['sha256'].items():
        if key.startswith(('src/', 'migrations/')) or key == 'alembic.ini':
            stage(runtime, key, expected)
    report = checked(HERE/'FINAL_REGRESSION.json','b68892c9bc76389f7cff046c20155db430476f1985a1d74af087509a7d185506')
    for key, expected in json.loads(report)['build']['assets_sha256'].items():
        stage(runtime, 'src/dataflow_manager/static/' + key, expected)
    require(SITE.resolve(strict=True) == SITE)


def network_profile(net, network, session, cid=None):
    require(net['Id'] == network and net['Labels']['dfm.preview'] == session)
    require(net['Driver'] == 'bridge' and net['Internal'] is True)
    require(set(net['Containers'] or {}) == ({cid} if cid else set()))


def unpublished_ports(info):
    require(info['HostConfig']['PortBindings'] in (None,{}))
    require(info['NetworkSettings'].get('Ports') in (None,{}, {'5432/tcp':None}, {'5432/tcp':[]}))


def container_profile(info, network, name, running, *, unpublished=False):
    cfg = info['HostConfig']
    require(cfg['NetworkMode'] in (network, name) and not cfg['Privileged'])
    require(not cfg['Binds'] and not cfg.get('CapAdd') and not cfg.get('Devices'))
    require(not cfg.get('PublishAllPorts') and not cfg.get('VolumesFrom'))
    require(cfg['Tmpfs'] == {'/var/lib/postgresql':'rw,size=384m'})
    require(all(m['Type']=='tmpfs' and m['Destination']=='/var/lib/postgresql'
                for m in info['Mounts']))
    require(cfg['Memory'] == 512*1024**2 and cfg['NanoCpus']==2000000000 and cfg['PidsLimit']==512)
    if unpublished:
        unpublished_ports(info)
    else:
        require(cfg['PortBindings'] == {'5432/tcp':[{'HostIp':HOST,'HostPort':''}]})
    links = info['NetworkSettings']['Networks']
    require(len(links)==1 and info['State']['Running'] is running)
    key, link = next(iter(links.items()))
    require(key in (network, name))
    require(link['NetworkID']==network if running else link['NetworkID'] in ('',network))


@contextmanager
def database(base, image, pg, relay):
    session = PLAN['session']
    label = 'dfm.preview=' + session
    name = 'dfm-preview-'+session
    network = None
    cid = uid = None
    def check_network(member=None):
        net, = json.loads(docker('network','inspect',network))
        network_profile(net, network, session, member)

    def owned(running=True):
        info, = json.loads(docker('inspect',cid))
        assert info['Id']==cid and info['Image']==image
        assert info['Config']['Labels']['dfm.preview']==session
        assert info['Config']['Labels']['dfm.v054']==uid
        container_profile(info, network, name, running, unpublished=True)
        check_network(cid if running else None)
        return info

    from contextlib import ExitStack
    stack = ExitStack()
    listener = None
    bound_port = None

    def open_pg_stream(sock):
        owned()
        return docker.pg_stream(cid,sock)

    def register(pid):
        with (JOURNAL/'relay_pids').open('a') as log:
            log.write(str(pid)+'\n')

    original = pg.Stand

    class VerifiedStand(original):
        def __init__(self, value):
            require(value == uid)
            verify_config(base, uid, cid, owned(), bound_port, listener)
            super().__init__(value)
            require(self.port == bound_port and self.private == base/'private'/uid)

        def connect(self, *args, **kwargs):
            verify_config(base, uid, cid, owned(), self.port, listener)
            return super().connect(*args, **kwargs)

        def env(self):
            verify_config(base, uid, cid, owned(), self.port, listener)
            return super().env()

    pg.Stand = VerifiedStand

    def provision(*args):
        nonlocal cid, uid, bound_port, listener
        if args[0] in ('inspect','port'):
            assert cid in args and owned()
            if args[0] == 'port':
                require(listener is None)
                listener = stack.enter_context(relay.listen(open_pg_stream,register))
                bound_port = listener.port
                listener.check(bound_port)
                recovery.record(JOURNAL,'relay',dict(port=bound_port,host=HOST,published=0))
                return HOST + ':' + str(bound_port)
            return docker(*args)
        assert args[0]=='run' and cid is None
        uid=args[args.index('--label')+1].split('=')[1]
        assert len(uid)==12 and uid.isalnum()
        private=pg.BASE/uid
        assert private.resolve().parent==pg.BASE
        recovery.record(JOURNAL, 'container.pending', uid)
        cid=docker('create','--pull=never','--label',label,'--label','dfm.v054='+uid,
                   '--network',network,'--memory','512m','--cpus','2','--pids-limit','512',
                   '-e','POSTGRES_PASSWORD_FILE=/password','--tmpfs','/var/lib/postgresql:rw,size=384m','--log-driver','none',
                   '-e','POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256',
                   '--entrypoint','bash',image,'-ec',args[-1]+' -c listen_addresses=127.0.0.1')
        recovery.record(JOURNAL, 'container.id', recovery.identifier(cid))
        print('container',cid,flush=True)
        owned(False)
        archive=io.BytesIO()
        with tarfile.open(fileobj=archive,mode='w') as tar:
            for name in ('password','tls/server.pem','tls/server.key'):
                local_file(private/name)
                tar.add(private/name,arcname=name,filter=lambda t:t.replace(uid=0,gid=0,uname='root',gname='root'))
        owned(False)
        docker('cp','-',cid+':/',data=archive.getvalue())
        docker('start',cid)
        owned()
        docker('exec','--user','postgres',cid,'bash','-ec',
               'for i in {1..45}; do pg_isready -t 1 -q -h 127.0.0.1 -p 5432 -U postgres && exit 0; sleep 1; done; exit 1')
        return cid

    pg.BASE=base/'private'
    pg.docker=provision
    recovery.record(JOURNAL, 'network.pending', session)
    network = docker('network','create','--internal','--driver','bridge','--label',label,name)
    recovery.record(JOURNAL, 'network.id', recovery.identifier(network))
    print('preview',session,network,flush=True)
    check_network()
    with stack:
        pg.create()
        stand=pg.Stand(uid)
        verify_config(base,uid,cid,owned(),stand.port,listener)
        yield stand
    recovery.record(JOURNAL,'relay_closed',True)


async def serve(stand, base, smoke, browser_server):
    from types import SimpleNamespace
    from alembic import command
    from alembic.config import Config
    from cryptography.fernet import Fernet
    from dataflow_manager.db.config import load_database_config
    from dataflow_manager.db.session import _create_intermediate_resources
    browser_server.PYTHON=Path(sys.executable)
    assert stand.private.parent == base/'private' and stand.port != 5432
    engine,factory=_create_intermediate_resources(load_database_config(stand.env()))
    try:
        with engine.begin() as connection:
            cfg=Config(str(RUNTIME/'alembic.ini'))
            cfg.attributes['connection']=connection
            command.upgrade(cfg,'0010_storage')
        h=SimpleNamespace(dir=base,root=base/'files',ca=stand.ca,ports=[stand.port],
                          key=Fernet.generate_key().decode(),pg18=stand,profiles=[])
        h.root.mkdir(mode=0o700)
        st=h.root.stat()
        os.environ['DATAFLOW_FILE_ROOTS']=json.dumps(dict(demo=dict(path=str(h.root),identity=[st.st_dev,st.st_ino])))
        (h.root/'input.csv').write_text('id,name\n1,alpha\n2,beta\n3,gamma\n')
        def record(key,value):
            recovery.record(JOURNAL,key,value)
        record('database',dict(port=stand.port,migration='0010_storage'))
        pid, grant = smoke.pipeline(h,factory)
        class Done(Exception):
            pass
        def report(*args,**kwargs):
            if args and args[0]=='Synthetic preview':
                require(not (h.root/'uat').exists())
                smoke.execute(args[1],pid,grant,record)
                raise Done
        browser_server.print=report
        try:
            await browser_server.serve(h,False,{})
        except Done:
            record('independent',smoke.read_target(h.root))
            return
        raise RuntimeError('preview not ready')
    finally:
        engine.dispose()


DEPS = 'da153cb14813cf2019f7d07caaffc2b8c04b22f761638c9b723c0590f7cc2631'


def profile():
    require(sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode)
    require(sys.version_info[:2]==(3,12) and Path(sys.executable)==ROOT/'.venv/bin/python')
    startup(ROOT,Path.cwd(),os.environ,sys.path,sys.modules,Path(sys.base_prefix)/'lib/python3.12')
    os.umask(0o077)
    sys.pycache_prefix = os.devnull


def helpers(sources):
    from types import ModuleType
    modules = []
    for key in ('tree', 'recovery'):
        path = HERE/'completion'/(key+'.py')
        module = ModuleType(key)
        exec(compile(sources[key],str(path),'exec'),vars(module))
        modules.append(module)
    return modules


def launch(sources,plan):
    global PLAN, RUNTIME, JOURNAL, recovery, docker
    profile()
    sys.stdin.close()
    tree, recovery = helpers(sources)
    PLAN = plan
    base = Path(plan['base'])
    JOURNAL = HERE/'completion'/('operation-'+plan['session'])
    require(os.getppid()==plan['observer'] and base.stat().st_uid==os.getuid())
    RUNTIME = base/'runtime'
    tree.admit(base,'launcher')
    os.chdir(base)
    os.environ.clear()
    os.environ.update(PATH=PATH,HOME=str(base),TMPDIR=str(base),NO_PROXY=HOST,
                      DOCKER_CONFIG=str(base/'docker'),GIT_CONFIG_NOSYSTEM='1')
    tempfile.tempdir = str(base)
    docker = recovery.Docker(Path(plan['socket']),plan['endpoint'],base,guarded=True)
    require(docker('image','inspect','--format','{{.Id}}',IMAGE)==plan['image'])
    from types import ModuleType
    smoke = ModuleType('_fg04')
    exec(compile(sources['smoke'],'fg04/smoke.py','exec'),vars(smoke))
    postgres, server = fixtures(ROOT)
    relay = ModuleType('_relay')
    exec(compile(sources['relay'],'fg04b/relay.py','exec'),vars(relay))
    with database(base,plan['image'],postgres,relay) as stand:
        asyncio.run(serve(stand,base,smoke,server))


def observe():
    """FG04 only. One durable admission, no interactive entry."""
    import pwd
    import shutil
    import signal
    import time
    from types import SimpleNamespace
    profile()
    directory = HERE/'completion'
    pins = json.loads((directory/'SHA256.json').read_bytes())
    sources = {}
    for key in ('tree','recovery','preview'):
        path = (HERE if key=='preview' else directory)/(key+'.py')
        sources[key] = checked(path,pins[str(path.relative_to(ROOT))]).decode()
    script = HERE/'fg04/smoke.py'
    sources['smoke'] = checked(script,pins[str(script.relative_to(ROOT))]).decode()
    tree, recovery = helpers(sources)
    script = HERE/'fg04b/relay.py'
    sources['relay'] = checked(script,pins[str(script.relative_to(ROOT))]).decode()
    sock = Path(pwd.getpwuid(os.getuid()).pw_dir)/'.docker/run/docker.sock'
    identity = recovery.endpoint(sock)
    session = uuid4().hex
    root = directory/('operation-'+session)
    require(json.loads((HERE/'fg04/admission').read_bytes())=='3b9ad3c861a54341addb65767ea19e7a')
    require(json.loads((HERE/'fg04b/admission').read_bytes())=='7b2863de32414ca9949d9821930aeb3b')
    recovery.record(HERE/'fg04c','admission',session)
    root.mkdir(mode=0o700)
    cancel = []
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig,lambda s,_: cancel.append(s))
    base = Path(tempfile.mkdtemp(dir='/private/tmp',prefix='dfm-'+session+'-'))
    st = base.stat()
    require(base.resolve()==base and st.st_uid==os.getuid() and st.st_mode & 0o777==0o700)
    try:
        cli = recovery.Docker(sock,identity,base)
        image = cli('image','inspect','--format','{{.Id}}',IMAGE)
        require(image=='sha256:107127087bab983e534546e8c30085e2ae04e4d805da656d1aee9340e5957fac')
        recovery.identifier(image[7:])
        deadline = time.monotonic()+300
        plan = dict(session=session,transport='exec-loopback',owner='ST05-F',uid=os.getuid(),observer=os.getpid(),
                    deadline=deadline,socket=str(sock),endpoint=identity,image=image,base=str(base))
        recovery.record(root,'intent',plan)
        validate(base/'runtime')
        tree.prepare(base,base/'runtime',SITE,DEPS,deadline,sources['tree'].encode())
        require(not cancel and time.monotonic()<deadline)
        # No executable child command that accepts a user-supplied runtime path.
        bootstrap = ("import sys,json; sources,plan,__file__=json.load(sys.stdin); "
                     "__name__='session'; exec(compile(sources['preview'],__file__,'exec')); "
                     "launch(sources,plan)")
        with tempfile.TemporaryFile(dir=base) as channel:
            channel.write(json.dumps([sources,plan,str(HERE/'preview.py')]).encode())
            channel.seek(0)
            proc = subprocess.Popen([sys.executable,'-ISB','-c',bootstrap],stdin=channel,
                env={'PATH':PATH},close_fds=True,start_new_session=True)
            tree.supervise(base,proc,deadline,lambda: bool(cancel),
                           lambda: recovery.record(root,'launcher',proc.pid))
    finally:
        require(os.path.samestat(st,base.lstat()))
        if (base/'lease').exists():
            tree.drain(base)
            require(json.loads((root/'intent').read_bytes())==plan)
            if (base/'members').exists():
                (root/'members').write_bytes((base/'members').read_bytes())
            if (root/'network.pending').exists():
                recovery.recover(root,cli,SimpleNamespace(**globals()))
        require(os.path.samestat(st,base.lstat()))
        shutil.rmtree(base)
        require(not base.exists() and not cancel)
        recovery.record(root,'workspace_removed',True)


if __name__=='__main__':
    raise SystemExit('No interactive entry')
