"""Real-process checks for the experimental supervisor; not acceptance."""
import asyncio
import json
import os
import signal

import pytest

from dataflow_manager.security.check_supervisor import SupervisorCleanupFailure, SupervisorUnavailable
from dataflow_manager.security.ready_supervisor import ReadyAdmission, ReadyCheckSupervisor, _spawn_owned


def test_worker_is_one_shot_and_slot_replenishes():
    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=1)
        await supervisor.start()
        try:
            async with supervisor.admit() as admission:
                first = admission._pid
                with pytest.raises(SupervisorUnavailable):
                    supervisor.admit()
                assert json.loads(await admission.run(b"{}")) == {"operation_error": "internal_error"}
            async with asyncio.timeout(3):
                await supervisor._slots[0].ready.wait()
            async with supervisor.admit() as admission:
                assert admission._pid != first
                assert json.loads(await admission.run(b"{}")) == {"operation_error": "internal_error"}
        finally:
            await supervisor.shutdown()
        assert all(slot.process.returncode is not None for slot in supervisor._slots)

    asyncio.run(exercise())


def test_idle_worker_death_revokes_readiness():
    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=1)
        await supervisor.start()
        try:
            pid = supervisor._slots[0].ready_pid
            os.kill(pid, signal.SIGKILL)
            async with asyncio.timeout(3):
                await supervisor._slots[0].reader
            assert not supervisor._healthy
            with pytest.raises(SupervisorUnavailable):
                supervisor.admit()
        finally:
            await supervisor.shutdown()

    asyncio.run(exercise())


def test_launcher_crash_stops_anchored_worker_and_fails_closed():
    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=1)
        await supervisor.start()
        slot = supervisor._slots[0]
        worker_pid = slot.ready_pid
        print(f"owned_launcher={slot.process.pid} owned_anchor={slot.anchor.pid} owned_worker={worker_pid}")
        try:
            os.kill(slot.process.pid, signal.SIGKILL)
            async with asyncio.timeout(4):
                await slot.reader
            assert not supervisor._healthy
            with pytest.raises(SupervisorUnavailable):
                supervisor.admit()
        finally:
            # On systems where an orphan is not reaped promptly, cleanup must
            # fail closed instead of reporting a clean shutdown.
            if slot.recovery_task is not None:
                await slot.recovery_task
            if slot.abort_task is not None and (slot.abort_task.cancelled() or slot.abort_task.exception() is not None):
                with pytest.raises(SupervisorCleanupFailure):
                    await supervisor.shutdown()
            else:
                await supervisor.shutdown()
                assert slot.process.returncode is not None and slot.anchor.returncode is not None
                with pytest.raises(ProcessLookupError):
                    os.kill(worker_pid, 0)

    asyncio.run(exercise())


def test_slow_recovery_is_owned_and_blocks_admission_after_deadline():
    class Input:
        async def drain(self):
            await asyncio.Event().wait()

    class Process:
        stdin = Input()

    class BlockedSlot:
        process = Process()
        pending = None
        abort_task = None

        def write(self, _):
            pass

    async def exercise():
        supervisor = ReadyCheckSupervisor(budget=0.25, cleanup_reserve=0.15)
        supervisor._healthy = True
        abort_started = asyncio.Event()
        abort_release = asyncio.Event()
        abort_finished = asyncio.Event()

        async def blocked_abort(_slot):
            abort_started.set()
            await abort_release.wait()
            abort_finished.set()

        supervisor._abort_slot_impl = blocked_abort
        start = asyncio.get_running_loop().time()
        admission = ReadyAdmission(supervisor, BlockedSlot(), 123, start + 0.25)
        task = asyncio.create_task(admission.run(b"synthetic"))
        await abort_started.wait()
        with pytest.raises(SupervisorCleanupFailure):
            await asyncio.wait_for(task, 0.5)
        assert asyncio.get_running_loop().time() - start < 0.5
        assert not supervisor._healthy
        assert admission._slot.recovery_task is not None
        assert not admission._slot.recovery_task.done()
        with pytest.raises(SupervisorUnavailable):
            supervisor.admit()
        abort_release.set()
        assert await admission._slot.recovery_task is True
        assert abort_started.is_set()
        assert abort_finished.is_set()
        assert not supervisor._healthy and admission._task is None

    asyncio.run(exercise())


