"""Worker-owned cancellation and commit permission; no application persistence."""
import json
import os
from pathlib import Path
import queue
import shutil
import threading
import time

from .domain import ExecutionError,ERRORS


class Control:
    def __init__(self,limits,directory,send,read_command=None):
        self.limits=limits;self.directory=Path(directory);self.send=send
        self.cancelled=threading.Event();self.closed=threading.Event();self.commands=queue.Queue()
        self.deadline=time.monotonic()+limits.deadline_seconds;self.error=None
        self.connections=[];self.duck=None;self.committing=False;self._lock=threading.Lock()
        if read_command is not None:
            threading.Thread(target=self._reader,args=(read_command,),daemon=True).start()
        threading.Thread(target=self._watch,daemon=True).start()

    def register(self,connection):
        with self._lock:self.connections.append(connection)

    def _reader(self,read):
        try:
            while not self.closed.is_set():
                value=read()
                if value is None:break
                if value.get('command')=='cancel':self.cancelled.set()
                elif value.get('command') in ('commit','ack','deny'):self.commands.put(value)
                else:break
        except Exception:pass
        self.cancelled.set()

    def _watch(self):
        interrupted=False
        while not self.closed.wait(.1):
            if time.monotonic()>=self.deadline:self.error='timeout';self.cancelled.set()
            if self.cancelled.is_set() and not interrupted and not self.committing:
                interrupted=True
                with self._lock:connections=tuple(self.connections)
                for connection in connections:
                    try:connection.cancel_safe(timeout=1)
                    except Exception:pass
                if self.duck is not None:
                    try:self.duck.interrupt()
                    except Exception:pass

    def check(self):
        if self.cancelled.is_set() or time.monotonic()>=self.deadline:
            raise ExecutionError(self.error or ('timeout' if time.monotonic()>=self.deadline else 'cancelled'))
        size=0
        try:
            for root,dirs,files in os.walk(self.directory,followlinks=False):
                for name in files:
                    path=Path(root)/name
                    if path.is_symlink():raise ExecutionError('cleanup_failed')
                    try:size+=path.stat().st_size
                    except FileNotFoundError:pass
            if size>self.limits.disk_mb*1024**2:raise ExecutionError('disk_limit')
            if shutil.disk_usage(self.directory).free<16*1024**2:raise ExecutionError('disk_limit')
        except OSError:raise ExecutionError('disk_limit') from None

    def permission(self,kind,node_id,**details):
        self.send({'type':kind,'node_id':node_id,**details})
        end=min(self.deadline,time.monotonic()+30)
        while time.monotonic()<end:
            if kind=='commit_intent':self.check()
            try:command=self.commands.get(timeout=.1)
            except queue.Empty:continue
            if command.get('node_id')!=node_id:raise ExecutionError('execution_failed')
            if command['command']=='deny':raise ExecutionError('cancelled')
            expected='commit' if kind=='commit_intent' else 'ack'
            if command['command']!=expected:raise ExecutionError('execution_failed')
            if kind=='commit_intent':
                # This is the documented point after which cancellation cannot
                # promise to prevent COMMIT. The durable owner already agreed.
                self.check();self.committing=True
            return
        raise ExecutionError('timeout')

    def close(self):
        self.closed.set()
        with self._lock:connections=tuple(self.connections);self.connections.clear()
        for connection in connections:
            try:connection.close()
            except Exception:pass
        if self.duck is not None:
            self.duck.close();self.duck=None
