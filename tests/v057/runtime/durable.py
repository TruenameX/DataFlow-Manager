"""One fixed host sink per operation. The guest supplies bytes, never paths."""
import hashlib
import os
import subprocess
import threading
from stand import check,here,linux

from stand import root
import runpy

protocol=runpy.run_path(str(root/'gateway/durability.py'))
MAX=protocol['MAX_SNAPSHOT']
persist=protocol['persist']


def start(s,cid):
    area=here/('tmp-'+s.key)
    directory=area/'persistent'
    check(os.path.ismount(area) and area.resolve()==area,'registry mount')
    previous=getattr(s,'sink',None)
    if previous:
        previous.join(5)
        check(not previous.is_alive(),'old gateway')
    if not s.log.get('volume'):
        directory.mkdir(mode=0o700)
        s.save(volume=[directory.stat().st_dev,directory.stat().st_ino])
        initial=b''
    else:
        check(directory.resolve()==directory and [directory.stat().st_dev,directory.stat().st_ino]==s.log['volume'],'owner')
        path=directory/'registry'
        check(not path.is_symlink() and 0<path.stat().st_size<=MAX,'missing')
        initial=path.read_bytes()
        check(hashlib.sha256(initial).digest()==s.last_ack,'uncertain registry')
    def sink():
        with subprocess.Popen(['docker','exec','-i',cid,'python','-BS','/tmp/agent.py'],
                env=linux['env'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
            try:
                proc.stdin.write(len(initial).to_bytes(4,'big')+initial)
                proc.stdin.flush()
                while header:=proc.stdout.read(4):
                    n=int.from_bytes(header,'big')
                    check(len(header)==4 and 0<n<=MAX,'size')
                    data=proc.stdout.read(n)
                    check(len(data)==n,'short snapshot')
                    s.last_ack=persist(directory,data)
                    proc.stdin.write(s.last_ack)
                    proc.stdin.flush()
            finally:proc.stdin.close()
    s.sink=threading.Thread(target=sink,daemon=True)
    s.sink.start()

def sample(s):
    from stand import docker
    import time
    window=time.time()
    fields={}
    for role in ('master','w1','w2','driver','gw','pg'):
        cid=s.log[role]['id']
        paths=['/tmp','/dev/shm']
        if role=='gw':paths.append('/run/dfm-job')
        if role=='pg':paths.append('/var/lib/postgresql')
        raw=docker('exec',cid,'bash','-ec','test ! -w /dev && test ! -w / && test ! -w /etc/hosts && df -PTk "$@"','df',*paths)
        for path,line in zip(paths,raw.splitlines()[1:],strict=True):
            _,fs,size,used,*_=line.split()
            check(fs=='tmpfs','filesystem')
            fields[role+path]=[int(size),int(used)]
    area=here/('tmp-'+s.key)
    v=os.statvfs(area)
    fields['dfm+registry']=[192*1024,(v.f_blocks-v.f_bfree)*v.f_frsize//1024]
    capacity,used=map(sum,zip(*fields.values()))
    check(capacity<=2048*1024,'aggregate')
    s.save(disk_sample=dict(kib=fields,capacity_kib=capacity,used_kib=used,seconds=time.time()-window,
        registry_bytes=(area/'persistent/registry').stat().st_size))


def pressure(s,area):
    """Fill the actual HFS+ image after the previous state has been synced."""
    import errno
    import sqlite3
    tests=runpy.run_path(str(here.parent/'test_closure.py'))
    for point in ('submit','delivery'):
        slot=area/point
        slot.mkdir(mode=0o700)
        db=slot/'db'
        db.mkdir(mode=0o700)
        jobs,key,fp,intent=tests['prepared'](db)
        try:
            if point=='delivery':
                jobs.submit(key,fp,intent)
                jobs.registry.claim_launch(key,fp)
                tests['base']['reply'](jobs,key,None)
                seal=tests['digest'](jobs.result(key,fp))
            prior=persist(slot,jobs.db.serialize())
            filler=slot/'pressure'
            try:
                with filler.open('xb') as f:
                    for _ in range(193):f.write(bytes(1048576))
                    f.flush()
                    os.fsync(f.fileno())
            except OSError as e:
                if e.errno!=errno.ENOSPC:raise
            else:raise AssertionError
            try:
                with filler.open('ab',buffering=0) as f:
                    for _ in range(512):f.write(bytes(4096))
                    os.fsync(f.fileno())
            except OSError as e:
                if e.errno!=errno.ENOSPC:raise
            else:raise AssertionError
            try:
                if point=='submit':jobs.submit(key,fp,intent)
                else:jobs.claim_delivery(key,fp,seal)
            except sqlite3.Error as e:code=e.sqlite_errorname
            else:raise AssertionError('sqlite write succeeded')
            try:persist(slot,jobs.db.serialize())
            except OSError as e:
                if e.errno!=errno.ENOSPC:raise
            else:raise AssertionError('snapshot write succeeded')
            filler.unlink()
            check(hashlib.sha256((slot/'registry').read_bytes()).digest()==prior,'prior lost')
            check(not jobs.db.execute('SELECT * FROM deliveries').fetchone(),'delivery')
            if point=='submit':
                check(jobs.status(key)['state']=='REGISTERED','intent')
                check(not jobs.db.execute('SELECT * FROM launches').fetchone(),'launch')
            check(jobs.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok','sqlite')
            s.save(**{'enospc_'+point:dict(sqlite=code,snapshot='ENOSPC',prior_preserved=True)})
        finally:jobs.db.close()
