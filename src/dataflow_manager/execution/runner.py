"""One owned subprocess, bounded safe IPC, resource checks and confirmed cleanup."""
import asyncio
from dataflow_manager.connectors.storage import worker_environment
from dataflow_manager.connectors.worker import bounded_json
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import time
from uuid import uuid4

from .domain import Limits,ExecutionError,ERRORS
from dataflow_manager.metadata.runner import finish
from dataflow_manager.security.resource_limits import RssGuard


def private_root(raw):
    root=Path(raw).absolute()
    if root.is_symlink():raise ExecutionError('cleanup_failed')
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if root.stat().st_uid!=os.getuid() or root.stat().st_mode&0o077:raise ExecutionError('cleanup_failed')
    return root


def owned_worker(pid,run_id,nonce):
    """Never signal an arbitrary reused PID. Recovery remains fail-closed."""
    import subprocess
    if type(pid) is not int or pid<=1:return False
    result=subprocess.run(['/bin/ps','-p',str(pid),'-o','args='],capture_output=True,timeout=2)
    if result.returncode:return False
    expected=f'-m dataflow_manager.execution.worker --run {run_id} --nonce {nonce}'
    return expected in result.stdout.decode('utf-8','replace') and os.getpgid(pid)==pid


def usage(directory):
    total=0
    for parent,dirs,files in os.walk(directory,followlinks=False):
        for name in files:
            path=Path(parent)/name
            if path.is_symlink():raise ExecutionError('cleanup_failed')
            try:total+=path.stat().st_size
            except FileNotFoundError:pass
    return total


