"""Outer observer. No Docker context discovery or cleanup by resource name."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import time


def require(value):
    if not value:
        raise RuntimeError('preview resource identity uncertain')


def identifier(value):
    require(re.fullmatch('[a-f0-9]{64}', value))
    return value


def record(root, name, value):
    with (root/name).open('x') as out:
        json.dump(value, out)
        out.flush()
        os.fsync(out.fileno())
    handle = os.open(root, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


def endpoint(sock):
    require(sock.resolve(strict=True)==sock and sock.is_socket())
    st = sock.stat()
    require(st.st_uid == os.getuid())
    return [st.st_dev, st.st_ino]


# Only the two session labels and profile fields. Never request Config.Env.
def projection(fields, prefix=''):
    entries = []
    for key, child in fields.items():
        path = prefix+'.'+key
        if key=='Labels':
            value = '{"dfm.preview":{{json (index '+path+' "dfm.preview")}},' \
                    '"dfm.v054":{{json (index '+path+' "dfm.v054")}}}'
        elif child:
            value = projection(child,path)
        else:
            value = '{{json '+path+'}}'
        entries.append(json.dumps(key)+':'+value)
    return '{'+','.join(entries)+'}'


NETWORK = projection(dict.fromkeys('Id Name Driver Internal Containers Labels'.split()))
CONTAINER = projection(dict(Id=None,Image=None,Config=dict(Labels=None),
    State=dict(Running=None),Mounts=None,NetworkSettings=dict(Ports=None,Networks=None),
    HostConfig=dict.fromkeys(('NetworkMode Privileged Binds CapAdd Devices PublishAllPorts '
        'VolumesFrom Tmpfs Memory NanoCpus PidsLimit PortBindings').split())))


class Docker:
    def __init__(self, sock, identity, home, guarded=False):
        self.socket, self.identity, self.home = sock, identity, home
        self.guarded = guarded

    def pg_stream(self, cid, stream):
        # No shell on the host. Fixed loopback endpoint in this container only.
        require(self.guarded and endpoint(self.socket)==self.identity)
        command = ('exec 3<>/dev/tcp/127.0.0.1/5432; exec 4<&0; '
                   'cat <&3 & cat <&4 >&3 & wait -n || true; '
                   'kill %1 %2 2>/dev/null || true; wait || true')
        with (self.home/'lease').open('rb') as fd:
            fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
            require((self.home/'open').is_file())
            return subprocess.Popen(['/usr/local/bin/docker','--host','unix://'+str(self.socket),
                'exec','-i','--user','postgres',identifier(cid),'bash','-ec',command],
                env=dict(PATH='/usr/local/bin:/usr/bin:/bin',HOME=str(self.home),
                         DOCKER_CONFIG=str(self.home/'docker'),TMPDIR=str(self.home)),
                stdin=stream,stdout=stream,stderr=subprocess.DEVNULL,
                close_fds=True,pass_fds=(fd.fileno(),))

    def __call__(self, *args, data=None):
        require(endpoint(self.socket)==self.identity)
        if args[:2]==('network','inspect'):
            args = ('network','inspect','--format','['+NETWORK+']',identifier(args[-1]))
        elif args[:2]==('container','inspect') or (args[0]=='inspect' and len(args)==2):
            args = ('container','inspect','--format','['+CONTAINER+']',identifier(args[-1]))
        with (self.home/'lease' if self.guarded else Path(os.devnull)).open('rb') as fd:
            if self.guarded:
                fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
                require((self.home/'open').is_file())
            proc = subprocess.run(['/usr/local/bin/docker','--host','unix://'+str(self.socket),*args],
                env=dict(PATH='/usr/local/bin:/usr/bin:/bin', HOME=str(self.home),
                         DOCKER_CONFIG=str(self.home/'docker'), TMPDIR=str(self.home)),
                input=data, stdin=subprocess.DEVNULL if data is None else None,
                capture_output=True, timeout=60, close_fds=True,
                pass_fds=(fd.fileno(),) if self.guarded else ())
        require(not proc.returncode and endpoint(self.socket)==self.identity)
        return proc.stdout.decode().strip()


def discover(cli, kind, session):
    options = ['-a'] if kind=='container' else []
    result = cli(kind, 'ls', *options, '--no-trunc', '--filter', 'label=dfm.preview='+session,
                 '--format', '{{.ID}}').splitlines()
    require(len(result)<=1)
    return identifier(result[0]) if result else None


def recover(root, cli, preview, attempts=10):
    plan = json.loads((root/'intent').read_bytes())
    session = plan['session']
    require(re.fullmatch('[a-f0-9]{32}', session) and plan['owner']=='ST05-F')
    require(plan['uid']==os.getuid() and plan['observer']==os.getpid())
    name = 'dfm-preview-'+session
    def locate(kind):
        pending = (root/(kind+'.pending')).exists()
        ack = root/(kind+'.id')
        for _ in range(attempts):
            found = discover(cli, kind, session)
            if found or not pending:
                break
            time.sleep(.2)
        require(pending == bool(found))
        if ack.exists():
            require(json.loads(ack.read_bytes())==found)
        return found

    network = locate('network')
    cid = locate('container')
    def check_network(member=None):
        net, = json.loads(cli('network','inspect',network))
        require(net['Name']==name)
        preview.network_profile(net,network,session,member)

    if cid:
        require(network)
        uid = json.loads((root/'container.pending').read_bytes())
        require(re.fullmatch('[a-f0-9]{12}', uid))
        info, = json.loads(cli('container','inspect',cid))
        require(info['Id']==cid and info['Image']==plan['image'])
        labels = info['Config']['Labels']
        require(labels['dfm.preview']==session and labels['dfm.v054']==uid)
        running = info['State']['Running']
        require(type(running) is bool)
        isolated = plan.get('transport')=='exec-loopback'
        preview.container_profile(info, network, name, running, unpublished=isolated)
        check_network(cid if running else None)
        if running and not isolated:
            ports = info['NetworkSettings'].get('Ports')
            if ports in (None, {}, {'5432/tcp':None}, {'5432/tcp':[]}):
                # Cleanup only. With no listener, require both creation receipts.
                require(all((root/(kind+'.id')).is_file() for kind in ('container','network')))
            else:
                require(set(ports)=={'5432/tcp'})
                preview.endpoint(info,int(ports['5432/tcp'][0]['HostPort']))
        record(root,'identified.container',cid)
        cli('container','rm','-f',cid)
        require(not discover(cli,'container',session))
    if network:
        check_network()
        record(root,'identified.network',network)
        cli('network','rm',network)
    for kind, known in (('container',cid),('network',network)):
        require(not discover(cli,kind,session))
        if known:
            options = ['-a'] if kind=='container' else []
            require(not cli(kind,'ls',*options,'--no-trunc','--filter','id='+known,
                            '--format','{{.ID}}'))
    record(root,'removed',dict(network=network,container=cid))