def test_shutdown_waits_for_registered_recovery():
    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=1, recovery_budget=2)
        await supervisor.start()
        slot = supervisor._slots[0]
        entered, release = asyncio.Event(), asyncio.Event()
        original = supervisor._abort_slot_impl

        async def delayed(value):
            entered.set()
            await release.wait()
            if value.process.returncode is None:
                value.write({"stop": True})
                await value.process.stdin.drain()
                await value.process.wait()
            await original(value)

        supervisor._abort_slot_impl = delayed
        recovery = supervisor._register_recovery(slot)
        assert supervisor._register_recovery(slot) is recovery
        await entered.wait()
        with pytest.raises(SupervisorUnavailable):
            supervisor.admit()
        shutdown = asyncio.create_task(supervisor.shutdown())
        await asyncio.sleep(0)
        assert not shutdown.done()
        release.set()
        await shutdown
        assert recovery.result() is True
        assert slot.anchor.returncode is not None and slot.process.returncode is not None

    asyncio.run(exercise())


def test_failed_recovery_stays_not_ready_and_shutdown_observes_abort():
    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=1, recovery_budget=0.1)
        await supervisor.start()
        slot = supervisor._slots[0]
        entered, release = asyncio.Event(), asyncio.Event()
        original = supervisor._abort_slot_impl

        async def delayed(value):
            entered.set()
            await release.wait()
            if value.process.returncode is None:
                value.write({"stop": True})
                await value.process.stdin.drain()
                await value.process.wait()
            await original(value)

        supervisor._abort_slot_impl = delayed
        recovery = supervisor._register_recovery(slot)
        await entered.wait()
        assert await recovery is False
        with pytest.raises(SupervisorUnavailable):
            supervisor.admit()
        shutdown = asyncio.create_task(supervisor.shutdown())
        await asyncio.sleep(0)
        assert not shutdown.done()
        assert slot.abort_task.cancelled()
        with pytest.raises(SupervisorCleanupFailure):
            await shutdown
        # The timeout is NOT evidence that owned resources disappeared.
        # Clean up the exact anchored group explicitly for this test.
        if slot.anchor.returncode is None:
            if slot.process.returncode is None:
                slot.write({"stop": True})
                await slot.process.stdin.drain()
                await slot.process.wait()
            await original(slot)

    asyncio.run(exercise())


def test_unused_reservation_registers_recovery_and_respects_deadline():
    from types import SimpleNamespace

    async def exercise():
        supervisor = ReadyCheckSupervisor(recovery_budget=1)
        supervisor._healthy = True
        entered, release = asyncio.Event(), asyncio.Event()
        slot = SimpleNamespace(abort_task=None, recovery_task=None)

        async def delayed(_slot):
            entered.set()
            await release.wait()

        supervisor._abort_slot_impl = delayed
        admission = ReadyAdmission(supervisor, slot, 123, asyncio.get_running_loop().time() + 0.1)
        started = asyncio.get_running_loop().time()
        with pytest.raises(SupervisorCleanupFailure):
            await admission.close()
        assert entered.is_set() and asyncio.get_running_loop().time() - started < 0.5
        assert not supervisor._healthy and not slot.recovery_task.done()
        release.set()
        assert await slot.recovery_task is True

    asyncio.run(exercise())


