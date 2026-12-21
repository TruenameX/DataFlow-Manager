"""Bounded one-shot subprocess runner, separate from no-SQL checks."""
import asyncio
from dataflow_manager.connectors.storage import worker_environment
import json
import signal
import sys

from dataflow_manager.metadata.catalog import MAX_BYTES
from dataflow_manager.security import owned_workspace
from dataflow_manager.security.resource_limits import RssGuard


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
    rss_limit_mb = None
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
        self.guards = {}
        self.last_sampled_peak_bytes = 0

    async def read_output(self,process):
        return await process.stdout.read(65536)

    async def run(self, source_id, payload):
        if self.closing or source_id in self.active or len(self.active)>=self.limit:
            raise CollectionError('collection_busy')
        self.active.add(source_id)
        task = asyncio.current_task()
        self.tasks.add(task)
        process = None
        spawn = workspace = monitor = guard = None
        try:
            async with asyncio.timeout(self.budget-self.cleanup_timeout):
                options = {}
                env = worker_environment()
                if (self.rss_limit_mb and payload.get('source', {}).get('connector_id')
                        in ('local_fs', 'hdfs', 'sftp', 's3')
                        and payload.get('operation') in ('metadata', 'preview', 'sheets')):
                    try:
                        await asyncio.to_thread(owned_workspace.recover)
                        # Complete acquisition even when cancelled. Cleanup must
                        # never lose the only reference to a newly locked lease.
                        creation = asyncio.create_task(asyncio.to_thread(owned_workspace.Workspace))
                        workspace, cancelled = await finish(creation)
                        if cancelled:
                            raise asyncio.CancelledError
                        options = workspace.options(env)
                    except Exception:
                        self.closing = True
                        raise CollectionError('cleanup_failed') from None
                # Shield spawn so cancellation cannot orphan a just-created child.
                spawn = asyncio.create_task(asyncio.create_subprocess_exec(
                    sys.executable, '-B', '-m', self.worker_module,
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL, close_fds=True,
                    env=env, limit=65536, **options,
                ))
                process = await asyncio.shield(spawn)
                if self.rss_limit_mb:
                    guard = self.guards[source_id] = RssGuard(self.rss_limit_mb)
                    monitor = asyncio.create_task(guard.watch(process))
                from dataflow_manager.connectors.worker import bounded_json
                try:
                    data = bounded_json(payload, 65536, separators=None)
                except ValueError:
                    raise CollectionError('result_limit') from None
                del payload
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
                if guard and guard.error:
                    raise CollectionError(guard.error)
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
            async def reap():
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
                    # A paused asyncio pipe can prevent wait() from resolving
                    # after a kill. Discard buffered data without accumulating it.
                    if isinstance(child.stdout, asyncio.StreamReader):
                        while await child.stdout.read(65536):
                            pass
                    await finish(asyncio.create_task(child.wait()))
            async def cleanup():
                if monitor is not None:
                    monitor.cancel()
                    await asyncio.gather(monitor, return_exceptions=True)
                    self.last_sampled_peak_bytes = guard.sampled_peak_bytes
                    self.guards.pop(source_id, None)
                try:
                    await reap()
                    if workspace is not None:
                        await asyncio.to_thread(workspace.close)
                except Exception:
                    raise CollectionError('cleanup_failed') from None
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
