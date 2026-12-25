"""One fixed-size local workspace. Never detach by guessed device or disk name."""
import contextlib,subprocess,plistlib,os,errno
from pathlib import Path
from stand import check,here

def image(*args):
    return subprocess.run(['/usr/bin/hdiutil',*args],capture_output=True,check=True,timeout=30).stdout

def detach(path,mount):
    matches=[i for i in plistlib.loads(image('info','-plist'))['images'] if i['image-path']==str(path)]
    if not matches:return
    check(len(matches)==1 and any(x.get('mount-point')==str(mount) for x in matches[0]['system-entities']),'ownership')
    image('detach',str(mount))

def release(s):
    path=here/('tmp-'+s.key+'.dmg')
    mount=here/('tmp-'+s.key)
    if not s.log.get('workspace'):return
    if path.exists():
        st=path.lstat()
        check(not path.is_symlink() and path.is_file() and st.st_uid==os.getuid() and st.st_nlink==1 and
              [st.st_dev,st.st_ino]==s.log['workspace'],'workspace identity')
        detach(path,mount)
        check(not os.path.ismount(mount),'mounted')
        path.unlink()
    if mount.exists():mount.rmdir()

@contextlib.contextmanager
def quota(s):
    path=here/('tmp-'+s.key+'.dmg')
    mount=here/('tmp-'+s.key)
    check(not path.exists() and not path.is_symlink(),'collision')
    mount.mkdir(mode=0o700)
    try:
        image('create','-fs','HFS+','-size','192m','-type','UDIF','-volname',s.name,str(path))
        st=path.lstat()
        s.save(workspace=[st.st_dev,st.st_ino])
        image('attach','-nobrowse','-noautoopen','-owners','on','-mountpoint',str(mount),str(path))
        info=os.statvfs(mount)
        check(os.path.ismount(mount) and info.f_blocks*info.f_frsize<=192*1024**2,'capacity')
        probe=mount/'probe'
        try:
            with probe.open('xb') as f:
                for _ in range(193):f.write(bytes(1048576))
                f.flush()
                os.fsync(f.fileno())
        except OSError as e:
            if e.errno!=errno.ENOSPC:raise
            s.save(local_enospc=True,local_bytes=info.f_blocks*info.f_frsize)
        else:raise RuntimeError('physical limit')
        finally:probe.unlink(missing_ok=True)
        yield mount
    finally:
        # Stand.cleanup detaches only after every bind consumer has stopped.
        s.save(workspace_exit=True)
