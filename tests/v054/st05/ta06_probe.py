"""One-session diagnostics only. Observe without altering return values or worker code."""
if not __debug__:
    raise RuntimeError('Assertions required for ST05')
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from uuid import uuid4

base = Path.cwd()
assert __debug__ and base == Path('/private/tmp/dfm-st05-fa11ceb01bc8')
assert json.loads((base/'.owner').read_bytes()) == [os.getuid(), base.stat().st_dev, base.stat().st_ino, 'fa11ceb01bc8']
os.umask(0o077)
sys.path.insert(0, str(base/'tests/v054'))
from dataflow_manager.execution import runner
from dataflow_manager.security import resource_limits as resource
import migration

started = time.monotonic_ns()
observations = []


def emit(event, **details):
    observations.append(dict(ms=round((time.monotonic_ns()-started)/1e6, 3), event=event, **details))


class TracePs:
    DEVNULL = subprocess.DEVNULL

    @staticmethod
    def run(args, **kw):
        start = time.monotonic_ns()
        try:
            ret = subprocess.run(args, **kw)
        except Exception as exc:
            emit('ps_exception', error=type(exc).__name__)
            raise
        rss = ret.stdout.strip()
        emit('ps', status=ret.returncode, rss_kib=int(rss) if rss.isdigit() else None,
             elapsed_ms=round((time.monotonic_ns()-start)/1e6, 3))
        return ret


sample = resource.RssGuard.sample
usage = runner.usage
run = runner.ExecutionRunner.run
cancel = runner.ExecutionRunner.cancel


async def observed_sample(self, process):
    await sample(self, process)
    if self.error:
        emit('monitor_error', code=self.error, child_status=process.returncode)


def observed_usage(directory):
    try:
        return usage(directory)
    except Exception as exc:
        emit('usage_exception', error=type(exc).__name__)
        raise


async def observed_cancel(self, reason='cancelled'):
    emit('cancel', reason=reason, child_status=self.process.returncode)
    return await cancel(self, reason)


async def observed_run(self, payload, callback):
    emit('start', phase=payload['mode'])
    async def trace(event):
        emit('ipc', kind=event['type'])
        if event['type']=='spawned':
            transport = self.process
            original_wait = transport.wait
            async def observed_wait():
                rc = await original_wait()
                emit('wait', status=rc)
                return rc
            transport.wait = observed_wait
        return await callback(event)
    result = await run(self, payload, trace)
    emit('result', state=result['state'], code=result.get('error_code'),
         peak=self.worker_peak_bytes, cleanup=result['cleanup_confirmed'])
    return result


resource.subprocess = TracePs
resource.RssGuard.sample = observed_sample
runner.usage = observed_usage
runner.ExecutionRunner.run = observed_run
runner.ExecutionRunner.cancel = observed_cancel


async def probe():
    stand = migration.Stand('1f3a4777f364')
    record = json.loads((base/'registry.json').read_bytes())['items'][stand.state['container']]
    assert record['role']=='pg-fault' and not record['removed'] and record['uid']==stand.state['run_id']
    assert stand.port == record['port'] == 51798
    stand.database = 'diag_' + uuid4().hex[:16]
    with stand.connect('postgres') as db:
        db.execute('CREATE DATABASE '+stand.database+' OWNER app054')
    h = migration.Harness(stand)
    emit('fixture', database=stand.database, run=h.uid)
    try:
        with migration.minio() as s3:
            result = await migration.verify(h, s3)
        emit('migration', status=result['status'])
    finally:
        if h.controller:
            await h.controller.shutdown()
        h.engine.dispose()


if __name__ == '__main__':
    try:
        asyncio.run(probe())
    except Exception as exc:
        emit('error', kind=type(exc).__name__, stack=[(Path(x.filename).name, x.lineno)
                                                    for x in traceback.extract_tb(exc.__traceback__)])
        sys.exit(1)
    finally:
        print(json.dumps(observations))
