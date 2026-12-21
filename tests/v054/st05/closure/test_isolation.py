"""Darwin only. No imports of project modules. Run with python3 -ISB."""
import argparse, asyncio, ctypes, hashlib, io, json, os, stat, subprocess, sys
import tarfile, tempfile, uuid, contextlib, types
from pathlib import Path

def child():
    source = sys.stdin.buffer.read()
    base = Path.cwd()
    root = base/'repo'
    assert sys.flags.isolated and sys.flags.no_site and not os.getenv('HOME')
    assert base.parent == Path('/private/tmp') and base.name.startswith('dfm-closure-')
    assert base.stat().st_uid == os.getuid() and stat.S_IMODE(base.stat().st_mode)==0o700
    profile = f'(version 1)(deny default)(allow file-read* file-write* (subpath "{base}"))(allow file-read-metadata (literal "/")(literal "/private")(literal "/private/tmp"))'
    lib = ctypes.CDLL('/usr/lib/libsandbox.dylib')
    if lib.sandbox_init(profile.encode(),0,None) != 0:
        raise SystemExit(77)
    for op in (b'network-outbound', b'network-bind', b'process-fork'):
        if lib.sandbox_check(os.getpid(),op,0) != 1:
            raise SystemExit(77)
    try:
        Path(sys.argv[2]).read_bytes()  # sibling fixture only
    except PermissionError:
        pass
    else:
        raise SystemExit(77)
    events = []
    def audit(event, args):
        if event.startswith(('socket.', 'subprocess.', 'os.system','os.exec','os.spawn','import')):
            events.append(event)
            raise AssertionError('unexpected I/O or import')
        if event == 'open':
            path = Path(args[0])
            assert path.is_absolute() and path.is_relative_to(base) and '..' not in path.parts
            if path.name in ('password','test_password','canary','live.py'):
                events.append('forbidden read')
                raise AssertionError('unexpected file access')
    os.umask(0o077)
    uid, cid, port = 'abcdef123456', 'synthetic', 52001
    private = base/'private'/uid
    (private/'tls').mkdir(parents=True)
    for name in ('password','test_password','tls/ca.pem'):
        (private/name).write_text('fixture')
    (root/'tests/v054').mkdir(parents=True)
    canary = base/'canary'
    payload = f"open({str(canary)!r},'w').close()"
    for name in ('live','postgres','browser_server'):
        (root/'tests/v054'/f'{name}.py').write_text(payload)
    sys.addaudithook(audit)
    ns = dict(__name__='closure_fixture', __file__=str(root/'tests/v054/st05/preview.py'))
    exec(compile(source,'preview.py','exec'),ns)
    results = []
    def deny(label, fn, exc=RuntimeError):
        try:
            fn()
        except exc:
            results.append(label)
        else:
            raise AssertionError(label)
    stdlib = base/'lib/python3.12'
    paths = [str(stdlib.parent/'python312.zip'),str(stdlib),str(stdlib/'lib-dynload')]
    def start(env=None,cwd=root,extra=(),mods=()):
        ns['startup'](root,cwd,dict(PATH=ns['PATH'],**(env or {})),paths+list(extra),mods,stdlib)
    start()
    for key in ('HOME','TMPDIR','PYTHONPATH','PGHOST','DFM_DB_HOST','DOCKER_HOST'):
        deny(key,lambda:start({key:str(base)}))
    deny('cwd',lambda:start(cwd=base))
    deny('path shadow',lambda:start(extra=[str(root/'tests/v054')]))
    for mod in ('live','live_support','tls','postgres','remote_stand','browser_server','dataflow_manager'):
        deny('preloaded '+mod,lambda:start(mods=[mod]))
    deny('untrusted fixture before execution',lambda:ns['fixtures'](root))
    assert not canary.exists()
    info = dict(Id=cid,Config=dict(Labels={'dfm.v054':uid}),NetworkSettings=dict(Ports={
        '5432/tcp':[dict(HostIp='127.0.0.1',HostPort=str(port))]}))
    def check():
        ns['verify_config'](base,uid,cid,info,port)
    reg=private/'registry.json'
    deny('missing registry',check,FileNotFoundError)
    state=dict(run_id=uid,container=cid,port=port)
    for key,value in [('run_id','alien'),('port',port+1),('container','alien'),('host','other')]:
        reg.write_text(json.dumps({**state,key:value}))
        deny('registry '+key,check)
    reg.write_text(json.dumps(state))
    check()
    reg.chmod(0o644)
    deny('registry mode',check)
    reg.chmod(0o600)
    reg.rename(private/'foreign')
    reg.symlink_to(private/'foreign')
    deny('registry symlink',check)
    reg.unlink()
    (private/'foreign').rename(reg)
    deny('endpoint mismatch',lambda:ns['endpoint'](info,port+1))
    deny('protected port',lambda:ns['endpoint'](info,5432))
    info['NetworkSettings']['Ports']['5432/tcp'][0]['HostIp']='0.0.0.0'
    deny('wildcard bind',check)
    assert not events and not canary.exists()
    print(json.dumps(dict(preview=hashlib.sha256(source).hexdigest(),python=sys.version.split()[0],
        platform=sys.platform,os_policy=profile.replace(str(base),'$FIXTURE'),outside_read='denied',
        network_and_fork='sandbox_check denied',audit_violations=events,positive=2,negative=results,
        canary_executed=False,status='PASS'),indent=2))

if __name__=='__main__':
    if not __debug__ or not sys.flags.isolated or not sys.flags.no_site or sys.platform!='darwin':
        raise SystemExit(77)
    if len(sys.argv)>1:
        child()
    else:
        script=Path(__file__).resolve()
        source=(script.parents[1]/'preview.py').read_bytes()
        with tempfile.TemporaryDirectory(dir='/private/tmp',prefix='dfm-closure-') as tmp, tempfile.TemporaryDirectory(dir='/private/tmp',prefix='dfm-control-') as other:
            mark=Path(other)/'marker'
            mark.write_text('fixture')
            proc=subprocess.run([sys.executable,'-ISB',str(script),'child',str(mark)],cwd=tmp,
                env={},input=source,timeout=10,capture_output=True)
            if proc.returncode:
                import re
                print('BLOCKED or FAIL',proc.returncode,re.findall(rb'line (\d+)',proc.stderr),re.findall(rb'\w+Error',proc.stderr)[-1:])
                raise SystemExit(1)
            print(proc.stdout.decode(),end='')
