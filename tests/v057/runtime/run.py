import os,sys,uuid,json
from stand import Stand
os.umask(0o077)
s=Stand(sys.argv[1] if len(sys.argv)>1 else uuid.uuid4().hex)
if len(sys.argv)>1:
    import fcntl
    if not s.path.is_file():raise ValueError
    s.path.with_suffix('.stop').touch()
    lock=(s.path.parent/'.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX)
    s.log=json.loads(s.path.read_text())
    s.cleanup()
    s.save(cleanup=True)
else:
    s.begin()
    try:
        s.setup()
        s.cluster()
        s.smoke()
    finally:
        s.cleanup()
        s.save(cleanup=True)
