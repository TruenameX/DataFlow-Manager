"""Synchronous checkpoints for the single-writer, isolated Gateway.

The supervisor owns the bounded directory and opens a private byte stream to
the guest. No guest-selected paths, Docker socket or network listener.
"""
import hashlib
import os

MAX_SNAPSHOT=16*1024**2


def persist(directory,data):
    if not 0<len(data)<=MAX_SNAPSHOT:
        raise ValueError('snapshot_size')
    if (directory.resolve()!=directory or directory.stat().st_uid!=os.getuid()
            or directory.stat().st_mode & 0o077):
        raise PermissionError
    tmp=directory/'next'
    with tmp.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(directory/'registry')
    fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
    return hashlib.sha256(data).digest()


class Checkpoint:
    def __init__(self,db,reader,writer):
        self.db=db
        self.reader=reader
        self.writer=writer
        self.last=None
        self.failed=False

    def sync(self):
        if self.failed or self.db.in_transaction:
            raise RuntimeError('registry_unavailable')
        self.failed=True
        data=self.db.serialize()
        if not 0<len(data)<=MAX_SNAPSHOT:
            raise ValueError('snapshot_size')
        digest=hashlib.sha256(data).digest()
        if digest!=self.last:
            self.writer.write(len(data).to_bytes(4,'big')+data)
            self.writer.flush()
            if self.reader.read(32)!=digest:
                raise RuntimeError('registry_unconfirmed')
            self.last=digest
        self.failed=False
