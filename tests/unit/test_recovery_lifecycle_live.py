"""Production supervisor recovery against a real owned worker and local socket.

The injected delay is in cleanup scheduling only; the launcher, one-shot
worker, IPC, and stalled PostgreSQL SSL peer are real. This is not HTTP E2E.
"""
import asyncio
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile

import pytest
from cryptography.fernet import Fernet

from dataflow_manager.security.check_supervisor import SupervisorCleanupFailure, SupervisorUnavailable
from dataflow_manager.security.ready_supervisor import ReadyCheckSupervisor


def _payload(port):
    key = Fernet.generate_key()
    return json.dumps({"host": "127.0.0.1", "port": port, "database": "synthetic",
        "username": "synthetic", "token": Fernet(key).encrypt(b"synthetic").decode(),
        "fernet_key": key.decode(), "ca_file": str(Path(__file__).resolve()),
        "policy": [{"host": "127.0.0.1", "ports": [port], "cidrs": ["127.0.0.1/32"]}]}).encode()


@pytest.mark.parametrize("fail_recovery", [False, True], ids=["slow_cleanup", "recovery_budget_exhausted"])
def test_owned_recovery_and_external_restart(fail_recovery):
    async def exercise():
        loop = asyncio.get_running_loop()
        connected, eof, release, abort_started = (asyncio.Event() for _ in range(4))
        observations = {}

        async def peer(reader, writer):
            try:
                assert await reader.readexactly(8) == b"\x00\x00\x00\x08\x04\xd2\x16\x2f"
                connected.set()
                assert await reader.read() == b""
                observations["socket_eof"] = loop.time()
                eof.set()
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(peer, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        supervisor = ReadyCheckSupervisor(limit=1, budget=5, cleanup_reserve=3,
                                          recovery_budget=10)
        await supervisor.start()
        slot = supervisor._slots[0]
        worker, launcher, anchor = slot.ready_pid, slot.process.pid, slot.anchor.pid
        original_write, original_abort = slot.write, supervisor._abort_slot_impl
        original_register = supervisor._register_recovery

        def observed_register(value):
            task = original_register(value)
            assert not supervisor._healthy
            observations.setdefault("not_ready", loop.time())
            return task

        supervisor._register_recovery = observed_register

        def drop_cancel(message):
            if message != {"cancel": True}:
                original_write(message)

        async def delayed_abort(value):
            observations["recovery_start"] = loop.time()
            abort_started.set()
            await release.wait()
            await original_abort(value)
            observations["cleanup"] = loop.time()

        slot.write, supervisor._abort_slot_impl = drop_cancel, delayed_abort
        admission = supervisor.admit()
        started = loop.time()
        try:
            async with admission:
                check = asyncio.create_task(admission.run(_payload(port)))
                await asyncio.wait_for(connected.wait(), 2)
                await asyncio.wait_for(abort_started.wait(), 4)
                with pytest.raises(SupervisorCleanupFailure):
                    await check
            response = loop.time()
            assert response - started < 5
            assert not supervisor._healthy
            with pytest.raises(SupervisorUnavailable):
                supervisor.admit()
            assert slot.recovery_task is not None
            assert supervisor._register_recovery(slot) is slot.recovery_task
            await asyncio.wait_for(eof.wait(), 2)
            with pytest.raises(ProcessLookupError):
                os.kill(worker, 0)
            if fail_recovery:
                assert await asyncio.wait_for(slot.recovery_task, 11) is False
                assert slot.abort_task.cancelled()
                # Recovery timed out: no claim of cleanup. The still-live
                # anchor makes this exact group safe for external cleanup.
                assert slot.anchor.returncode is None
                with pytest.raises(SupervisorUnavailable):
                    supervisor.admit()
                with pytest.raises(SupervisorCleanupFailure):
                    await supervisor.shutdown()
                await original_abort(slot)
                observations["cleanup"] = loop.time()
            else:
                assert not slot.recovery_task.done()
                shutdown = asyncio.create_task(supervisor.shutdown())
                await asyncio.sleep(0)
                assert not shutdown.done()
                release.set()
                assert await asyncio.wait_for(slot.recovery_task, 2) is True
                await asyncio.wait_for(shutdown, 2)
            assert slot.process.returncode is not None and slot.anchor.returncode is not None
            assert slot.process.stdin.is_closing()
            assert slot.reader.done()
            restarted = ReadyCheckSupervisor(limit=1)
            await restarted.start()
            try:
                async with restarted.admit() as fresh:
                    assert fresh._pid != worker
                    result = json.loads(await fresh.run(b"{}"))
                    assert result == {"operation_error": "internal_error"}
            finally:
                await restarted.shutdown()
            print(f"case={'failed' if fail_recovery else 'slow'} worker={worker} launcher={launcher} anchor={anchor} "
                  f"response={response-started:.3f}s not_ready={observations['not_ready']-started:.3f}s "
                  f"recovery={observations['cleanup']-observations['recovery_start']:.3f}s "
                  f"socket_eof={observations['socket_eof']-started:.3f}s cleanup={observations['cleanup']-started:.3f}s")
        finally:
            release.set()
            if slot.anchor.returncode is None:
                if slot.process.returncode is None:
                    original_write({"stop": True})
                    await slot.process.stdin.drain()
                    await slot.process.wait()
                await original_abort(slot)
            server.close()
            await server.wait_closed()

    asyncio.run(exercise())


def test_production_worker_instrumented_dns_hang(monkeypatch):
    """Inject a nonreturning getaddrinfo at the production worker boundary.

    The resolver call is instrumented, not a claim about a particular OS DNS
    server. The unmodified launcher and worker code perform the real check.
    """
    original_spawn = asyncio.create_subprocess_exec
    test_root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="dns_hang_", dir=test_root) as temporary:
        root = Path(temporary)
        reached = root / "resolver_entered"
        (root / "sitecustomize.py").write_text(
            "import socket, threading\n"
            "_original = socket.getaddrinfo\n"
            "def _controlled(host, *args, **kwargs):\n"
            "    if host == 'blocked-dns.test':\n"
            f"        open({str(reached)!r}, 'w').write('entered')\n"
            "        threading.Event().wait()\n"
            "    return _original(host, *args, **kwargs)\n"
            "socket.getaddrinfo = _controlled\n"
        )
        wrapper = root / "python_wrapper"
        wrapper.write_text("#!/bin/sh\nexport PYTHONPATH=" + shlex.quote(str(root)) +
                           "\nexec " + shlex.quote(sys.executable) + " \"$@\"\n")
        wrapper.chmod(0o700)
        bootstrap = root / "launcher.py"
        bootstrap.write_text("import runpy, sys\n"
                             f"sys.executable = {str(wrapper)!r}\n"
                             "runpy.run_module('dataflow_manager.security.check_launcher', run_name='__main__')\n")

        async def instrumented_spawn(*args, **kwargs):
            if "dataflow_manager.security.check_launcher" in args:
                args = (sys.executable, "-B", str(bootstrap))
            return await original_spawn(*args, **kwargs)

        monkeypatch.setattr(asyncio, "create_subprocess_exec", instrumented_spawn)

        async def exercise():
            from dataflow_manager.security.check_supervisor import SupervisorDeadline
            supervisor = ReadyCheckSupervisor(limit=1)
            await supervisor.start()
            slot = supervisor._slots[0]
            worker = slot.ready_pid
            key = Fernet.generate_key()
            payload = json.dumps({"host": "blocked-dns.test", "port": 5432, "database": "synthetic",
                "username": "synthetic", "token": Fernet(key).encrypt(b"synthetic").decode(),
                "fernet_key": key.decode(), "ca_file": str(Path(__file__).resolve()),
                "policy": [{"host": "blocked-dns.test", "ports": [5432], "cidrs": ["127.0.0.1/32"]}]}).encode()
            started = asyncio.get_running_loop().time()
            try:
                async with supervisor.admit() as admission:
                    task = asyncio.create_task(admission.run(payload))
                    async with asyncio.timeout(1.5):
                        while not reached.exists():
                            await asyncio.sleep(0.01)
                    with pytest.raises(SupervisorDeadline):
                        await task
                elapsed = asyncio.get_running_loop().time() - started
                assert elapsed < 5
                with pytest.raises(ProcessLookupError):
                    os.kill(worker, 0)
                assert slot.pending is None
                print(f"instrumented_dns_hang worker={worker} launcher={slot.process.pid} "
                      f"anchor={slot.anchor.pid} response={elapsed:.3f}s worker_reaped=yes ipc_result_consumed=yes")
            finally:
                await supervisor.shutdown()

        asyncio.run(exercise())
