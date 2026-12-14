"""Bounded one-shot subprocess runner, separate from no-SQL checks."""
import asyncio
from dataflow_manager.connectors.storage import worker_environment
import json
import os
import signal
import sys

from dataflow_manager.metadata.catalog import MAX_BYTES


class CollectionError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


async def finish(task):
    """Reap/observe a non-reversible action despite repeated caller cancellation."""
    cancelled = False
    while True:
        try:
            result = await asyncio.shield(task)
            return result, cancelled
        except asyncio.CancelledError:
            if task.done():
                # The child task itself was cancelled, rather than its awaiter.
                return task.result(), True
            cancelled = True


class MetadataRunner:
    worker_module = 'dataflow_manager.metadata.worker'
    def __init__(self, *, budget=60, limit=2, cleanup_timeout=2):
        if not 0 < cleanup_timeout < budget or not 1 <= limit <= 2:
            raise ValueError('invalid_metadata_limits')
        self.budget = budget
        self.cleanup_timeout = cleanup_timeout
        self.limit = limit
        self.active = set()
        self.tasks = set()
        self.reapers = set()
        self.closing = False

    async def read_output(self,process):
        return await process.stdout.read(65536)

    async def run(self, source_id, payload):
        if self.closing or source_id in self.active or len(self.active)>=self.limit:
            raise CollectionError('collection_busy')
        self.active.add(source_id)
        task = asyncio.current_task()
        self.tasks.add(task)
        process = None
        spawn = None
        try:
            async with asyncio.timeout(self.budget-self.cleanup_timeout):
                # Shield spawn so cancellation cannot orphan a just-created child.
                spawn = asyncio.create_task(asyncio.create_subprocess_exec(
                    sys.executable, '-B', '-m', self.worker_module,
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL, close_fds=True,
                    env=worker_environment(), limit=65536,
                ))
                process = await asyncio.shield(spawn)
                data = json.dumps(payload, ensure_ascii=True).encode()
                del payload
                if len(data)>65536:
                    raise CollectionError('result_limit')
                process.stdin.write(data)
                await process.stdin.drain()
                process.stdin.close()
                del data
                chunks = []
                size = 0
                while True:
                    chunk = await self.read_output(process)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size>MAX_BYTES+1024:
                        raise CollectionError('result_limit')
                    chunks.append(chunk)
                code = await process.wait()
                if code == -signal.SIGALRM:
                    raise CollectionError('timeout')
                if code != 0:
                    raise CollectionError('worker_failed')
                value = json.loads(b''.join(chunks))
                if set(value)=={'error'}:
                    allowed = {'network_policy_denied','dns_error','timeout','tls_error',
                               'authentication_error','connection_error','unknown_error',
                               'scope_unavailable','unsupported_version','result_limit',
                               'insufficient_privilege','operation_unavailable','internal_error'}
                    allowed=allowed|set(getattr(self,'additional_errors',()))
                    raise CollectionError(value['error'] if value['error'] in allowed else 'internal_error')
                if set(value)!={'result'} or type(value['result']) is not dict:
                    raise CollectionError('worker_failed')
                return value['result']
        except TimeoutError:
            raise CollectionError('timeout') from None
        except (ValueError, OSError):
            raise CollectionError('worker_failed') from None
        finally:
            async def cleanup():
                child = process
                if child is None and spawn is not None:
                    try:
                        child, _ = await finish(spawn)
                    except Exception:
                        # A failed spawn produced no child to reap. Do not
                        # quarantine all future collections for an OS error.
                        return
                if child is not None:
                    if child.returncode is None:
                        try:
                            child.kill()
                        except ProcessLookupError:
                            pass
                    await finish(asyncio.create_task(child.wait()))
            cleanup_task = asyncio.create_task(cleanup())
            self.reapers.add(cleanup_task)
            def reaped(completed):
                self.reapers.discard(completed)
                if not completed.cancelled() and completed.exception() is None:
                    self.active.discard(source_id)
                else:
                    self.closing = True
            cleanup_task.add_done_callback(reaped)
            try:
                waiter = asyncio.create_task(asyncio.wait((cleanup_task,),timeout=self.cleanup_timeout))
                (done, _), cancelled = await finish(waiter)
                if not done:
                    self.closing = True
                    raise CollectionError('cleanup_failed')
                # Observe errors from the actual reaper, not just its waiter.
                cleanup_task.result()
                if cancelled:
                    raise asyncio.CancelledError
            finally:
                if cleanup_task.done() and not cleanup_task.cancelled() and cleanup_task.exception() is None:
                    self.active.discard(source_id)
                else:
                    # A failed reap quarantines this runner, never reuses a slot.
                    self.closing = True
                self.tasks.discard(task)

    async def shutdown(self):
        self.closing = True
        tasks = tuple(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self.reapers:
            _, pending = await asyncio.wait(tuple(self.reapers),timeout=self.cleanup_timeout)
            if pending:
                raise CollectionError('cleanup_failed')
