"""Private synthetic-session interpreter. Installed as a script by prepare()."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import threading
import time

MODULES = {'dataflow_manager.' + suffix for suffix in (
    'security.check_worker', 'security.check_launcher', 'metadata.worker', 'execution.worker')}
ANCHOR = ['-B', '-c', 'import sys; sys.stdin.buffer.read()']


def require(ok):
    if not ok:
        raise RuntimeError('unverified preview process')


def fingerprint(root):
    digest = hashlib.sha256()
    for path in sorted(root.rglob('*')):
        require(not path.is_symlink())
        if path.is_dir():
            continue
        require(path.is_file() and path.suffix not in {'.pyc', '.pyo', '.pth'})
        digest.update(os.fsencode(path.relative_to(root)) + b'\0')
        with path.open('rb') as stream:
            digest.update(hashlib.file_digest(stream, 'sha256').digest())
    return digest.hexdigest()


def identities(root):
    # Private local APFS tree. Every replacement or in-place write changes
    # inode or ctime. Check directory membership too, including new caches.
    digest = hashlib.sha256()
    def visit(folder):
        with os.scandir(folder) as listing:
            for entry in sorted(listing, key=lambda e:e.name):
                st = entry.stat(follow_symlinks=False)
                require(not entry.is_symlink())
                digest.update(os.fsencode(entry.path)+b'\0')
                digest.update(str((st.st_dev,st.st_ino,st.st_mode,st.st_size,st.st_ctime_ns)).encode())
                if entry.is_dir(follow_symlinks=False):
                    visit(entry.path)
    require(not root.is_symlink())
    visit(root)
    return digest.hexdigest()


def prepare(base, runtime, site, expected, deadline, body):
    import shutil
    deps = runtime/'deps'
    shutil.copytree(site, deps, symlinks=True, ignore=shutil.ignore_patterns(
        '__pycache__', '*.pyc', '*.pyo', '*.pth'))
    baseline = identities(runtime)
    require(fingerprint(deps) == expected and identities(runtime)==baseline)
    (base/'lease').touch(exist_ok=False)
    (base/'open').touch(exist_ok=False)
    wrapper = base/'python'
    header = f'#!{sys.executable} -ISB\n'
    require(len(header)<240 and ' ' not in sys.executable)
    with wrapper.open('xb') as out:
        out.write(header.encode() + body)
    wrapper.chmod(0o500)
    (base/'profile').write_text(json.dumps([baseline, deadline]))
    return wrapper


def admit(base, role):
    # No PID signalling. A lease is kept until the kernel closes the process's
    # descriptors, including on SIGKILL. Late arrivals cannot cross revocation.
    lease = os.open(base/'lease', os.O_RDONLY)
    fcntl.flock(lease, fcntl.LOCK_SH | fcntl.LOCK_NB)
    expected, deadline = json.loads((base/'profile').read_bytes())

    def active():
        return (base/'open').is_file() and time.monotonic() < deadline

    require(active())
    def monitor():
        try:
            while active():
                time.sleep(.1)
        finally:
            os._exit(125)
    threading.Thread(target=monitor, daemon=True).start()
    runtime = base/'runtime'
    require(identities(runtime) == expected and active())
    with (base/'members').open('a') as log:
        log.write(f'{os.getpid()} {role}\n')
    sys.pycache_prefix = os.devnull
    sys.path.extend([str(runtime/'src'), str(runtime/'deps')])
    sys.executable = str(base/'python')


def dispatch(args):
    require(sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode
            and sys.version_info[:2] == (3, 12) and __debug__)
    base = Path(__file__).resolve().parent
    if args == ANCHOR:
        admit(base, 'anchor')
        sys.stdin.buffer.read()
    elif len(args)==2 and args[0]=='api' and args[1].isdigit():
        admit(base, 'api')
        import uvicorn
        uvicorn.run('dataflow_manager.main:app', fd=int(args[1]), log_level='warning',
                    app_dir=None)
    else:
        require(args[:2]==['-B','-m'] and len(args)>=3 and args[2] in MODULES)
        admit(base, args[2])
        sys.argv = args[2:]
        runpy.run_module(args[2], run_name='__main__', alter_sys=True)


def drain(base, timeout=10):
    (base/'open').unlink(missing_ok=True)
    end = time.monotonic() + timeout
    with (base/'lease').open('rb') as lease:
        while True:
            try:
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except BlockingIOError:
                require(time.monotonic()<end)
                time.sleep(.05)


def supervise(base, process, deadline, cancelled, register=lambda: None):
    try:
        register()
        while process.poll() is None:
            if cancelled() or time.monotonic() >= deadline:
                raise InterruptedError('preview cancelled or expired')
            time.sleep(.05)
        require(process.returncode == 0)
    finally:
        (base/'open').unlink(missing_ok=True)
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        drain(base)


if __name__ == '__main__':
    dispatch(sys.argv[1:])