class ExecutionRunner:
    def __init__(self,root):
        self.root=private_root(root);self.process=None;self.run_id=None;self.reason=None;self.cancel_at=None;self.cleanup_confirmed=True
        self.sampled_peak_bytes=0
        self.worker_peak_bytes=None

    async def command(self,value):
        process=self.process
        if process is not None and process.returncode is None and process.stdin is not None:
            try:
                process.stdin.write(json.dumps(value).encode()+b'\n')
                # Cancellation is sent once. A stalled reader must not hold
                # the watchdog in drain() past the forced-stop grace period.
                if value['command']!='cancel':await process.stdin.drain()
            except (OSError,ConnectionError):pass

    async def cancel(self,reason='cancelled'):
        if self.reason is None:
            self.reason=reason;self.cancel_at=time.monotonic()
            await self.command({'command':'cancel'})

    async def run(self,payload,callback):
        if self.process is not None:raise ExecutionError('execution_busy')
        limits=Limits.parse(payload['specification']['physical_plan']['limits'])
        nonce=str(uuid4());run_id=payload['run_id'];directory=self.root/nonce
        if shutil.disk_usage(self.root).free<(limits.disk_mb+128)*1024**2:raise ExecutionError('disk_limit')
        directory.mkdir(mode=0o700)
        self.cleanup_confirmed=False
        payload['worker_nonce']=nonce
        process=spawn=monitor=None;done=None;self.reason=None;self.cancel_at=None;self.run_id=run_id
        cleanup=False;booted=False
        guard=RssGuard(limits.rss_mb)
        self.sampled_peak_bytes=0
        self.worker_peak_bytes=None
        async def watch():
            start=time.monotonic();budget=min(60,limits.deadline_seconds) if payload['mode']=='prepare' else limits.deadline_seconds
            wall_end=time.time()+budget
            while process.returncode is None:
                await asyncio.sleep(.25)
                if process.returncode is not None:return
                if time.monotonic()-start>=budget or time.time()>=wall_end:await self.cancel('timeout')
                if self.cancel_at is not None:
                    if time.monotonic()-self.cancel_at>3:
                        try:os.killpg(process.pid,signal.SIGKILL)
                        except ProcessLookupError:pass
                        return
                    continue
                await guard.sample(process)
                self.sampled_peak_bytes=guard.sampled_peak_bytes
                if guard.error is not None:
                    await self.cancel('memory_limit' if guard.error=='resource_limit' else 'cleanup_failed')
                    continue
                try:
                    async with asyncio.timeout(2):
                        if await asyncio.to_thread(usage,directory)>limits.disk_mb*1024**2:await self.cancel('disk_limit')
                except Exception:
                    await self.cancel('cleanup_failed')
        try:
            await callback({'type':'spawning','nonce':nonce})
            spawn=asyncio.create_task(asyncio.create_subprocess_exec(sys.executable,'-B','-m','dataflow_manager.execution.worker',
                '--run',run_id,'--nonce',nonce,stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,close_fds=True,start_new_session=True,cwd=directory,
                env={**worker_environment(),**({'TMPDIR':str(directory)} if 'distributed' in payload['specification'] else {})},limit=65536))
            process=await asyncio.shield(spawn);self.process=process
            await callback({'type':'spawned','pid':process.pid,'nonce':nonce})
            try:
                data=await asyncio.to_thread(bounded_json,payload,8*1024**2-1,allow_nan=False)
            except ValueError:
                raise ExecutionError('unsupported_profile') from None
            wall_deadline=time.time()+limits.deadline_seconds
            mono_deadline=time.monotonic()+limits.deadline_seconds
            monitor=asyncio.create_task(watch())
            data+=b'\n'
            process.stdin.write(data);await process.stdin.drain();del data
            allowed={'boot','stage','metrics','target','commit_intent','outcome','checkpoint','validated','distributed','done'}
            lines=0
            while True:
                raw=await process.stdout.readline()
                if not raw:break
                lines+=1
                if len(raw)>65536 or lines>20000:raise ExecutionError('worker_failed')
                value=json.loads(raw)
                if type(value) is not dict or value.get('type') not in allowed:raise ExecutionError('worker_failed')
                kind=value['type']
                if kind=='boot':
                    if booted or value!={'type':'boot','pid':process.pid}:raise ExecutionError('worker_failed')
                    booted=True
                elif not booted:raise ExecutionError('worker_failed')
                if kind=='done':
                    if done is not None or not isinstance(value.get('state'),str):raise ExecutionError('worker_failed')
                    if 'peak_rss_bytes' in value:
                        peak=value.pop('peak_rss_bytes')
                        if type(peak) is not int or not 0<peak<2**63:raise ExecutionError('worker_failed')
                        self.worker_peak_bytes=peak
                    done=value
                else:
                    answer=await callback(value)
                    if kind in ('commit_intent','checkpoint','distributed') and (
                            time.time()>=wall_deadline or time.monotonic()>=mono_deadline):
                        await self.cancel('timeout')
                    if kind=='commit_intent':await self.command({'command':'commit' if answer and self.reason is None else 'deny','node_id':value['node_id']})
                    elif kind in ('outcome','checkpoint','distributed'):
                        # Acknowledge already persisted effects even on a late
                        # cancellation, but never authorize the next operation.
                        ack=answer and (kind=='outcome' or self.reason is None)
                        await self.command({'command':'ack' if ack else 'deny','node_id':value['node_id']})
            code=await process.wait()
            if code!=0 or done is None:
                done={'type':'done','state':'FAILED','error_code':self.reason or 'worker_failed','metrics':{},'outcomes':[]}
            if self.reason is not None:done['error_code']=self.reason
        except asyncio.CancelledError:
            await self.cancel('cancelled');raise
        except (ExecutionError,ValueError,OSError) as error:
            done={'type':'done','state':'FAILED','error_code':error.code if isinstance(error,ExecutionError) else 'worker_failed','metrics':{},'outcomes':[]}
        finally:
            async def close_owned():
                nonlocal process,cleanup
                if monitor is not None:
                    monitor.cancel();await asyncio.gather(monitor,return_exceptions=True)
                if process is None and spawn is not None:
                    try:process=await spawn
                    except Exception:pass
                if process is not None:
                    if process.returncode is None:
                        try:os.killpg(process.pid,signal.SIGKILL)
                        except ProcessLookupError:pass
                    # Resume a paused pipe after a callback fails. Waiting
                    # first can deadlock the asyncio subprocess transport.
                    if isinstance(getattr(process, 'stdout', None), asyncio.StreamReader):
                        while await process.stdout.read(65536):
                            pass
                    await process.wait()
                    if process.stdin is not None:process.stdin.close()
                try:
                    if directory.parent==self.root and not directory.is_symlink():
                        await asyncio.to_thread(shutil.rmtree,directory);cleanup=not directory.exists()
                except OSError:cleanup=False
                self.process=None;self.run_id=None
                self.cleanup_confirmed=cleanup
            _,cancelled=await finish(asyncio.create_task(close_owned()))
            if cancelled:raise asyncio.CancelledError
        if done is None:raise ExecutionError('worker_failed')
        if done['state']=='READY' and (not cleanup or self.reason is not None):
            done={'type':'done','state':'FAILED','error_code':self.reason or 'cleanup_failed','metrics':{},'outcomes':[]}
        done['cleanup_confirmed']=cleanup
        return done
