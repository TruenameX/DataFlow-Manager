"""Small storage contract. Paths here are relative names, never URLs."""
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from .formats import REGISTRY
from .sdk import ConnectorError

STORES = frozenset(('local_fs','sftp','hdfs','s3'))
FORMATS = frozenset(REGISTRY)
MAX_FILES = 250
MAX_FILE = 64 * 1024**2
MAX_TOTAL = 512 * 1024**2


@dataclass(frozen=True)
class StorageCapabilities:
    list_files: bool = False
    list_directories: bool = False
    read_file: bool = False
    range_read: bool = False
    write_file: bool = False
    create_directory: bool = False
    create_without_overwrite: bool = False
    atomic_rename: bool = False
    atomic_publication: bool = False
    multipart_upload: bool = False
    partition_discovery: bool = False
    file_versioning: bool = False
    manifest_publication: bool = False
    cancellation: bool = False
    cleanup: bool = False


def capabilities(backend, *, readable, confirmed=False, granted=False, conditional=False, versioned=False):
    if backend not in STORES or not readable:
        return StorageCapabilities()
    local = backend != 's3'
    write = confirmed and granted and (local or conditional)
    return StorageCapabilities(list_files=True,list_directories=True,read_file=True,
        range_read=True,write_file=write,create_directory=local and write,
        create_without_overwrite=write,multipart_upload=not local and write,
        file_versioning=backend=='s3' and versioned,partition_discovery=True,manifest_publication=write,cancellation=True,cleanup=write)


class Storage(Protocol):
    def check(self): ...
    def list(self, path: str = '') -> list[dict]: ...
    def stat(self, path: str) -> dict: ...
    def download(self, key: str, path: Path, *, max_bytes: int, expected: dict, cancel): ...
    def put(self, key: str, path: Path, *, cancel): ...
    def close(self): ...


def parts(path, *, root=False):
    if root and path == '':
        return ()
    if not isinstance(path,str) or not path or len(path.encode())>1024:
        raise ConnectorError('invalid_configuration')
    names=path.split('/')
    if len(names)>16:
        raise ConnectorError('resource_limit')
    for name in names:
        if (not name or name.startswith(('.', '~')) or len(name.encode())>255
            or name.casefold() in {'credentials','credentials.json','id_rsa','id_ed25519','authorized_keys'}
            or name.casefold().endswith(('.pem','.key','.p12','.env','.kdbx'))
            or any(c in ':\\' or ord(c)<32 or ord(c)==127 or '\u202a'<=c<='\u202e' for c in name)):
            raise ConnectorError('invalid_configuration')
    return names


def worker_environment():
    """Pass only explicit storage registrations. Exclude overlapping private paths."""
    import os
    import json
    env={'PATH':os.defpath,'PYTHONUTF8':'1'}
    if 'DATAFLOW_REMOTE_PROFILES' in os.environ:
        env['DATAFLOW_REMOTE_PROFILES']=os.environ['DATAFLOW_REMOTE_PROFILES']
    if 'DATAFLOW_FILE_ROOTS' not in os.environ:return env
    try:
        protected=[Path(os.environ.get('DATAFLOW_EXECUTION_ROOT','.execution')).resolve()]
        protected.extend(Path(os.environ[key]).resolve() for key in (
            'DATAFLOW_FERNET_KEY_FILE','DFM_DB_PASSWORD_FILE','DATAFLOW_SOURCE_CA','DATAFLOW_NETWORK_POLICY')
            if os.environ.get(key))
        allowed={}
        for alias,record in json.loads(os.environ['DATAFLOW_FILE_ROOTS']).items():
            path=Path(record['path']).resolve(strict=True)
            if any(path.is_relative_to(p) or p.is_relative_to(path) for p in protected):continue
            allowed[alias]={'path':record['path'],'identity':record['identity']}
        env['DATAFLOW_FILE_ROOTS']=json.dumps(allowed)
    except (AttributeError,TypeError,ValueError,KeyError,OSError,RuntimeError):
        pass  # no local registry for malformed server configuration
    return env
