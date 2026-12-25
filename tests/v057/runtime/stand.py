"""One fixed Docker Desktop engineering stand. No arbitrary commands from gateway."""
import fcntl, hashlib, io, json, os, re, runpy, secrets, sys, tarfile, time, uuid
from pathlib import Path
here=Path(__file__).resolve().parent
root=here.parents[2]
linux=runpy.run_path(str(here.parent/'cycle/linux.py'))
image=linux['image']
iid='sha256:a4164f9eadf476a2d6951ef93e1e0eb3bdeb88af7e6a9fe50f022ba600a90001'
jar=here.parent/'cycle/dfm.jar'
jarhash='9c540645c47425ec9f43c9397e1d0374bc199f66d341d5b04b3e13b6d3f32765'
def check(b,reason):
    if not b:raise RuntimeError(reason)
def docker(*args,**kw):
    r=linux['cmd'](*args,**kw)
    if r.returncode:
        # Never pass Spark logs, credentials or command arguments to caller.
        if args[0] in ('create','volume','network'):
            print(r.stderr.decode()[:240],flush=True)
        raise RuntimeError('docker '+args[0]+' exit '+str(r.returncode))
    return r.stdout.decode().strip()

class Stand:
    def __init__(self,key):
        check(re.fullmatch('[a-f0-9]{32}',key),'key')
        self.key=key
        self.name='dfm-inf-'+key
        self.label='dfm.runtime='+key
        self.path=here/(key+'.json')
        self.log={}
    def save(self,**items):
        self.log.update(items)
        tmp=self.path.with_suffix('.next')
        with tmp.open('w') as f:
            payload=json.dumps(self.log,indent=2)
            check(len(payload.encode())<=4*1024**2,'evidence limit')
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.path)
    def own(self,role):
        name=self.name+'-'+role
        ids=docker('ps','-aq','--no-trunc','--filter','label='+self.label,'--filter','name=^/'+name+'$').split()
        if not ids:return None
        check(len(ids)==1 and docker('inspect','--format','{{.Name}} {{.Image}}',ids[0])=='/'+name+' '+self.log.get('images',{}).get(role,iid),'owner')
        return ids[0]
    def cleanup(self):
        for role in ['driver','w1','w2','master','probe','gw','pg']:
            cid=self.own(role)
            if cid:
                if docker('inspect','--format','{{.State.Running}}',cid)=='true':
                    docker('stop','-t','4',cid)
                check(docker('inspect','--format','{{.State.Pid}}',cid)=='0','still running')
                docker('rm',cid)
        check(not docker('ps','-aq','--filter','label='+self.label),'container left')
        for kind in ('network','volume'):
            def names():return docker(kind,'ls','--filter','label='+self.label,'--format','{{.Name}}')
            allowed={self.name}
            if kind=='volume':allowed.add(self.name+'-registry')
            for name in names().splitlines():
                check(name in allowed,'resource owner')
                docker(kind,'rm',name)
            check(not names(),'remaining '+kind)
        if hasattr(self,'sink'):
            self.sink.join(5)
            check(not self.sink.is_alive(),'sink')
        if self.log.get('workspace'):
            from quota import release
            release(self)
    def deadline(self):
        check(not self.path.with_suffix(".stop").exists(),"cancelled")
        check(time.time()<self.log['until'] and time.monotonic()<self.end,'timeout')
    def create(self,role,script):
        self.deadline()
        mb=512 if role=='master' else 128 if role=='probe' else 1024
        args=['create','--pull=never','--name',self.name+'-'+role,'--label',self.label,
            '--network','none' if role=='probe' else self.name,'--hostname',role,
            '--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--user=185:185',
            '--memory='+str(mb)+'m','--memory-swap='+str(mb)+'m','--cpus=1','--pids-limit=192',
            '--shm-size=1m','--log-driver=none','--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=96m,mode=1777',
            '--workdir=/tmp','--entrypoint=/usr/bin/timeout','-i']
        if role!='probe':args+=['--network-alias',role]
        if role in ('w1','w2','driver'):
            args+=['--mount','type=volume,source='+self.name+',target=/run/dfm-job,volume-nocopy']
        cid=docker(*args,image,'-k','5','245','bash','-ec',script)
        check(cid==self.own(role),'ownership')
        info=docker('inspect','--format','{{.HostConfig.Memory}} {{.HostConfig.NanoCpus}} {{.HostConfig.PidsLimit}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.Privileged}} {{len .HostConfig.PortBindings}}',cid)
        check(info==f'{mb*1048576} 1000000000 192 true false 0','limits')
        self.log[role]=dict(id=cid,limits=info)
        self.save()
        return cid
    def begin(self):
        self.lock=(here/'.lock').open('a')
        fcntl.flock(self.lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for file in here.glob('????????????????????????????????.json'):
            check(json.loads(file.read_text()).get('cleanup') is True,'pending stand')
        check(docker('image','inspect','--format','{{.Id}} {{.Architecture}} {{.Os}} {{if index .Config "Volumes"}}1{{else}}0{{end}}',image)==iid+' amd64 linux 0','image')
        check(hashlib.sha256(jar.read_bytes()).hexdigest()==jarhash,'jar')
        self.end=time.monotonic()+230
        self.save(operation=self.key,until=int(time.time())+230,jar=jarhash,image=image)
        print(self.key,flush=True)
    def setup(self):
        cid=self.create('probe',"""awk '/^MemAvailable:/{print $2}' /proc/meminfo
cat /sys/fs/cgroup/memory.max /sys/fs/cgroup/cpu.max /sys/fs/cgroup/pids.max
df -Pk / | tail -1 | awk '{print $4}'
test -x /opt/spark/bin/spark-submit
test -r /opt/spark/jars/spark-sql_2.13-4.3.0.jar
javac -version""")
        out=docker('start','-a',cid)
        self.save(probe_result=out)
        print(out,flush=True)
        fields=out.splitlines()
        check(fields[1:4]==['134217728','100000 100000','192'] and fields[-1]=='javac 17.0.21.1','cgroup')
        check(int(fields[0])>=5*1024**2 and int(fields[4])>=3*1024**2,'headroom')
        self.deadline()
        docker('network','create','--internal','--label',self.label,self.name)
        check(docker('network','inspect','--format','{{.Internal}}',self.name)=='true','network')
        self.deadline()
        docker('volume','create','--driver','local','--opt','type=tmpfs','--opt','device=tmpfs',
            '--opt','o=size=32m,uid=185,gid=185,mode=0700,noexec,nodev,nosuid','--label',self.label,self.name)
        cid=self.boot('w1')
        docker('start',cid)
        result=docker('exec',cid,'bash','-ec',"""df -PTk /run/dfm-job /tmp
cd /run/dfm-job
test -w .
if dd if=/dev/zero of=test bs=1M count=33 2> /tmp/reason; then exit 1; fi
grep 'No space left on device' /tmp/reason
rm test""")
        self.save(disk=result)
        print(result)
    def boot(self,role):
        programs={
        'master':'spark-class org.apache.spark.deploy.master.Master --host master --port 7077',
        'driver':'spark-submit --master spark://master:7077 --deploy-mode client --driver-memory 512m --executor-memory 512m --class dfm.Application /tmp/dfm.jar'}
        worker='spark-class org.apache.spark.deploy.worker.Worker --host '+role+' --cores 1 --memory 512m --work-dir /tmp/work spark://master:7077'
        main=programs.get(role,worker)
        pre="""umask 077
export PATH=/opt/spark/bin:$PATH HOME=/tmp SPARK_CONF_DIR=/tmp/conf SPARK_LOCAL_DIRS=/tmp/local SPARK_DAEMON_MEMORY=160m
export SPARK_DAEMON_JAVA_OPTS="-XX:ActiveProcessorCount=1"
until test -f /tmp/ready; do sleep .2; done
"""
        if sys.argv[1:] in (['unicode'],['empty'],['commit']):
            pre+='export JAVA_TOOL_OPTIONS="-Xlog:class+load=info:file=/tmp/classes-%p.log"\n'
        if role!='driver':pre+='export SPARK_LOCAL_IP=127.0.0.1\n'
        if role=='w1':
            pre+="""
SPARK_CONF_DIR=/tmp/bad timeout -k 2 10 """+worker+""" >/tmp/negative 2>&1 || true
! grep -q 'Successfully registered' /tmp/negative || exit 14
grep -Eqi 'authentication failed|authentication error|failed to authenticate|mismatched|badpadding|tag mismatch|invalidkey|handshake failed|invalid mac|signature verification|authentication exception' /tmp/negative || { touch /tmp/refused; sleep 60; exit 15; }
touch /tmp/denied
"""
        if role=='w2' and self.log.get('transport_probe'):
            pre+="""
SPARK_CONF_DIR=/tmp/plain timeout -k 2 10 """+worker+""" >/tmp/plainlog 2>&1 || true
if grep -q 'Successfully registered' /tmp/plainlog; then touch /tmp/refused; sleep 40; exit 1; fi
grep -Eqi 'authentication|handshake|SASL|connection.*closed' /tmp/plainlog || { touch /tmp/refused; sleep 40; exit 1; }
touch /tmp/plain-denied
"""
        return self.create(role,pre+'set +e\n'+main+' >/tmp/service 2>&1\necho $? >/tmp/exit\nsleep 100')
    def send(self,cid,files):
        buf=io.BytesIO()
        with tarfile.open(fileobj=buf,mode='w') as archive:
            for name,data in files.items():
                entry=tarfile.TarInfo(name)
                entry.size=len(data)
                entry.mode=0o600
                archive.addfile(entry,io.BytesIO(data))
        docker('exec','-i',cid,'tar','--no-same-owner','-xC','/tmp','-f','-',input=buf.getvalue())
    def start(self,role):
        self.deadline()
        cid=self.log[role]['id'] if role=='w1' else self.boot(role)
        if role!='w1':docker('start',cid)
        prop=(root/'gateway/spark-defaults.conf').read_bytes()+b"""
spark.io.compression.codec lz4
spark.shuffle.mapStatus.compression.codec lz4
spark.driver.host driver
spark.driver.bindAddress 0.0.0.0
spark.sql.warehouse.dir file:/tmp/warehouse
spark.driver.extraJavaOptions -XX:ActiveProcessorCount=1
spark.executor.extraJavaOptions -XX:ActiveProcessorCount=1
spark.authenticate.secret """
        if self.log.get('spill_test'):
            prop=b'spark.shuffle.spill.numElementsForceSpillThreshold 2\n'+prop
        files={'conf/spark-defaults.conf':prop+self.secret}
        if role=='w1':files['bad/spark-defaults.conf']=prop+secrets.token_hex(32).encode()
        if role=='w2' and self.log.get('transport_probe'):
            files['plain/spark-defaults.conf']=prop.replace(b'spark.network.crypto.enabled true',b'spark.network.crypto.enabled false')+self.secret
        if role=='driver':files['dfm.jar']=jar.read_bytes()
        self.send(cid,files)
        if role=='driver':
            check(docker('exec',cid,'sha256sum','/tmp/dfm.jar').split()[0]==jarhash,'jar')
        if role=='driver' and self.log.get('run'):
            self.authorize_driver()
        result=docker('exec',cid,'bash','-ec',"""cat /sys/fs/cgroup/memory.max /sys/fs/cgroup/cpu.max /sys/fs/cgroup/pids.max
test "$(df -Pk /tmp|tail -1|awk '{print $2}')" = 98304
if test -d /run/dfm-job; then test "$(df -Pk /run/dfm-job|tail -1|awk '{print $2}')" = 32768; fi
! grep -q '00000000 00000000' /proc/net/route || exit 10
touch /tmp/ready""")
        self.log[role]['cgroup']=result
        print(role,result,flush=True)
        return cid
    def wait(self,cid,condition):
        for _ in range(90):
            self.deadline()
            result=docker('exec',cid,'bash','-c',"""if """+condition+"""; then echo ok; elif test -f /tmp/refused || test -f /tmp/exit; then echo failed; fi""")
            if result=='ok':return
            if result=='failed':break
            time.sleep(.65)
        category=docker('exec',cid,'bash','-c',"""grep -hEo 'UnsatisfiedLinkError|libzstd|OutOfMemoryError|Permission denied|Authentication failed|invalid_staging|No space left on device|NoClassDefFoundError|Connection refused|ClassNotFoundException|TimeoutException|ValueError|TypeError' /tmp/{negative,service,log} 2>/dev/null |sort -u""")
        self.save(diagnostic=category)
        print(category,flush=True)
        raise RuntimeError('runtime readiness')
    def cluster(self):
        self.secret=secrets.token_hex(32).encode()
        master=self.start('master')
        self.wait(master,"grep -q 'elected leader' /tmp/service")
        for role in ['w1','w2']:
            cid=self.start(role)
            self.wait(cid,"grep -q 'Successfully registered' /tmp/service")
        self.save(wrong_secret_denied=True)
        if self.log.get('scenario'):
            if self.log.get('transport_probe'):docker('exec',cid,'test','-e','/tmp/plain-denied')
            ports={}
            for address in ('master/8080','w1/8081','master/6066'):
                ports[address]=docker('exec',cid,'bash','-c','if timeout 2 bash -c "exec 3<>/dev/tcp/'+address+'"; then echo reachable; else echo refused; fi')
            self.save(no_crypto_denied=bool(self.log.get('transport_probe')),service_tcp=ports)
    def smoke(self):
        import struct
        sys.path.insert(0,str(root/'gateway'))
        from compiler import instructions,input_index
        from lifecycle import telemetry,receipts
        schema=[['integer',False]]
        steps=[dict(op='Source',args=[],parents=[],schema=schema),dict(op='Mapping',args=[0],parents=[0],schema=schema)]
        files={}
        descriptors=[]
        for i in range(32):
            raw=struct.pack('>iBi',5,0,i)
            files['data/input/0-'+str(i)]=raw
            descriptors.append(dict(number=i,size=len(raw),rows=1,sha256=hashlib.sha256(raw).hexdigest()))
        files['data/index']=input_index(steps,{0:descriptors},stage_bytes=8388608,batch_rows=10000,batch_bytes=8388608,row_bytes=262144)
        files['data/instructions']=instructions(steps)
        w=self.own('w1')
        self.send(w,files)
        docker('exec',w,'bash','-ec','mkdir /run/dfm-job/attempts; cp -r /tmp/data/* /run/dfm-job/')
        cid=self.start('driver')
        self.wait(cid,'test -f /tmp/exit && grep -qx 0 /tmp/exit')
        def read(path):
            r=linux['cmd']('exec',cid,'head','-c','1048576','/run/dfm-job/'+path)
            check(r.returncode==0,'file')
            return r.stdout
        events=read('events')
        stats=telemetry(events)
        parts=receipts(read('receipts'),32,8388608)
        out=[]
        for file,b in parts:
            raw=read('attempts/'+file)
            check(hashlib.sha256(raw).hexdigest()==b['sha256'],'checksum')
            out.append(struct.unpack('>iBi',raw)[2])
        check(sorted(out)==list(range(32)),'oracle')
        proof=docker('exec',cid,'bash','-ec','cat /run/dfm-job/attempts/read-*')
        check(all(re.fullmatch(r'(?:[0-9]+ ){8}[a-f0-9]{64}',l) for l in proof.splitlines()),'read proofs')
        self.save(stats=stats,events=events.decode(),reads=proof,output=sorted(out))
        print(stats)
