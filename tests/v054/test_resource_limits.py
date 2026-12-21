"""Small owned workers or synthetic fixtures only. No DB server or external storage."""
import asyncio
import os
import signal
import subprocess
import sys
import threading
from types import SimpleNamespace
from uuid import uuid4

import pytest

from dataflow_manager.connectors.api import ConnectorRunner, CollectionError
from dataflow_manager.execution.domain import Limits
from dataflow_manager.execution.runner import ExecutionRunner
from dataflow_manager.security import resource_limits as resources

MIB = 1024**2


@pytest.mark.parametrize('platform,unit', [('darwin', 1), ('linux', 1024), ('unknown', 0)])
def test_peak_is_this_process_only(monkeypatch, platform, unit):
    def usage(who):
        assert who == resources.resource.RUSAGE_SELF
        return SimpleNamespace(ru_maxrss=12345)

    monkeypatch.setattr(resources, 'sys', SimpleNamespace(platform=platform))
    monkeypatch.setattr(resources.resource, 'getrusage', usage)
    assert resources.peak_rss_bytes() == 12345 * unit


@pytest.mark.parametrize('rc,raw', [(1, b'42'), (0, b''), (0, b'-1'), (0, b'not-rss'), (0, b'0')])
def test_bad_rss_probe_fails_closed(monkeypatch, rc, raw):
    monkeypatch.setattr(subprocess, 'run', lambda *args, **kw: SimpleNamespace(returncode=rc, stdout=raw))
    guard = resources.RssGuard(512)
    asyncio.run(guard.sample(SimpleNamespace(pid=123)))
    assert guard.error == 'worker_failed'
    assert guard.sampled_peak_bytes == 0


def test_observed_peak_not_last_value(monkeypatch):
    sizes = iter((1, 512 * MIB, 1, 512 * MIB + 1))
    monkeypatch.setattr(resources, '_rss_bytes', lambda pid: next(sizes))

    async def run():
        guard = resources.RssGuard(512)
        proc = SimpleNamespace(pid=123)
        for _ in range(3):
            await guard.sample(proc)
            assert guard.error is None
        assert guard.sampled_peak_bytes == 512 * MIB
        await guard.sample(proc)
        assert guard.error == 'resource_limit'
    asyncio.run(run())


