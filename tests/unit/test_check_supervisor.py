import asyncio
import os
import time

import pytest

from dataflow_manager.security.check_supervisor import (
    CheckSupervisor,
    SupervisorCleanupFailure,
    SupervisorDeadline,
    SupervisorFailure,
    SupervisorUnavailable,
)


class FakeInput:
    def __init__(self):
        self.writes = []
        self.closed = False

    def write(self, value):
        self.writes.append(value)

    async def drain(self):
        pass

    def close(self):
        self.closed = True


class FakeOutput:
    def __init__(self, value=b'{"status":"success"}', *, hang=False):
        self.value = value
        self.hang = hang

    async def read(self, size):
        if self.hang:
            await asyncio.Event().wait()
        value, self.value = self.value[:size], self.value[size:]
        return value


class FakeProcess:
    def __init__(self, value=b'{"status":"success"}', *, hang=False):
        self.stdin = FakeInput()
        self.stdout = FakeOutput(value, hang=hang)
        self.returncode = None
        self.terminated = 0
        self.killed = 0

    async def wait(self):
        self.returncode = self.returncode if self.returncode is not None else 0
        return self.returncode

    def terminate(self):
        self.terminated += 1
        self.returncode = -15

    def kill(self):
        self.killed += 1
        self.returncode = -9


def run(coro):
    return asyncio.run(coro)


def test_private_ipc_clean_environment_and_success(monkeypatch):
    process = FakeProcess()
    calls = []

    async def spawn(*args, **kwargs):
        calls.append((args, kwargs))
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setenv("PGHOST", "attacker")
    monkeypatch.setenv("DATAFLOW_FERNET_KEY", "sensitive-key")

    async def exercise():
        supervisor = CheckSupervisor()
        async with supervisor.admit() as admission:
            assert await admission.run(b'synthetic-password') == b'{"status":"success"}'
        assert not supervisor._admissions

    run(exercise())
    args, kwargs = calls[0]
    assert not any("synthetic-password" in item for item in args)
    assert kwargs["env"] == {"PATH": os.defpath, "PYTHONUTF8": "1"}
    assert process.stdin.writes == [b'synthetic-password']
    assert process.stdin.closed


def test_saturation_and_shutdown_fail_closed():
    async def exercise():
        supervisor = CheckSupervisor()
        slots = [supervisor.admit() for _ in range(4)]
        with pytest.raises(SupervisorUnavailable):
            supervisor.admit()
        await supervisor.shutdown()
        assert all(slot._closed for slot in slots)
        with pytest.raises(SupervisorUnavailable):
            supervisor.admit()

    run(exercise())


def test_deadline_terminates_and_reaps(monkeypatch):
    process = FakeProcess(hang=True)

    async def spawn(*_args, **_kwargs):
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        supervisor = CheckSupervisor(budget=0.2, cleanup_reserve=0.1)
        async with supervisor.admit() as admission:
            with pytest.raises(SupervisorDeadline):
                await admission.run(b"secret")
        assert process.terminated == 1 and process.returncode is not None

    run(exercise())


def test_expired_before_spawn_does_not_cancel_owner_on_shutdown():
    async def exercise():
        supervisor = CheckSupervisor()
        admission = supervisor.admit()
        admission.deadline = asyncio.get_running_loop().time() - 1
        ready = asyncio.Event()
        release = asyncio.Event()

        async def owner():
            with pytest.raises(SupervisorDeadline):
                await admission.run(b"synthetic")
            ready.set()
            await release.wait()

        task = asyncio.create_task(owner())
        await ready.wait()
        await supervisor.shutdown()
        release.set()
        await task
        assert not supervisor._admissions

    run(exercise())


def test_cancel_terminates_and_reaps(monkeypatch):
    process = FakeProcess(hang=True)
    ready = asyncio.Event()

    async def spawn(*_args, **_kwargs):
        ready.set()
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        supervisor = CheckSupervisor()
        admission = supervisor.admit()
        task = asyncio.create_task(admission.run(b"secret"))
        await ready.wait()
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await admission.close()
        assert process.terminated == 1 and process.returncode is not None

    run(exercise())


def test_output_bounded_and_errors_never_include_payload(monkeypatch):
    process = FakeProcess(value=b"x" * 4097)

    async def spawn(*_args, **_kwargs):
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        supervisor = CheckSupervisor()
        async with supervisor.admit() as admission:
            with pytest.raises(SupervisorFailure) as raised:
                await admission.run(b"sensitive-secret")
        assert "sensitive-secret" not in str(raised.value)
        assert process.terminated == 1

    run(exercise())


