"""RS01/02: isolated production worker, process loss, identity and denial cases."""
import asyncio
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet

from dataflow_manager.connectors.api import ConnectorRunner, CollectionError
from dataflow_manager.connectors.worker import bounded_json
from dataflow_manager.security import owned_workspace as owned


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    base = tmp_path.resolve()
    monkeypatch.setattr(tempfile, 'tempdir', str(base))
    source = base / 'source'
    source.mkdir(mode=0o700)
    path = source / 'data.csv'
    path.write_bytes(b'id\n1\n2\n3')
    path.chmod(0o600)
    info = source.stat()
    monkeypatch.setenv('DATAFLOW_FILE_ROOTS', json.dumps(
        {'demo': {'path': str(source), 'identity': [info.st_dev, info.st_ino]}}))
    monkeypatch.setenv('DATAFLOW_EXECUTION_ROOT', str(base / 'execution'))
    yield path
    assert path.read_bytes() == b'id\n1\n2\n3'


def request_data(operation='metadata'):
    key = Fernet.generate_key()
    return dict(source=dict(id=str(uuid4()), connector_id='local_fs', connector_config_version=1,
                            configuration=dict(root='demo'), token=Fernet(key).encrypt(b'{}').decode()),
                policy=[], ca_file=None, fernet_key=key.decode(), operation=operation,
                parameters=dict(name='data.csv', format='csv', sample_data_read=True))


def test_json_output_budget():
    data = {'value': ['ü', '\n', '"', None]}
    expected = json.dumps(data, separators=(',', ':')).encode()
    assert bounded_json(data, len(expected)) == expected
    with pytest.raises(ValueError):
        bounded_json(data, len(expected)-1)
    with pytest.raises(ValueError):
        bounded_json(['x'*1024, object()], 100)  # stops before visiting second element


@pytest.mark.parametrize('operation', ['metadata', 'preview', 'sheets', 'bad_input'])
def test_real_connector_normal_or_error(isolated, operation):
    payload = request_data(operation if operation != 'bad_input' else 'metadata')
    if operation == 'sheets':
        import pyarrow as pa
        from dataflow_manager.connectors.formats import write_batch
        write_batch(isolated.with_suffix('.xlsx'), pa.record_batch({'id':[1, 2]}), 'xlsx')
        payload['parameters'].update(name='data.xlsx', format='xlsx')
    elif operation == 'bad_input':
        payload['parameters']['name'] = 'missing.csv'
    runner = ConnectorRunner()
    if operation == 'bad_input':
        with pytest.raises(CollectionError):
            asyncio.run(runner.run('test', payload))
    else:
        result = asyncio.run(runner.run('test', payload))
        if operation=='preview':
            assert result['rows']==[{'id':'1'},{'id':'2'},{'id':'3'}]
        elif operation=='metadata':
            assert len(result['objects']) == 1
        else:
            assert result['sheets']
    assert not runner.active and not runner.reapers and not runner.guards
    assert not list(owned._root().iterdir())


@pytest.mark.parametrize('failure', ['kill','cancel','timeout','spawn','ipc'])
def test_exp11_parent_cleanup(isolated, monkeypatch, failure):
    """Stop only a child owned by this test, after the real adapter stages the copy."""
    async def scenario():
        runner = ConnectorRunner(budget=4 if failure=='timeout' else 12, cleanup_timeout=1)
        original = asyncio.create_subprocess_exec
        processes = []
        async def capture(*args, **kwargs):
            if failure == 'spawn':
                raise OSError('synthetic')
            if failure == 'ipc':
                args = (sys.executable, '-IB', '-c', 'import sys;sys.stdin.buffer.read();print("invalid")')
            proc = await original(*args, **kwargs)
            processes.append(proc)
            return proc
        monkeypatch.setattr(asyncio, 'create_subprocess_exec', capture)
        task = asyncio.create_task(runner.run('test', request_data()))
        try:
            if failure not in ('spawn','ipc'):
                async with asyncio.timeout(3):
                    while not task.done():
                        files = list(owned._root().glob('op-*/stage'))
                        if files and files[0].read_bytes()==isolated.read_bytes():
                            child = processes[0]
                            child.send_signal(signal.SIGSTOP)
                            assert files[0].parent.stat().st_mode & 0o777 == 0o700
                            assert owned.recover() is True and files[0].exists()
                            if failure=='kill':
                                child.kill()
                            elif failure=='cancel':
                                task.cancel()
                            break
                        await asyncio.sleep(.001)
                    else:
                        pytest.fail('worker completed before controlled interruption')
            if failure=='cancel':
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                with pytest.raises(CollectionError) as err:
                    await task
                assert err.value.code == ('timeout' if failure=='timeout' else 'worker_failed')
            assert all(proc.returncode is not None for proc in processes)
            assert not list(owned._root().iterdir())
            assert not runner.closing and not runner.active and not runner.guards
        finally:
            await runner.shutdown()
    asyncio.run(scenario())