def own_worker(monkeypatch, body):
    """Replace only the child command, retaining production pipe ownership and cleanup."""
    original = asyncio.create_subprocess_exec
    children = []

    async def spawn(*args, **kwargs):
        code = 'import os, sys, signal, time, resource\n' \
               'signal.alarm(6)\nresource.setrlimit(resource.RLIMIT_CPU, (3, 3))\n' + body
        child = await original(sys.executable, '-IB', '-c', code, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(asyncio, 'create_subprocess_exec', spawn)
    return children


@pytest.mark.parametrize('violation', ['resource_limit', 'worker_failed', None])
def test_monitor_independent_of_active_stdout(monkeypatch, violation):
    children = own_worker(monkeypatch, """
assert 'DFM_TEST_PARENT_ONLY' not in os.environ
sys.stdin.buffer.read(65537)
print('{"result":{"data":"', end='', flush=True)
for _ in range(100):
    print('x', end='', flush=True)
    time.sleep(.01)
print('"}}', flush=True)
""")
    monkeypatch.setenv('DFM_TEST_PARENT_ONLY', 'synthetic')
    calls = []

    def probe(pid):
        assert pid == children[0].pid
        calls.append(threading.get_ident())
        if violation == 'worker_failed':
            raise subprocess.TimeoutExpired('ps', 2)
        return (513 if violation else 32) * MIB

    monkeypatch.setattr(resources, '_rss_bytes', probe)

    async def run():
        runner = ConnectorRunner(budget=5, cleanup_timeout=1)
        if violation:
            with pytest.raises(CollectionError) as err:
                await runner.run('synthetic', {})
            assert err.value.code == violation
            assert children[0].returncode == -signal.SIGKILL
        else:
            assert await runner.run('synthetic', {}) == {'data': 'x' * 100}
            assert runner.last_sampled_peak_bytes == 32 * MIB
            assert children[0].returncode == 0
        await runner.shutdown()
        assert calls and threading.get_ident() not in calls
        assert not runner.active and not runner.reapers and not runner.tasks
        assert not (asyncio.all_tasks() - {asyncio.current_task()})
    asyncio.run(run())


def payload():
    limits = Limits.parse({'disk_mb': 8, 'deadline_seconds': 10})
    return dict(run_id=str(uuid4()), mode='prepare', readiness={}, sources={}, fernet_key=None,
                policy=[], ca_file=None, service_guard=None,
                specification={'definition': {'nodes': []}, 'physical_plan': {'limits': limits.json()}})


async def approve(event):
    return True


def test_real_prepare_peak_never_enters_api_or_competes_for_reap(tmp_path, monkeypatch):
    def forbidden(*args):
        pytest.fail('competing wait4')

    monkeypatch.setattr(os, 'wait4', forbidden)
    monkeypatch.setattr(resources, '_rss_bytes', lambda pid: MIB)
    runner = ExecutionRunner(tmp_path)
    result = asyncio.run(runner.run(payload(), approve))
    assert result['state'] == 'READY'
    assert result['cleanup_confirmed'] and not list(tmp_path.iterdir())
    assert runner.worker_peak_bytes > 0
    assert 'peak_rss_bytes' not in result and result['metrics'] == {}


def test_unknown_kill_never_inferred_as_oom(tmp_path, monkeypatch):
    children = own_worker(monkeypatch, """
sys.stdin.buffer.readline()
os.kill(os.getpid(), signal.SIGKILL)
""")
    monkeypatch.setattr(resources, '_rss_bytes', lambda pid: MIB)
    runner = ExecutionRunner(tmp_path)
    result = asyncio.run(runner.run(payload(), approve))
    assert result['state'] == 'FAILED' and result['error_code'] == 'worker_failed'
    assert children[0].returncode == -signal.SIGKILL
    assert result['cleanup_confirmed'] and not list(tmp_path.iterdir())
    assert runner.worker_peak_bytes is None


def test_observed_excess_prevents_ready_even_if_worker_ignores_cancel(tmp_path, monkeypatch):
    children = own_worker(monkeypatch, """
import json
sys.stdin.buffer.readline()
print(json.dumps({'type':'boot', 'pid':os.getpid()}), flush=True)
assert json.loads(sys.stdin.buffer.readline())['command']=='cancel'
print(json.dumps({'type':'done','state':'READY'}),flush=True)
""")
    monkeypatch.setattr(resources, '_rss_bytes', lambda pid: 1537 * MIB)
    runner = ExecutionRunner(tmp_path)
    result = asyncio.run(runner.run(payload(), approve))
    assert result['state'] == 'FAILED' and result['error_code'] == 'memory_limit'
    assert runner.sampled_peak_bytes == 1537 * MIB
    assert children[0].returncode == 0 and result['cleanup_confirmed']


def test_cleanup_failure_prevents_ready_and_preserves_owned_directory(tmp_path, monkeypatch):
    from dataflow_manager.execution import runner as module

    def failed(path):
        assert path.parent == tmp_path
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(module.shutil, 'rmtree', failed)
        patch.setattr(resources, '_rss_bytes', lambda pid: MIB)
        runner = ExecutionRunner(tmp_path)
        result = asyncio.run(runner.run(payload(), approve))
        assert result['state'] == 'FAILED' and result['error_code'] == 'cleanup_failed'
        assert not result['cleanup_confirmed']
    retained, = tmp_path.iterdir()
    assert (retained / 'owner.json').exists()


def test_late_cancel_denies_new_checkpoint_but_acknowledges_published_effect(tmp_path, monkeypatch):
    children = own_worker(monkeypatch, """
import json
sys.stdin.buffer.readline()
print(json.dumps({'type':'boot', 'pid':os.getpid()}), flush=True)
for kind, expected in [('checkpoint', 'deny'), ('outcome','ack')]:
    print(json.dumps({'type':kind, 'node_id':'n'}), flush=True)
    if kind=='checkpoint':assert json.loads(sys.stdin.buffer.readline())['command']=='cancel'
    assert json.loads(sys.stdin.buffer.readline())['command']==expected
print(json.dumps({'type':'done','state':'SUCCEEDED','outcomes':[{'state':'PUBLISHED'}]}),flush=True)
""")
    monkeypatch.setattr(resources, '_rss_bytes', lambda pid: MIB)
    runner = ExecutionRunner(tmp_path)

    async def persist(event):
        if event['type'] == 'checkpoint':
            await runner.cancel('memory_limit')
        return True

    result = asyncio.run(runner.run(dict(payload(), mode='execute'), persist))
    assert result['error_code'] == 'memory_limit' and result['outcomes'] == [{'state': 'PUBLISHED'}]
    assert children[0].returncode == 0 and result['cleanup_confirmed']


@pytest.mark.parametrize('already_published', [False, True])
def test_pre_target_peak_guard_preserves_prior_publication(tmp_path, monkeypatch, already_published):
    from dataflow_manager.execution import runtime
    from dataflow_manager.connectors import runtime as adapters
    limits = Limits.parse({'memory_mb': 32, 'rss_mb': 128})
    targets = [dict(node_id=node, binding={'format_version': 2, 'source_id': 'local'},
                    mapping_node='mapping', mode='create') for node in ('first', 'second')]
    plan = dict(limits=limits.json(), targets=targets, source_ids=[], stages=[],
                schemas={'mapping': [{'name': 'id', 'id': 'id', 'data_type': 'bigint'}]})
    spec = dict(physical_plan=plan, definition={'nodes': []})
    db = SimpleNamespace()
    db.execute = lambda *args: db
    db.cursor = lambda: db
    db.fetchmany = lambda count: []
    db.close = lambda: None
    monkeypatch.setattr(runtime, 'connection_store', lambda *args: db)
    monkeypatch.setattr(adapters, 'inspect', lambda *args, **kw: None)
    applied = []

    def publish(source, target, db, plan, payload, control, outcome):
        applied.append(target['node_id'])
        outcome.update(state='PUBLISHED', effects={'created_objects': ['own/first.csv']})

    monkeypatch.setattr(adapters, 'load', publish)
    monkeypatch.setattr(runtime, 'peak_rss_bytes', lambda: MIB if already_published and not applied else 129 * MIB)
    ctl = SimpleNamespace(directory=tmp_path, check=lambda: None, send=lambda event: None,
                          cancelled=threading.Event())
    result = runtime.execute(dict(specification=spec, sources={'local': {}}), ctl)
    assert result['error_code'] == 'memory_limit'
    assert result['state'] == ('PARTIAL' if already_published else 'FAILED')
    assert result['outcomes'][1]['state'] == 'NOT_STARTED'
    assert applied == (['first'] if already_published else [])
    if already_published:
        assert result['outcomes'][0]['effects']['created_objects'] == ['own/first.csv']


def test_execution_reaps_with_paused_stdout(tmp_path, monkeypatch):
    children = own_worker(monkeypatch, """
import json
sys.stdin.buffer.readline()
print(json.dumps({'type':'boot', 'pid':os.getpid()}), flush=True)
sys.stdout.buffer.write(b'x' * 524288)
""")
    monkeypatch.setattr(resources, '_rss_bytes', lambda pid: MIB)

    async def fail(event):
        if event['type'] != 'boot':
            return True
        async with asyncio.timeout(2):
            while not children[0].stdout._paused:
                await asyncio.sleep(.01)
        assert children[0].stdout._paused
        raise ValueError

    result = asyncio.run(ExecutionRunner(tmp_path).run(payload(), fail))
    assert result['state'] == 'FAILED' and result['cleanup_confirmed']
    assert children[0].returncode is not None and not list(tmp_path.iterdir())


@pytest.mark.parametrize('count,size,allowed', [
    (1, 64*MIB, True), (1, 64*MIB+1, False), (8, 64*MIB, True),
    (9, 64*MIB, False), (250, 1, True), (251, 1, False)])
def test_inventory_without_payload(count, size, allowed):
    from dataflow_manager.connectors.file_dataset import describe
    from dataflow_manager.connectors.sdk import ConnectorError
    spec = dict(version=1, options={}, files=[f'{i}.csv' for i in range(count)],
                pattern=None, manifest_key=None, partition_columns=[], partition_filters={})
    storage = SimpleNamespace(stat=lambda k: dict(path=k, size=size))
    if allowed:
        assert len(describe(storage, 'local_fs', '0.csv', spec, 'csv')[0]) == count
    else:
        with pytest.raises(ConnectorError):
            describe(storage, 'local_fs', '0.csv', spec, 'csv')