def test_cancelled_anchor_spawn_reaps_late_process(monkeypatch):
    original = asyncio.create_subprocess_exec
    gate = None
    children = []

    async def delayed(*args, **kwargs):
        await gate.wait()
        child = await original(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", delayed)

    async def exercise():
        nonlocal gate
        gate = asyncio.Event()
        task = asyncio.create_task(_spawn_owned(os.sys.executable, "-c", "import time; time.sleep(30)"))
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        gate.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(children) == 1 and children[0].returncode is not None

    asyncio.run(exercise())


def test_result_after_deadline_is_not_success():
    from types import SimpleNamespace
    class Input:
        async def drain(self):
            pass

    class Process:
        stdin = Input()

    class Slot:
        process = Process()
        anchor = SimpleNamespace(returncode=None)
        pending = None

        def write(self, _):
            _, future = self.pending
            admission.deadline = asyncio.get_running_loop().time() - 1
            future.set_result((0, b'{"status":"success"}'))

    async def exercise():
        nonlocal admission
        supervisor = ReadyCheckSupervisor()
        admission = ReadyAdmission(supervisor, Slot(), 123, asyncio.get_running_loop().time() + 5)
        from dataflow_manager.security.check_supervisor import SupervisorDeadline
        with pytest.raises(SupervisorDeadline):
            await admission.run(b"synthetic")

    admission = None
    asyncio.run(exercise())


def test_result_after_anchor_loss_cannot_be_success():
    from types import SimpleNamespace

    class Input:
        async def drain(self):
            pass

    class Slot:
        process = SimpleNamespace(stdin=Input())
        anchor = SimpleNamespace(returncode=1)
        pending = None

        def write(self, _):
            _, future = self.pending
            future.set_result((0, b'{"status":"success"}'))

    async def exercise():
        supervisor = ReadyCheckSupervisor()
        supervisor._healthy = True
        admission = ReadyAdmission(supervisor, Slot(), 123, asyncio.get_running_loop().time() + 5)
        with pytest.raises(SupervisorCleanupFailure):
            await admission.run(b"synthetic")
        assert not supervisor._healthy

    asyncio.run(exercise())


def test_shutdown_cleans_other_slots_after_one_cleanup_failure():
    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=2)
        await supervisor.start()
        first, second = supervisor._slots
        original_abort = supervisor._abort_slot
        os.kill(first.process.pid, signal.SIGKILL)
        await first.process.wait()

        async def fail_first(slot):
            if slot is first:
                raise SupervisorCleanupFailure()
            await original_abort(slot)

        supervisor._abort_slot = fail_first
        try:
            with pytest.raises(SupervisorCleanupFailure):
                await supervisor.shutdown()
            assert second.process.returncode is not None
            assert second.anchor.returncode is not None
        finally:
            supervisor._abort_slot = original_abort
            if first.anchor.returncode is None:
                await original_abort(first)

    asyncio.run(exercise())


def test_shutdown_continues_after_stop_pipe_breaks():
    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=2)
        await supervisor.start()
        first, second = supervisor._slots

        def broken_write(_value):
            raise BrokenPipeError()

        first.write = broken_write
        with pytest.raises(SupervisorCleanupFailure):
            await supervisor.shutdown()
        assert all(slot.process.returncode is not None and slot.anchor.returncode is not None
                   for slot in (first, second))

    asyncio.run(exercise())


def test_repeated_shutdown_cancellation_waits_for_cleanup():
    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=1)
        await supervisor.start()
        original = supervisor._shutdown_impl
        entered, release = asyncio.Event(), asyncio.Event()

        async def delayed_shutdown():
            entered.set()
            await release.wait()
            await original()

        supervisor._shutdown_impl = delayed_shutdown
        task = asyncio.create_task(supervisor.shutdown())
        await entered.wait()
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert supervisor._slots[0].process.returncode is not None
        assert supervisor._slots[0].anchor.returncode is not None

    asyncio.run(exercise())


def test_lost_anchor_rejects_admission():
    from types import SimpleNamespace

    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=1)
        supervisor._healthy = True
        slot = SimpleNamespace(anchor=SimpleNamespace(returncode=1), abort_task=None, recovery_task=None)
        supervisor._slots = [slot]
        with pytest.raises(SupervisorUnavailable):
            supervisor.admit()
        assert not supervisor._healthy
        assert await slot.recovery_task is False
    asyncio.run(exercise())


def test_admission_after_shutdown_cannot_create_new_recovery():
    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=1)
        await supervisor.start()
        slot = supervisor._slots[0]
        await supervisor.shutdown()
        recovery = slot.recovery_task
        with pytest.raises(SupervisorUnavailable):
            supervisor.admit()
        assert slot.recovery_task is recovery
    asyncio.run(exercise())