def test_real_child_is_stopped_and_reaped_on_deadline(monkeypatch):
    original_spawn = asyncio.create_subprocess_exec
    children = []

    async def spawn(*_args, **kwargs):
        process = await original_spawn(
            os.sys.executable, "-B", "-c",
            "import sys,time; sys.stdin.buffer.read(); time.sleep(30)", **kwargs
        )
        children.append(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        supervisor = CheckSupervisor(budget=0.8, cleanup_reserve=0.4)
        started = asyncio.get_running_loop().time()
        async with supervisor.admit() as admission:
            with pytest.raises(SupervisorDeadline):
                await admission.run(b"synthetic")
        assert asyncio.get_running_loop().time() - started < 0.8
        assert len(children) == 1 and children[0].returncode is not None

    run(exercise())


def test_shutdown_cancels_owner_and_releases_slot(monkeypatch):
    process = FakeProcess(hang=True)
    ready = asyncio.Event()

    async def spawn(*_args, **_kwargs):
        ready.set()
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        supervisor = CheckSupervisor()
        admission = supervisor.admit()
        task = asyncio.create_task(admission.run(b"secret"))
        await ready.wait()
        await asyncio.sleep(0)
        await supervisor.shutdown()
        assert task.cancelled() and process.returncode is not None
        assert not supervisor._admissions

    run(exercise())


def test_repeated_cancel_during_late_spawn_never_orphans_child(monkeypatch):
    process = FakeProcess(hang=True)
    spawn_started = asyncio.Event()
    permit_spawn = asyncio.Event()

    async def delayed_spawn(*_args, **_kwargs):
        spawn_started.set()
        await permit_spawn.wait()
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", delayed_spawn)

    async def exercise():
        supervisor = CheckSupervisor(budget=0.5, cleanup_reserve=0.2)
        admission = supervisor.admit()
        operation = asyncio.create_task(admission.run(b"secret"))
        await spawn_started.wait()
        operation.cancel()
        await asyncio.sleep(0)
        operation.cancel()
        shutdown = asyncio.create_task(supervisor.shutdown())
        await asyncio.sleep(0)
        assert not shutdown.done()
        permit_spawn.set()
        with pytest.raises(asyncio.CancelledError):
            await operation
        await shutdown
        assert process.terminated == 1
        assert process.returncode is not None
        assert not supervisor._admissions

    run(exercise())


def test_work_timeout_then_cancellation_waits_for_late_spawn(monkeypatch):
    process = FakeProcess(hang=True)
    started = asyncio.Event()
    permit = asyncio.Event()

    async def delayed_spawn(*_args, **_kwargs):
        started.set()
        await permit.wait()
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", delayed_spawn)

    async def exercise():
        supervisor = CheckSupervisor(budget=0.3, cleanup_reserve=0.2)
        admission = supervisor.admit()
        operation = asyncio.create_task(admission.run(b"secret"))
        await started.wait()
        await asyncio.sleep(0.15)  # Past the work budget, before final deadline.
        operation.cancel()
        await asyncio.sleep(0)
        assert not operation.done()
        permit.set()
        with pytest.raises(asyncio.CancelledError):
            await operation
        await admission.close()
        assert process.terminated == 1 and process.returncode is not None
        assert not supervisor._admissions

    run(exercise())


def test_real_late_spawn_exposes_unbounded_finalizer(monkeypatch):
    """A delayed spawn wrapper reproduces the gap; it is not a kernel stall."""
    original_spawn = asyncio.create_subprocess_exec
    children = []

    async def delayed_spawn(*_args, **kwargs):
        await asyncio.sleep(0.4)
        process = await original_spawn(
            os.sys.executable, "-B", "-c", "import time; time.sleep(30)", **kwargs
        )
        children.append(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", delayed_spawn)

    async def exercise():
        supervisor = CheckSupervisor(budget=0.2, cleanup_reserve=0.1)
        start = time.monotonic()
        with pytest.raises((SupervisorDeadline, SupervisorCleanupFailure)):
            async with supervisor.admit() as admission:
                await admission.run(b"synthetic")
        await asyncio.sleep(0.05)  # Let the event loop observe child exit.
        elapsed = time.monotonic() - start
        print(f"late_spawn elapsed={elapsed:.3f}s budget=0.200s reaped={children[0].returncode is not None}")
        assert elapsed >= 0.4  # The advertised 0.2 s budget was exceeded.
        assert len(children) == 1 and children[0].returncode is not None
        assert not supervisor._admissions

    run(exercise())


def test_late_child_exit_allows_retry_after_cleanup_failure(monkeypatch):
    class DelayedExit(FakeProcess):
        def terminate(self):
            self.terminated += 1

        def kill(self):
            self.killed += 1

        async def wait(self):
            await asyncio.Event().wait()

    process = DelayedExit(hang=True)

    async def spawn(*_args, **_kwargs):
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        supervisor = CheckSupervisor(budget=0.12, cleanup_reserve=0.06)
        admission = supervisor.admit()
        operation = asyncio.create_task(admission.run(b"secret"))
        with pytest.raises(SupervisorCleanupFailure) as failure:
            await operation
        assert failure.value.args == ("supervisor_cleanup_failure",)
        assert isinstance(failure.value.__context__, SupervisorDeadline)
        assert admission._task is None
        assert admission._process is process
        assert admission in supervisor._admissions
        assert process.terminated == 1 and process.killed == 1
        # A later observed exit allows retry without awaiting the old task or
        # masking its already reported cleanup failure.
        process.returncode = -9
        await supervisor.shutdown()
        assert admission._process is None
        assert admission not in supervisor._admissions

    run(exercise())
