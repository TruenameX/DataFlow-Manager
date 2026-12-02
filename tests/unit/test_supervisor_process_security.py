"""Local process security checks for the production supervisor.

The process arguments/environment are inspected in memory only and are never
printed. This does not prove isolation from privileged or same-user processes.
"""
import asyncio
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import signal
import logging
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from dataflow_manager.security.check_supervisor import SupervisorError
from dataflow_manager.security.ready_supervisor import ReadyCheckSupervisor


def _ps(pid):
    result = subprocess.run(['/bin/ps', 'eww', '-p', str(pid)], capture_output=True, timeout=5)
    assert result.returncode == 0
    return result.stdout


def test_supervisor_children_do_not_inherit_sensitive_environment_or_arguments():
    marker = 'dfm_process_control_' + uuid4().hex
    async def exercise():
        env = {'PATH': os.defpath, 'PYTHONUTF8': '1', 'DFM_SYNTHETIC_SECURITY_MARKER': marker}
        control = await asyncio.create_subprocess_exec(sys.executable, '-c', 'import time; time.sleep(20)',
            env=env, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        old = os.environ.get('DFM_SYNTHETIC_SECURITY_MARKER')
        os.environ['DFM_SYNTHETIC_SECURITY_MARKER'] = marker
        supervisor = ReadyCheckSupervisor(limit=1)
        try:
            assert marker.encode() in _ps(control.pid), 'process-environment detector positive control failed'
            await supervisor.start()
            slot = supervisor._slots[0]
            worker = slot.ready_pid
            assert worker is not None
            for pid in (slot.anchor.pid, slot.process.pid, worker):
                assert marker.encode() not in _ps(pid)
            async with supervisor.admit() as admission:
                result = json.loads(await admission.run(b'{}'))
                assert result == {'operation_error': 'internal_error'}
            async with asyncio.timeout(3):
                await slot.ready.wait()
            assert slot.ready_pid != worker
        finally:
            if old is None:
                os.environ.pop('DFM_SYNTHETIC_SECURITY_MARKER', None)
            else:
                os.environ['DFM_SYNTHETIC_SECURITY_MARKER'] = old
            try:
                await supervisor.shutdown()
            finally:
                if control.returncode is None:
                    control.kill()
                await control.wait()
    asyncio.run(exercise())


def test_active_worker_crash_does_not_leak_payload(caplog, capsys):
    async def exercise():
        connected, eof = asyncio.Event(), asyncio.Event()

        async def peer(reader, writer):
            try:
                assert await reader.readexactly(8) == b'\x00\x00\x00\x08\x04\xd2\x16\x2f'
                connected.set()
                assert await reader.read() == b''
                eof.set()
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(peer, '127.0.0.1', 0)
        supervisor = ReadyCheckSupervisor(limit=1)
        marker = 'dfm_crash_' + uuid4().hex
        key = Fernet.generate_key()
        token = Fernet(key).encrypt(marker.encode())
        port = server.sockets[0].getsockname()[1]
        payload = json.dumps({'host': '127.0.0.1', 'port': port, 'database': 'synthetic',
            'username': 'synthetic', 'token': token.decode(), 'fernet_key': key.decode(),
            'ca_file': str(Path(__file__).resolve()),
            'policy': [{'host': '127.0.0.1', 'ports': [port], 'cidrs': ['127.0.0.1/32']}]}).encode()
        caplog.set_level(logging.WARNING)
        logging.getLogger('dfm-crash-positive-control').warning('%s', marker)
        assert marker in caplog.text
        caplog.clear()
        try:
            await supervisor.start()
            async with supervisor.admit() as admission:
                worker = admission._pid
                task = asyncio.create_task(admission.run(payload))
                await asyncio.wait_for(connected.wait(), 2)
                os.kill(worker, signal.SIGKILL)  # exact READY worker owned by admission
                with pytest.raises(SupervisorError) as failure:
                    await task
                assert marker not in str(failure.value)
            await asyncio.wait_for(eof.wait(), 3)
            with pytest.raises(ProcessLookupError):
                os.kill(worker, 0)
        finally:
            try:
                await supervisor.shutdown()
            finally:
                server.close()
                await server.wait_closed()
        captured = capsys.readouterr()
        diagnostics = (captured.out + captured.err + caplog.text).encode()
        assert all(value not in diagnostics for value in (marker.encode(), key, token))

    asyncio.run(exercise())


def test_active_payload_stays_out_of_child_arguments_and_environment():
    async def exercise():
        reached, finished = asyncio.Event(), asyncio.Event()

        async def peer(reader, writer):
            try:
                assert await reader.readexactly(8) == b'\x00\x00\x00\x08\x04\xd2\x16\x2f'
                reached.set()
                await reader.read()
            finally:
                writer.close()
                await writer.wait_closed()
                finished.set()

        server = await asyncio.start_server(peer, '127.0.0.1', 0)
        supervisor = ReadyCheckSupervisor(limit=1)
        marker = 'dfm_payload_' + uuid4().hex
        key = Fernet.generate_key()
        token = Fernet(key).encrypt(marker.encode())
        port = server.sockets[0].getsockname()[1]
        payload = json.dumps({'host': '127.0.0.1', 'port': port, 'database': 'synthetic',
            'username': 'synthetic', 'token': token.decode(), 'fernet_key': key.decode(),
            'ca_file': str(Path(__file__).resolve()),
            'policy': [{'host': '127.0.0.1', 'ports': [port], 'cidrs': ['127.0.0.1/32']}]}).encode()
        # A separate process provides a positive control for the ps detector.
        env = {'PATH': os.defpath, 'PYTHONUTF8': '1', 'DFM_SYNTHETIC_SECURITY_MARKER': marker}
        control = await asyncio.create_subprocess_exec(sys.executable, '-c', 'import time; time.sleep(20)',
            env=env, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        try:
            assert marker.encode() in _ps(control.pid)
            await supervisor.start()
            slot = supervisor._slots[0]
            for stream in (slot.process.stdin, slot.process.stdout):
                pipe = stream._transport.get_extra_info('pipe')
                assert pipe is not None and stat.S_ISFIFO(os.fstat(pipe.fileno()).st_mode)
                assert not os.get_inheritable(pipe.fileno())
            admission = supervisor.admit()
            async with admission:
                task = asyncio.create_task(admission.run(payload))
                await asyncio.wait_for(reached.wait(), 2)
                for pid in (slot.anchor.pid, slot.process.pid, admission._pid):
                    observed = _ps(pid)
                    assert all(secret not in observed for secret in (marker.encode(), key, token))
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await asyncio.wait_for(finished.wait(), 3)
        finally:
            try:
                await supervisor.shutdown()
            finally:
                if control.returncode is None:
                    control.kill()
                await control.wait()
                server.close()
                await server.wait_closed()
    asyncio.run(exercise())
