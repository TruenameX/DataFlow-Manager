"""One loopback-only relay per service. No network interface shared with Spark."""
import contextlib,socketserver,subprocess,threading,socket
from stand import *
pg='postgres:18.6-bookworm'
pgid='sha256:107127087bab983e534546e8c30085e2ae04e4d805da656d1aee9340e5957fac'
py='docker.io/library/python@sha256:139b4d7d7a59d354cc889099e972f4b3e1652b71ee03209024e74c76660d8ac7'
pyid='sha256:979e616872f487315bfcbf0363702aec93e81d3caa74ffd134082fa0e0631c68'
class Relay(socketserver.ThreadingTCPServer):
    allow_reuse_address=True
    request_queue_size=8
    def verify_request(self,request,addr):
        return addr[0]=='127.0.0.1' and self.slots.acquire(False)

@contextlib.contextmanager
def relay(cid,port,drop=None):
    destination=55432 if port==55433 else port
    class Pipe(socketserver.BaseRequestHandler):
        def handle(self):
            try:
                ident=cid() if callable(cid) else cid
                check(re.fullmatch('[a-f0-9]{64}',ident),'relay owner')
                cmd=['docker','exec','-i',ident,'bash','-c',f'exec 3<>/dev/tcp/127.0.0.1/{destination}; cat <&3 & cat >&3; kill $! 2>/dev/null']
                with subprocess.Popen(cmd,stdin=self.request,stdout=self.request if drop is None else subprocess.PIPE,stderr=subprocess.DEVNULL,env=linux['env']) as p:
                    if drop is not None:
                        while chunk:=os.read(p.stdout.fileno(),65536):
                            if drop.is_set():
                                drop.clear()
                                self.request.shutdown(socket.SHUT_RDWR)
                                break
                            self.request.sendall(chunk)
                    try:p.wait(145)
                    except subprocess.TimeoutExpired:p.kill()
            finally:self.server.slots.release()
    with Relay(('127.0.0.1',port),Pipe) as server:
        server.slots=threading.BoundedSemaphore(4)
        t=threading.Thread(target=server.serve_forever)
        t.start()
        try:yield
        finally:
            server.shutdown()
            t.join()

def service(s,role,files):
    s.deadline()
    db=role=='pg'
    img,expected,uid,mb=(pg,pgid,999,768) if db else (py,pyid,185,256)
    check(docker('image','inspect','--format','{{.Id}} {{.Architecture}}',img)==expected+' amd64','pin')
    s.log.setdefault('images',{})[role]=expected
    s.save()
    program="""
export PATH=/usr/lib/postgresql/18/bin:$PATH
initdb -D /var/lib/postgresql/data -U postgres --pwfile=/tmp/admin --auth=scram-sha-256 --locale=C --encoding=UTF8 >/tmp/init
exec postgres -D /var/lib/postgresql/data -k /tmp -p 55432 -h 127.0.0.1 -c ssl=on -c ssl_cert_file=/tmp/server.pem -c ssl_key_file=/tmp/server.key -c shared_buffers=32MB -c max_connections=12 -c log_statement=none
""" if db else '''python -BS /tmp/agent.py || {
test -e /tmp/restart || exit 1
rm /tmp/restart
exec python -BS /tmp/agent.py
}'''
    mounts=['--tmpfs','/var/lib/postgresql:rw,noexec,nosuid,nodev,size=256m,uid=999,gid=999,mode=0700'] if db else [
        '--mount','type=volume,source='+s.name+',target=/run/dfm-job,volume-nocopy']
    if not db and s.log.get('persistent'):
        program='sleep 240'
    cid=docker('create','--pull=never','--name',s.name+'-'+role,'--label',s.label,'--network=none',
        '--user',str(uid)+':'+str(uid),'--cap-drop=ALL','--read-only','--security-opt=no-new-privileges',
        '--pids-limit=96','--log-driver=none','--cpus=1','--memory='+str(mb)+'m','--memory-swap='+str(mb)+'m',
        '--shm-size=8m','--workdir=/tmp','--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=48m,mode=1777',
        *mounts,'--entrypoint=/usr/bin/timeout',img,'-k','5','240','bash','-ec',
        'umask 077; until test -f /tmp/go; do sleep .1; done; ( '+program+'\n) >/tmp/log 2>&1 || { touch /tmp/refused; sleep 40; }')
    check(cid==s.own(role),'identity')
    docker('start',cid)
    s.send(cid,files)
    result=docker('exec',cid,'bash','-ec','cat /sys/fs/cgroup/memory.max /sys/fs/cgroup/cpu.max /sys/fs/cgroup/pids.max; touch /tmp/go')
    check(result.splitlines()==[str(mb*1048576),'100000 100000','96'],'limits')
    s.log[role]=dict(id=cid,cgroup=result)
    s.save()
    if not db and s.log.get('persistent'):
        from durable import start
        start(s,cid)
    s.wait(cid,'test -f /tmp/listening' if not db else "grep -q 'ready to accept connections' /tmp/log")
    return cid