def test_cancel_start_after_launcher_created_worker_reaps_group(monkeypatch):
    original = asyncio.create_subprocess_exec
    processes = []
    ready = None
    release = None
    worker_pid = None

    async def delayed(*args, **kwargs):
        nonlocal worker_pid
        process = await original(*args, **kwargs)
        processes.append(process)
        if "dataflow_manager.security.check_launcher" in args:
            value = json.loads(await process.stdout.readline())
            worker_pid = value["ready"]
            ready.set()
            await release.wait()
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", delayed)

    async def exercise():
        nonlocal ready, release
        ready, release = asyncio.Event(), asyncio.Event()
        supervisor = ReadyCheckSupervisor(limit=1)
        task = asyncio.create_task(supervisor.start())
        try:
            async with asyncio.timeout(5):
                await ready.wait()
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                async with asyncio.timeout(5):
                    await task
            assert all(p.returncode is not None for p in processes)
            assert await processes[1].stdout.read() == b""
            with pytest.raises(ProcessLookupError):
                os.kill(worker_pid, 0)
        finally:
            if processes and processes[0].returncode is None:
                try:
                    os.killpg(processes[0].pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            for process in processes:
                if process.returncode is None:
                    process.kill()
                await process.wait()

    asyncio.run(exercise())


def test_stalled_target_deadline_closes_socket_and_reaps_worker():
    from cryptography.fernet import Fernet
    from dataflow_manager.security.check_supervisor import SupervisorDeadline
    from pathlib import Path

    async def exercise():
        observed = asyncio.get_running_loop().create_future()

        async def peer(reader, writer):
            try:
                assert await reader.readexactly(8) == b"\x00\x00\x00\x08\x04\xd2\x16\x2f"
                observed.set_result(await reader.read())
            except Exception as error:
                if not observed.done():
                    observed.set_exception(error)
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(peer, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        # The peer never responds to SSLRequest; the connector only checks
        # that this existing nonempty file is readable before the stall.
        ca = Path(__file__).resolve()
        key = Fernet.generate_key()
        payload = json.dumps({
            "host": "127.0.0.1", "port": port, "database": "postgres",
            "username": "synthetic", "token": Fernet(key).encrypt(b"synthetic").decode(),
            "fernet_key": key.decode(), "ca_file": str(ca),
            "policy": [{"host": "127.0.0.1", "ports": [port], "cidrs": ["127.0.0.1/32"]}],
        }).encode()
        supervisor = ReadyCheckSupervisor(limit=1)
        try:
            await supervisor.start()
            start = asyncio.get_running_loop().time()
            async with supervisor.admit() as admission:
                pid = admission._pid
                with pytest.raises(SupervisorDeadline):
                    await admission.run(payload)
            async with asyncio.timeout_at(start + 5):
                assert await asyncio.shield(observed) == b""
            assert asyncio.get_running_loop().time() - start < 5
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)
        finally:
            await supervisor.shutdown()
            server.close()
            await server.wait_closed()

    asyncio.run(exercise())


def test_stalled_cancel_forces_real_group_cleanup_before_deadline():
    from cryptography.fernet import Fernet
    from pathlib import Path

    async def exercise():
        observed = asyncio.get_running_loop().create_future()

        async def peer(reader, writer):
            try:
                await reader.readexactly(8)
                observed.set_result(await reader.read())
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(peer, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        key = Fernet.generate_key()
        payload = json.dumps({
            "host": "127.0.0.1", "port": port, "database": "postgres",
            "username": "synthetic", "token": Fernet(key).encrypt(b"synthetic").decode(),
            "fernet_key": key.decode(), "ca_file": str(Path(__file__).resolve()),
            "policy": [{"host": "127.0.0.1", "ports": [port], "cidrs": ["127.0.0.1/32"]}],
        }).encode()
        supervisor = ReadyCheckSupervisor(limit=1)
        await supervisor.start()
        slot = supervisor._slots[0]
        original_write = slot.write
        # Only the control message is dropped; launcher and worker remain real.
        def drop_cancel(value):
            if value != {"cancel": True}:
                original_write(value)
        slot.write = drop_cancel
        start = asyncio.get_running_loop().time()
        worker = slot.ready_pid
        try:
            async with supervisor.admit() as admission:
                with pytest.raises(SupervisorCleanupFailure):
                    await admission.run(payload)
            elapsed = asyncio.get_running_loop().time() - start
            assert elapsed < 5
            assert await asyncio.wait_for(observed, 0.1) == b""
            assert slot.abort_task is not None and slot.abort_task.done()
            assert slot.anchor.returncode is not None and slot.process.returncode is not None
            with pytest.raises(ProcessLookupError):
                os.kill(worker, 0)
            with pytest.raises(SupervisorUnavailable):
                supervisor.admit()
        finally:
            await supervisor.shutdown()
            server.close()
            await server.wait_closed()

    asyncio.run(exercise())


def test_cancel_start_during_anchor_spawn_reaps_late_anchor(monkeypatch):
    original = asyncio.create_subprocess_exec
    processes = []
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed(*args, **kwargs):
        process = await original(*args, **kwargs)
        processes.append(process)
        entered.set()
        await release.wait()
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", delayed)

    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=1)
        task = asyncio.create_task(supervisor.start())
        await entered.wait()
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            async with asyncio.timeout(5):
                await task
        assert len(processes) == 1 and processes[0].returncode is not None
        with pytest.raises(SupervisorUnavailable):
            supervisor.admit()

    asyncio.run(exercise())


def test_cancel_start_while_waiting_for_ready_cleans_slots(monkeypatch):
    from dataflow_manager.security.ready_supervisor import Slot
    entered = None
    async def delayed(self):
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(Slot, "_read", delayed)

    async def exercise():
        nonlocal entered
        entered = asyncio.Event()
        supervisor = ReadyCheckSupervisor(limit=1)
        task = asyncio.create_task(supervisor.start())
        await entered.wait()
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            async with asyncio.timeout(5):
                await task
        assert all(s.anchor.returncode is not None and s.process.returncode is not None
                   for s in supervisor._slots)
        with pytest.raises(SupervisorUnavailable):
            supervisor.admit()

    asyncio.run(exercise())


def test_repeated_cancel_does_not_abandon_anchor_after_spawn_failure(monkeypatch):
    original = asyncio.create_subprocess_exec
    anchor = None
    entered, release = asyncio.Event(), asyncio.Event()

    async def fail_launcher(*args, **kwargs):
        nonlocal anchor
        if "dataflow_manager.security.check_launcher" in args:
            raise OSError("synthetic spawn failure")
        anchor = await original(*args, **kwargs)
        wait = anchor.wait

        async def delayed_wait():
            entered.set()
            await release.wait()
            return await wait()

        anchor.wait = delayed_wait
        return anchor

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fail_launcher)

    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=1)
        task = asyncio.create_task(supervisor.start())
        await entered.wait()
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        release.set()
        with pytest.raises(OSError, match="synthetic spawn failure"):
            async with asyncio.timeout(5):
                await task
        assert anchor.returncode is not None

    asyncio.run(exercise())