def test_exp10_lease_survives_parent_and_restart(isolated):
    # Simulate loss of the owner via real SIGKILL. A second process holding
    # the inherited lease must exclude restart cleanup until it exits.
    base = isolated.parent.parent
    program = """
from dataflow_manager.security.owned_workspace import Workspace
import os,sys,signal
w=Workspace()
(w.path/'stage').write_bytes(b'id\\n1\\n2\\n3')
(w.path/'stage').chmod(0o600)
print(str(w.path),flush=True)
signal.pause()
"""
    env={'PATH':os.defpath,'TMPDIR':str(base)}
    with subprocess.Popen([sys.executable,'-IB','-c',program], env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True) as proc:
        try:
            import select
            assert select.select([proc.stdout],[],[],5)[0]
            line=proc.stdout.readline().strip()
            assert line and Path(line).parent==owned._root()
            folder=Path(line)
            assert owned.recover() and (folder/'stage').read_bytes()==isolated.read_bytes()
        finally:
            proc.kill()
            proc.wait(timeout=3)
    from dataflow_manager.main import _recover_metadata
    app=SimpleNamespace(state=SimpleNamespace(_dfm_connector_runner=None))
    assert not asyncio.run(_recover_metadata(app))
    assert app.state._dfm_connector_runner is None
    assert not folder.exists()
    assert not owned.recover()


def test_inherited_lease_blocks_recovery(isolated):
    w=owned.Workspace()
    env={'PATH':os.defpath}
    with subprocess.Popen([sys.executable,'-IB','-c','import sys;sys.stdin.read()'],
                          stdin=subprocess.PIPE,env=env,**w.options(env)) as process:
        os.close(w.fd)
        try:
            assert owned.recover() and w.path.exists()
        finally:
            process.stdin.close()
            process.wait(timeout=3)
    assert not owned.recover() and not w.path.exists()


@pytest.mark.parametrize('attack', ['marker','directory','file','symlink','hardlink','foreign','permissions'])
def test_refuse_uncertain_cleanup(isolated, attack):
    w=owned.Workspace()
    p=w.path
    if attack=='marker':
        (p/'.owner').write_bytes(b'unknown')
    elif attack=='directory':
        p.rename(w.root/'original')
        p.mkdir(mode=0o700)
        (p/'.owner').write_bytes((w.root/'original'/'.owner').read_bytes())
    elif attack=='file':
        (p/'foreign').touch()
    elif attack=='symlink':
        (p/'stage').symlink_to(isolated)
    elif attack=='hardlink':
        os.link(isolated,p/'stage')
    elif attack=='foreign':
        (p/'.owner').unlink()
    else:
        p.chmod(0o755)
    with pytest.raises(OSError):
        w.close()
    with pytest.raises(OSError):
        owned.recover()
    assert p.exists()


def test_overlap_and_failed_cleanup_quarantine(isolated,monkeypatch):
    monkeypatch.setenv('DATAFLOW_EXECUTION_ROOT',str(isolated.parent.parent))
    runner=ConnectorRunner()
    with pytest.raises(CollectionError,match='cleanup_failed'):
        asyncio.run(runner.run('test',request_data()))
    assert runner.closing
    assert not any(isolated.parent.parent.glob('dfm-metadata-*'))
    with pytest.raises(CollectionError,match='collection_busy'):
        asyncio.run(runner.run('test',request_data()))


def test_paused_stdout_cancellation_reaps_before_cleanup(isolated, monkeypatch):
    async def scenario():
        runner = ConnectorRunner()
        original = asyncio.create_subprocess_exec
        started = asyncio.Event()
        async def spawn(*args, **kwargs):
            script = """import signal,sys
signal.alarm(6)
sys.stdin.buffer.read()
sys.stdout.buffer.write(b'x'*524288)
sys.stdout.buffer.flush()
"""
            return await original(sys.executable, '-IB', '-c', script, **kwargs)
        async def pause(child):
            # Leave more than two high-water marks in the StreamReader.
            await child.stdout.readexactly(1)
            await asyncio.sleep(.1)
            started.set()
            await asyncio.Event().wait()
        monkeypatch.setattr(asyncio, 'create_subprocess_exec', spawn)
        monkeypatch.setattr(runner, 'read_output', pause)
        task = asyncio.create_task(runner.run('test', request_data()))
        try:
            await asyncio.wait_for(started.wait(), 3)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert not runner.active and not runner.reapers and not runner.closing
            assert not list(owned._root().iterdir())
        finally:
            await runner.shutdown()
    asyncio.run(scenario())


def test_unexpected_staged_file_is_preserved(isolated, monkeypatch):
    from dataflow_manager.connectors import file_dataset
    from dataflow_manager.connectors.sdk import ConnectorError
    monkeypatch.setattr(file_dataset, 'operation_path', lambda: isolated.parent)
    preexisting = isolated.parent / 'stage'
    preexisting.write_bytes(b'foreign')
    with pytest.raises(ConnectorError, match='cleanup_failed'):
        with file_dataset.staged(None, 'local_fs', {}, directory=isolated.parent, cancel=lambda:None):
            pytest.fail('must not reach decoder')
    assert preexisting.read_bytes() == b'foreign'
