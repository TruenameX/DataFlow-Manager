"""Private POSIX staging for connector metadata. Only the parent removes a workspace."""
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from uuid import uuid4

_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_LEASE = 'DFM_METADATA_LEASE'
_MARKER = '.owner'
_STAGE = 'stage'
_operation = None


def _check(condition):
    if not condition:
        raise OSError('unsafe_metadata_workspace')


def _identity(info):
    _check(info.st_uid == os.getuid() and stat.S_ISDIR(info.st_mode)
           and stat.S_IMODE(info.st_mode) == 0o700)
    return info.st_dev, info.st_ino


def _root():
    root = Path(tempfile.gettempdir()).resolve(strict=True) / f'dfm-metadata-{os.getuid()}'
    protected = [os.environ.get('DATAFLOW_EXECUTION_ROOT', '.execution')]
    protected.extend(os.environ[k] for k in (
        'DATAFLOW_FERNET_KEY_FILE', 'DFM_DB_PASSWORD_FILE', 'DATAFLOW_SOURCE_CA',
        'DATAFLOW_NETWORK_POLICY') if os.environ.get(k))
    roots = json.loads(os.environ.get('DATAFLOW_FILE_ROOTS', '{}'))
    protected.extend(record['path'] for record in roots.values())
    for name in protected:
        other = Path(name).resolve()
        _check(not root.is_relative_to(other) and not other.is_relative_to(root))
    return root


def _record(root, name, identity):
    # A name alone never authorizes removal, even under a private parent.
    return json.dumps(['dfm-metadata-v1', _identity(root.lstat()), name, identity]).encode()


def _validate(root, name, fd):
    identity = _identity(os.fstat(fd))
    _check(identity == _identity((root / name).lstat()))
    mark = os.open(_MARKER, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(mark, 'rb') as stream:
        info = os.fstat(mark)
        _check(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
               and info.st_nlink == 1 and not info.st_mode & 0o077)
        _check(stream.read(512) == _record(root, name, identity))


def _remove(root, name, fd):
    _validate(root, name, fd)
    names = set(os.listdir(fd))
    _check(names <= {_STAGE, _MARKER})
    if _STAGE in names:
        info = os.stat(_STAGE, dir_fd=fd, follow_symlinks=False)
        _check(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
               and info.st_nlink == 1 and not info.st_mode & 0o077)
        os.unlink(_STAGE, dir_fd=fd)
    # Retire before unlinking the marker. Incomplete setup/retirement can
    # leave an empty directory but cannot leave a payload outside recovery.
    retired = root / ('retired-' + uuid4().hex)
    os.rename(root / name, retired)
    os.unlink(_MARKER, dir_fd=fd)
    retired.rmdir()


def recover():
    """Only registered operations without a live parent OR worker lease are eligible."""
    root = _root()
    try:
        _identity(root.lstat())
    except FileNotFoundError:
        return False
    busy = False
    for name in os.listdir(root):
        if not re.fullmatch(r'op-[0-9a-f]{32}', name):
            continue
        try:
            fd = os.open(root / name, _DIR)
        except FileNotFoundError:
            continue
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                busy = True
                continue
            if (root / name).exists():
                _remove(root, name, fd)
        finally:
            os.close(fd)
    return busy


class Workspace:
    def __init__(self):
        root = self.root = _root()
        root.mkdir(mode=0o700, exist_ok=True)
        _identity(root.lstat())
        self.name = 'op-' + uuid4().hex
        pending = root / ('new-' + uuid4().hex)
        pending.mkdir(mode=0o700)
        self.fd = os.open(pending, _DIR)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            identity = _identity(os.fstat(self.fd))
            mark = os.open(_MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=self.fd)
            with os.fdopen(mark, 'wb') as stream:
                stream.write(_record(root, self.name, identity))
            pending.rename(self.path)
        except BaseException:
            os.close(self.fd)
            raise

    @property
    def path(self):
        return self.root / self.name

    def options(self, env):
        _validate(self.root, self.name, self.fd)
        env.update(TMPDIR=str(self.path), DFM_METADATA_LEASE=str(self.fd))
        return {'pass_fds': (self.fd,)}

    def close(self):
        # Called only after wait() or a confirmed spawn failure.
        try:
            _check(self.root == _root())
            _remove(self.root, self.name, self.fd)
        finally:
            os.close(self.fd)


def enter_worker():
    """Verify inherited descriptor before any file adapter opens the source."""
    global _operation
    fd = int(os.environ.pop(_LEASE))
    path = Path(os.environ['TMPDIR'])
    _validate(path.parent, path.name, fd)
    os.set_inheritable(fd, False)
    tempfile.tempdir = str(path)
    _operation = path


def operation_path():
    return _operation
