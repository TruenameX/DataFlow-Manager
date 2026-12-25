"""One private job mount per driver. No endpoint accepts a command or path."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

from compiler import instructions,input_index
from storage import require,fingerprint,receipts


def read_private(path,limit):
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
        info=os.fstat(f.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_size<=limit)
        data=f.read(info.st_size if path.name=="events" else limit+1)
        require(len(data)==info.st_size)
        return data


def write_once(path,data):
    with path.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def telemetry(raw):
    """Project only complete, strictly typed Spark listener events."""
    require(len(raw)<=2**21)
    out={}
    tasks=set()
    stages=set()
    executors=set()
    for line in raw.splitlines(keepends=True):
        if not line.endswith(b'\n'):continue
        fields=line.decode('ascii').split()
        require(fields and len(fields)<=10)
        label=fields.pop(0)
        if label=='APP':
            require(not out and len(fields)==2 and re.fullmatch('app-[0-9-]{1,80}',fields[0]))
            out['application_id']=fields.pop(0)
        require('application_id' in out and all(re.fullmatch('[0-9]{1,19}',v) for v in fields))
        values=list(map(int,fields))
        elapsed=values.pop()
        require(elapsed>=out.get('elapsed_ms',0))
        out['elapsed_ms']=elapsed
        if label=='JOB':
            job,=values
            out['spark_job_id']=str(job)
        elif label=='TASK':
            stage,attempt,task,executor,read,written,disk,memory=values
            require(task not in tasks)
            tasks.add(task)
            stages.add(stage)
            executors.add(executor)
            out.update(stage_id=str(stage),task_id=str(task),executor_id=str(executor),
                       tasks=len(tasks),stages=len(stages),executors=len(executors))
            for k,n in [('shuffle_read',read),('shuffle_write',written),('spill',disk),('memory_spill',memory)]:
                out[k]=out.get(k,0)+n
                require(out[k]<2**63)
        else:
            require(label=='APP' and not values)
    return out


class Driver:
    def __init__(self,jobs,key,root):
        self.jobs,self.key,self.root=jobs,key,Path(root)
        require(self.root.resolve()==self.root and self.root.is_dir() and not self.root.stat().st_mode & 0o077)
        self.plan=jobs.plan(key)
        self.owner=fingerprint([key,fingerprint(self.plan)])
        self.limits=self.plan['limits']
        self.quota=min(512*1024**2,jobs.store.manifest(key,'scratch')['bytes']//4)

    def verify_owner(self):
        require(read_private(self.root/'owner',64)==self.owner.encode())

    def stage(self):
        require(self.jobs.status(self.key)['state']=='ACCEPTED')
        require(not any(self.root.iterdir()))
        write_once(self.root/'owner',self.owner.encode())
        inputs=self.root/'input'
        inputs.mkdir(mode=0o700)
        (self.root/'attempts').mkdir(mode=0o700)
        steps=self.plan['steps']
        slots={i:self.jobs.store.complete(self.key,'in-'+str(i)) for i,s in enumerate(steps) if s['op']=='Source'}
        index=input_index(steps,{i:m['blocks'] for i,m in slots.items()},stage_bytes=self.quota,
            **{k:self.limits[k] for k in ('row_bytes','batch_rows','batch_bytes')})
        for i,m in slots.items():
            for n,b in enumerate(m['blocks']):
                data=self.jobs.store.get(self.key,'in-'+str(i),n)
                require(sha256(data).hexdigest()==b['sha256'])
                write_once(inputs/f'{i}-{n}',data)
        write_once(self.root/'index',index)
        write_once(self.root/'instructions',instructions(steps))
        return dict(input_rows=sum(m['rows'] for m in slots.values()),input_bytes=sum(m['bytes'] for m in slots.values()))

    def finish(self,application_id,expected_partitions):
        self.verify_owner()
        row=self.jobs.status(self.key)
        require(row['state']=='RUNNING' and row['application_id']==application_id)
        events=read_private(self.root/'events',2**21)
        require(events.endswith(b'\n') and telemetry(events)['application_id']==application_id)
        # One collect, no speculation or retries. Include empty output partitions.
        tasks=[line.split() for line in events.splitlines() if line.startswith(b'TASK ')]
        require(tasks)
        final=max(int(t[1]) for t in tasks)
        winners={int(t[3]) for t in tasks if int(t[1])==final and int(t[2])==0}
        files=receipts(read_private(self.root/'receipts',4+4096*80),expected_partitions,
                       self.quota,successful=winners)
        blocks=[desc for _,desc in files]
        result=dict(operation=self.key,fingerprint=row['digest'],schema=fingerprint(self.plan['steps'][-1]['schema']),
                    blocks=blocks,rows=sum(b['rows'] for b in blocks),bytes=sum(b['size'] for b in blocks))
        self.jobs.reserve(self.key,'out',result)
        folder=self.root/'attempts'
        require(folder.resolve()==folder)
        for name,b in files:
            data=read_private(folder/name,b['size'])
            self.jobs.store.put(self.key,'out',b['number'],data)
        self.jobs.finish(self.key,row['revision'])
        return dict(output_rows=result['rows'],output_bytes=result['bytes'])

    def run(self,artifact,guard):
        require(guard is not None and guard.admitted(self.key,self.owner))
        registry=self.jobs.registry
        registry.claim_launch(self.key,fingerprint(self.plan))
        try:
            self._run(artifact,guard,lambda info:registry.report(self.key,info))
        except Exception:
            row=registry.read(self.key)
            state=row['state']
            if state in ('ACCEPTED','RUNNING','CANCEL_REQUESTED'):
                result='UNKNOWN'
                if state!='ACCEPTED' and guard.stopped(self.key,row['application_id']):
                    result='CANCELLED' if state=='CANCEL_REQUESTED' else 'FAILED'
                registry.advance(self.key,row['revision'],result)
            raise

    def _run(self,artifact,guard,report):
        # Deployment guard owns the external namespaces, cgroups and executor fencing.
        # The installed service has no guard until an independent admission decision.
        require(guard is not None and guard.admitted(self.key,self.owner))
        require(self.root==Path('/run/dfm-job') and self.root.is_mount())
        require(artifact==Path('/opt/dfm/dfm.jar'))
        require(sha256(read_private(artifact,8388608)).hexdigest()==self.plan['engine']['artifact'])
        counters=self.stage()
        self.verify_owner()
        require(self.jobs.status(self.key)['state']=='ACCEPTED')
        write_once(self.root/'launch.intent',self.owner.encode())
        app=None
        command=['/opt/spark/bin/spark-submit','--master','spark://master:7077','--deploy-mode','client',
                 '--driver-memory','512m','--executor-memory','512m','--class','dfm.Application',str(artifact)]
        with subprocess.Popen(command,env={'PATH':'/opt/java/openjdk/bin:/usr/bin:/bin','JAVA_HOME':'/opt/java/openjdk',
                'SPARK_CONF_DIR':'/opt/dfm/conf'},stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,start_new_session=True,close_fds=True) as proc:
            try:
                while True:
                    row=self.jobs.status(self.key)
                    require(row['state'] in ('ACCEPTED','RUNNING'))
                    done=proc.poll() is not None
                    if (self.root/'events').exists():
                        info=telemetry(read_private(self.root/'events',2**21))
                        if info:
                            if app is None:
                                app=info['application_id']
                                self.jobs.registry.advance(self.key,row['revision'],'RUNNING',app)
                            require(info['application_id']==app)
                            report({**counters,**info})
                    if done:break
                    time.sleep(.5)
                require(proc.returncode==0 and app and guard.stopped(self.key,app))
                report({**counters,**info,**self.finish(app,guard.partitions(self.key,app))})
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                guard.fence(self.key,app)


def dispatch(jobs,key,artifact,guard):
    """Called solely by an admitted supervisor with the private mount already attached."""
    driver=Driver(jobs,key,'/run/dfm-job')
    driver.run(artifact,guard)
    return jobs.status(key)


def retire(jobs,key,guard):
    """Supervisor-only. A spool tombstone alone cannot attest executor shutdown."""
    row=jobs.registry.read(key)
    require(row['state'] in ('SUCCEEDED','CANCELLED','FAILED'))
    if row['state']=='SUCCEEDED' and not row['delivery_cancelled']:
        require(jobs.db.execute('SELECT 1 FROM deliveries WHERE op=?',(key,)).fetchone())
    require(guard.stopped(key,row['application_id']) is True)
    require(guard.released(key,row['digest']) is True)
    jobs.store.clean(key)
    with jobs.db:
        jobs.db.execute('BEGIN IMMEDIATE')
        inserted=jobs.db.execute('INSERT OR IGNORE INTO fenced VALUES(?,?)',(key,row['digest']))
        if inserted.rowcount:
            jobs.db.execute('UPDATE jobs SET revision=revision+1 WHERE operation=?',(key,))


def supervise(jobs,key,artifact,guard):
    """Single deployment supervisor, invoked synchronously on one dedicated thread.

    An interrupted launch is reconciled, never dispatched twice. The deployment
    must keep polling until fencing and per-operation release are both confirmed.
    """
    require(guard is not None)
    peer=jobs.peer()
    try:
        return _step(peer,key,artifact,guard)
    finally:
        peer.db.close()


def _step(jobs,key,artifact,guard):
    row=jobs.status(key)
    if row['state']=='RUNNING':
        # The sole synchronous driver loop has already exited without finalization.
        row=jobs.registry.advance(key,row['revision'],'UNKNOWN')
    if jobs.db.execute('SELECT 1 FROM fenced WHERE op=? AND digest=?',(key,row['digest'])).fetchone():
        return row
    if row['state']=='ACCEPTED':
        if not jobs.db.execute('SELECT 1 FROM launches WHERE op=?',(key,)).fetchone():
            return dispatch(jobs,key,artifact,guard)
        # Previous supervisor may have exited after persisting launch intent.
        row=jobs.registry.advance(key,row['revision'],'UNKNOWN')
    if row['state'] in ('UNKNOWN','CANCEL_REQUESTED'):
        guard.fence(key,row['application_id'])
        if guard.stopped(key,row['application_id']) is not True:
            return row
        target='CANCELLED' if row['state']=='CANCEL_REQUESTED' else 'FAILED'
        row=jobs.registry.advance(key,row['revision'],target)
    if row['state']=='SUCCEEDED' and not row['delivery_cancelled']:
        if not jobs.db.execute('SELECT 1 FROM deliveries WHERE op=?',(key,)).fetchone():
            if not jobs.registry.expired(key):
                return row
            row=jobs.cancel(key)
    if row['state'] in ('CANCELLED','FAILED','SUCCEEDED'):
        guard.fence(key,row["application_id"])
        retire(jobs,key,guard)
    return jobs.status(key)


class IsolatedSupervisor:
    """One external driver. No Docker API, commands or host paths on the wire.

    Invoked by the private deployment loop, never an HTTP request. The platform
    stages only a pinned application and confirms process exit outside the job
    mount. Loss of this loop is fail-closed, without relaunch or publication.
    """
    def __init__(self,jobs,key,expected,partitions):
        require(type(partitions) is int and 1<=partitions<=4096)
        self.jobs,self.key,self.expected=jobs,key,expected
        self.partitions=partitions
        self.driver=None
        self.counters={}

    def poll(self,*,stopped=False,failed=False):
        registry=self.jobs.registry
        row=self.jobs.status(self.key)
        require(row['digest']==self.expected)
        require(type(stopped) is bool and type(failed) is bool)
        if failed:
            require(stopped)
            if row['state']=='ACCEPTED':
                row=registry.advance(self.key,row['revision'],'UNKNOWN')
            if row['state'] in ('UNKNOWN','RUNNING'):
                return registry.advance(self.key,row['revision'],'FAILED')['state']
            require(row['state'] in ('FAILED','CANCEL_REQUESTED','CANCELLED'))
        if row['state']=='CANCEL_REQUESTED' and stopped:
            return registry.advance(self.key,row['revision'],'CANCELLED')['state']
        if row['state']=='ACCEPTED' and self.driver is None:
            require(not stopped)
            registry.claim_launch(self.key,self.expected)
            self.driver=Driver(self.jobs,self.key,'/run/dfm-job')
            self.counters=self.driver.stage()
            steps=self.driver.plan['steps']
            if not any(step['op'] in ('Join','Aggregate') for step in steps):
                self.partitions=max(1,len(self.jobs.store.manifest(self.key,'in-0')['blocks']))
            write_once(self.driver.root/'launch.intent',self.driver.owner.encode())
            return 'STAGED'
        if row['state'] not in ('ACCEPTED','RUNNING'):
            return row['state']
        require(self.driver is not None)
        path=self.driver.root/'events'
        if not path.exists():
            require(not stopped)
            return row['state']
        info=telemetry(read_private(path,2**21))
        if not info:
            require(not stopped)
            return row['state']
        app=info['application_id']
        if row['state']=='ACCEPTED':
            registry.advance(self.key,row['revision'],'RUNNING',app)
        registry.report(self.key,{**self.counters,**info})
        if stopped:
            try:
                result=self.driver.finish(app,self.partitions)
            except (ValueError,OSError,OverflowError):
                # Stop was independently confirmed. Never seal a partial delivery.
                current=registry.read(self.key)
                require(current['state']=='RUNNING' and current['application_id']==app)
                return registry.advance(self.key,current['revision'],'FAILED')['state']
            registry.report(self.key,{**self.counters,**info,**result})
            return 'SUCCEEDED'
        return 'RUNNING'
