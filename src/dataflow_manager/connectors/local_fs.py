"""POSIX private data roots. Only the trusted service account may mutate directories."""
from contextlib import contextmanager
import json
import os
import stat
import sys
from uuid import uuid4

from .sdk import ConnectorError
from .storage import parts


def _directory(parent, name):
    return os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=parent)


def _identity(info):
    return (info.st_dev,info.st_ino)


def _private(info):
    if info.st_uid!=os.geteuid() or info.st_mode & 0o077:
        raise ConnectorError('write_forbidden')


def _metadata(path,info):
    directory=stat.S_ISDIR(info.st_mode)
    if not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1):
        raise ConnectorError('invalid_configuration')
    return dict(path=path,directory=directory,size=info.st_size,mtime=int(info.st_mtime),
                identity=list(map(str,(*_identity(info),info.st_mtime_ns,info.st_ctime_ns))))


def _root(alias):
    if sys.platform not in ('linux','darwin'):
        raise ConnectorError('unsupported_operation')
    try:
        record=json.loads(os.environ['DATAFLOW_FILE_ROOTS'])[alias]
        path=record['path']
        if not path.startswith('/') or path.split('/')[1] in ('sys','proc','dev','System','etc','bin','usr','Library'):
            raise ValueError
        names=path[1:].split('/')
        if len(names)<3 or names[-1].startswith(".") or any(not n or n.casefold() in (".","..",".git",".secrets",".ssh",".aws",".execution",".config",".gnupg") for n in names):
            raise ValueError
        fd=_directory(None,'/')
        try:
            for name in names:
                child=_directory(fd,name)
                os.close(fd)
                fd=child
            info=os.fstat(fd)
            _private(info)
            for blocked in ('.git','.env','.secrets','pyproject.toml','fernet_key','runtime.duckdb'):
                try:os.stat(blocked,dir_fd=fd,follow_symlinks=False)
                except FileNotFoundError:continue
                raise ValueError
            if list(_identity(info))!=record['identity']:
                raise ValueError
            return fd
        except BaseException:
            os.close(fd)
            raise
    except (KeyError,TypeError,OSError,ValueError):
        raise ConnectorError('invalid_configuration') from None


class LocalStorage:
    def __init__(self,config):
        self.fd=_root(config.root)
        self.root_path=json.loads(os.environ["DATAFLOW_FILE_ROOTS"])[config.root]["path"]
        self.device=os.fstat(self.fd).st_dev

    def check(self):
        _private(os.fstat(self.fd))

    @contextmanager
    def directory(self,path='',*,create=False):
        fd=os.dup(self.fd)
        try:
            for name in parts(path,root=True):
                if create:
                    try:os.mkdir(name,0o700,dir_fd=fd)
                    except FileExistsError:pass
                child=_directory(fd,name)
                os.close(fd)
                fd=child
                info=os.fstat(fd)
                _private(info)
                if info.st_dev!=self.device:
                    raise ConnectorError('invalid_configuration')
            yield fd
        except OSError:
            raise ConnectorError('connection_error') from None
        finally:
            os.close(fd)

    def mkdir(self,key):
        with self.directory(key,create=True):pass

    def list(self,path=''):
        result=[]
        with self.directory(path) as fd, os.scandir(fd) as entries:
            for i,item in enumerate(entries):
                if i>=500:raise ConnectorError('resource_limit')
                key=(path+'/' if path else '')+item.name
                try:
                    parts(key)
                    info=os.stat(item.name,dir_fd=fd,follow_symlinks=False)
                    if info.st_dev==self.device:result.append(_metadata(key,info))
                except (ConnectorError,UnicodeError):continue
        return sorted(result,key=lambda item:item['path'])

    def stat(self,path):
        parts(path)
        parent,_,name=path.rpartition('/')
        with self.directory(parent) as fd:
            info=os.stat(name,dir_fd=fd,follow_symlinks=False)
            if info.st_dev!=self.device:raise ConnectorError('invalid_configuration')
            return _metadata(path,info)

    @contextmanager
    def stream(self,key,expected):
        if self.stat(key)!=expected or expected['directory']:
            raise ConnectorError('schema_drift')
        parent,_,name=key.rpartition('/')
        with self.directory(parent) as fd:
            raw=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
            with os.fdopen(raw,'rb') as stream:
                if _metadata(key,os.fstat(raw))!=expected:raise ConnectorError('schema_drift')
                yield stream
                if _metadata(key,os.fstat(raw))!=expected or self.stat(key)!=expected:
                    raise ConnectorError('schema_drift')

    def read_range(self,key,offset,count,expected):
        if not (0<=offset and 0<=count<=8388608 and offset+count<=expected['size']):
            raise ConnectorError('resource_limit')
        with self.stream(key,expected) as stream:
            data=os.pread(stream.fileno(),count,offset)
            if len(data)!=count:raise ConnectorError('schema_drift')
            return data

    def download(self,key,path,*,max_bytes,expected,cancel):
        remaining=expected['size']
        if remaining>max_bytes:raise ConnectorError('resource_limit')
        with self.stream(key,expected) as source,path.open('xb') as target:
            while remaining:
                cancel()
                block=source.read(min(remaining,262144))
                if not block:raise ConnectorError('schema_drift')
                target.write(block)
                remaining-=len(block)

    def put(self,key,path,*,cancel):
        parts(key)
        parent,_,name=key.rpartition('/')
        temp='.dfm-'+uuid4().hex
        cancel()
        with self.directory(parent,create=True) as fd:
            raw=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
            identity=_identity(os.fstat(raw))
            linked=False
            try:
                with os.fdopen(raw,'wb') as target,path.open('rb') as source:
                    while block:=source.read(262144):
                        cancel()
                        target.write(block)
                    target.flush()
                    os.fsync(raw)
                cancel()
                with self.directory(parent) as current:
                    if (_identity(os.fstat(current))!=_identity(os.fstat(fd)) or
                        _identity(os.stat(temp,dir_fd=fd,follow_symlinks=False))!=identity):
                        raise ConnectorError('schema_drift')
                    try:
                        os.link(temp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
                        linked=True
                    except FileExistsError:
                        raise ConnectorError('object_exists') from None
            finally:
                try:
                    if _identity(os.stat(temp,dir_fd=fd,follow_symlinks=False))!=identity:
                        raise OSError
                    os.unlink(temp,dir_fd=fd)
                except OSError:
                    raise ConnectorError('unknown_write_result' if linked else 'cleanup_failed') from None
            try:
                result=self.stat(key)
                if result['identity'][:2]!=list(map(str,identity)):raise OSError
                return result
            except (OSError,ConnectorError):
                raise ConnectorError('unknown_write_result') from None

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd=None

    def __enter__(self):return self
    def __exit__(self,*_):self.close()