def test_real_anchor_loss_blocks_admission_and_fails_closed():
    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=1)
        await supervisor.start()
        slot = supervisor._slots[0]
        worker = slot.ready_pid
        slot.anchor.kill()
        await slot.anchor.wait()
        with pytest.raises(SupervisorUnavailable):
            supervisor.admit()
        # Never signal the now-unanchored group: ask the owned launcher to
        # stop and reap its worker through the existing private pipe.
        slot.write({"stop": True})
        await slot.process.stdin.drain()
        async with asyncio.timeout(5):
            await slot.process.wait()
            await slot.reader
        with pytest.raises(SupervisorCleanupFailure):
            await supervisor.shutdown()
        with pytest.raises(ProcessLookupError):
            os.kill(worker, 0)
        assert not supervisor._healthy

    asyncio.run(exercise())


def test_real_anchor_loss_during_admission_rejects_result():
    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=1)
        await supervisor.start()
        slot = supervisor._slots[0]
        admission = supervisor.admit()
        slot.anchor.kill()
        await slot.anchor.wait()
        try:
            async with admission:
                with pytest.raises(SupervisorCleanupFailure):
                    await admission.run(b"{}")
            assert not supervisor._healthy
        finally:
            # Use the launcher's private stop command; group signalling is
            # forbidden because its anchor has already been lost.
            if slot.process.returncode is None:
                slot.write({"stop": True})
                await slot.process.stdin.drain()
                async with asyncio.timeout(5):
                    await slot.process.wait()
            with pytest.raises(SupervisorCleanupFailure):
                await supervisor.shutdown()

    asyncio.run(exercise())


def test_ipc_loss_revokes_admission_and_external_restart_recovers():
    async def exercise():
        supervisor = ReadyCheckSupervisor(limit=1)
        await supervisor.start()
        slot = supervisor._slots[0]
        worker = slot.ready_pid
        assert slot.process.stdin is not None
        slot.process.stdin.close()
        async with asyncio.timeout(5):
            await slot.reader
        assert not supervisor._healthy
        with pytest.raises(SupervisorUnavailable):
            supervisor.admit()
        await supervisor.shutdown()
        assert slot.anchor.returncode is not None and slot.process.returncode is not None
        with pytest.raises(ProcessLookupError):
            os.kill(worker, 0)

        # A new supervisor after confirmed cleanup is the controlled restart;
        # this does not claim recovery after a loss of process ownership.
        replacement = ReadyCheckSupervisor(limit=1)
        await replacement.start()
        try:
            async with replacement.admit() as admission:
                assert json.loads(await admission.run(b"{}")) == {"operation_error": "internal_error"}
        finally:
            await replacement.shutdown()

    asyncio.run(exercise())
