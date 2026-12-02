"""Supervise isolated source checks; no credentials in argv, environment or logs.

The admission time is the beginning of the check's shared budget.  Preparation
including decryption must happen *after* admission, before calling ``run``.
The caller is responsible for closing an admission on every exit path.
"""

from __future__ import annotations

import asyncio
import os
import sys
from dataclasses import dataclass

_MAX_INPUT = 65536
_MAX_OUTPUT = 4096
_WORKER_MODULE = "dataflow_manager.security.check_worker"


class SupervisorError(RuntimeError):
    """Fixed diagnostic, without the input, child output or exception text."""


class SupervisorUnavailable(SupervisorError):
    def __init__(self):
        super().__init__("supervisor_unavailable")


class SupervisorDeadline(SupervisorError):
    def __init__(self):
        super().__init__("supervisor_deadline")


class SupervisorFailure(SupervisorError):
    def __init__(self):
        super().__init__("supervisor_failure")


class SupervisorCleanupFailure(SupervisorError):
    def __init__(self):
        super().__init__("supervisor_cleanup_failure")


class CheckSupervisor:
    """One application-worker instance; admission never waits in a queue."""

    def __init__(self, *, limit: int = 4, budget: float = 5.0,
                 cleanup_reserve: float = 1.0) -> None:
        if type(limit) is not int or not 1 <= limit <= 4:
            raise ValueError("invalid supervisor limit")
        if not 0 < cleanup_reserve < budget <= 5:
            raise ValueError("invalid supervisor budget")
        self._limit = limit
        self._budget = budget
        self._cleanup_reserve = cleanup_reserve
        self._admissions: set[Admission] = set()
        self._closing = False

    def admit(self) -> Admission:
        # No await occurs between checking and reserving the slot.  All calls
        # must be made on the same asyncio event loop.
        if self._closing or len(self._admissions) >= self._limit:
            raise SupervisorUnavailable()
        loop = asyncio.get_running_loop()
        admission = Admission(self, loop.time() + self._budget)
        self._admissions.add(admission)
        return admission

    async def shutdown(self) -> None:
        self._closing = True
        admissions = tuple(self._admissions)
        if admissions:
            await asyncio.gather(*(admission.close() for admission in admissions))


@dataclass(eq=False)
class Admission:
    _supervisor: CheckSupervisor
    deadline: float
    _task: asyncio.Task | None = None
    _process: asyncio.subprocess.Process | None = None
    _closed: bool = False
    _running: bool = False

    async def __aenter__(self) -> Admission:
        return self

    async def __aexit__(self, *_args) -> None:
        await self.close()

    async def run(self, payload: bytes) -> bytes:
        if self._closed or self._running or self._supervisor._closing:
            raise SupervisorUnavailable()
        if type(payload) is not bytes or not payload or len(payload) > _MAX_INPUT:
            raise SupervisorFailure()
        self._running = True
        loop = asyncio.get_running_loop()
        work_deadline = self.deadline - self._supervisor._cleanup_reserve
        if loop.time() >= work_deadline:
            raise SupervisorDeadline()
        self._task = asyncio.current_task()
        # Keep a handle to the spawn operation on cancellation.  We must not
        # abandon a child which may have been created concurrently.
        spawn = asyncio.create_task(asyncio.create_subprocess_exec(
            sys.executable, "-B", "-m", _WORKER_MODULE,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            close_fds=True,
            # No ambient PG*, Fernet key, passfile or secret inheritance.
            env={"PATH": os.defpath, "PYTHONUTF8": "1"},
        ))
        try:
            try:
                async with asyncio.timeout_at(work_deadline):
                    self._process = await asyncio.shield(spawn)
                    result = await self._exchange(payload)
            except TimeoutError:
                raise SupervisorDeadline() from None
            if loop.time() >= self.deadline:
                raise SupervisorDeadline()
        except asyncio.CancelledError:
            raise
        except SupervisorError:
            raise
        except Exception:
            raise SupervisorFailure() from None
        finally:
            # Cancellation may arrive again while spawn or cleanup is in
            # progress (e.g. client disconnect followed by app shutdown).
            # Keep ownership until finalization finishes, and propagate the
            # interruption afterwards rather than abandoning a late child.
            finalizer = asyncio.create_task(self._finalize_spawn(spawn))
            interrupted = False
            try:
                while not finalizer.done():
                    try:
                        await asyncio.shield(finalizer)
                    except asyncio.CancelledError:
                        interrupted = True
                    except Exception:
                        # Retrieve the original failure from the completed
                        # finalizer below, while always clearing the owner.
                        break
                finalizer.result()
            finally:
                self._task = None
            if interrupted:
                raise asyncio.CancelledError()
        # A result is not successful until all owned resources are finalized.
        if loop.time() >= self.deadline:
            raise SupervisorDeadline()
        return result

    async def _finalize_spawn(self, spawn: asyncio.Task) -> None:
        if self._process is None and not spawn.cancelled():
            # An OS-level spawn stall cannot be forcibly bounded with this
            # API.  Waiting can exceed deadline, but cannot report success or
            # silently abandon a child that might appear later.
            try:
                self._process = await spawn
            except Exception:
                pass
        await self._cleanup()

    async def _exchange(self, payload: bytes) -> bytes:
        process = self._process
        assert process is not None and process.stdin is not None and process.stdout is not None
        process.stdin.write(payload)
        await process.stdin.drain()
        process.stdin.close()
        chunks = bytearray()
        while True:
            part = await process.stdout.read(min(1024, _MAX_OUTPUT + 1 - len(chunks)))
            if not part:
                break
            chunks.extend(part)
            if len(chunks) > _MAX_OUTPUT:
                raise SupervisorFailure()
        await process.wait()
        if process.returncode != 0 or not chunks:
            raise SupervisorFailure()
        return bytes(chunks)

    async def _cleanup(self) -> None:
        process = self._process
        if process is None:
            return
        if process.stdin is not None:
            process.stdin.close()
        if process.returncode is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                async with asyncio.timeout_at(min(self.deadline - 0.25,
                                                   asyncio.get_running_loop().time() + 0.5)):
                    await process.wait()
            except TimeoutError:
                if process.returncode is None:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                try:
                    async with asyncio.timeout_at(self.deadline):
                        await process.wait()
                except TimeoutError:
                    raise SupervisorCleanupFailure() from None
        if process.returncode is None:
            raise SupervisorCleanupFailure()
        self._process = None

    async def close(self) -> None:
        if self._closed:
            return
        current = asyncio.current_task()
        task = self._task
        if task is not None and task is not current:
            if not task.cancelling():
                task.cancel()
            try:
                await task
            except SupervisorCleanupFailure:
                raise
            except (asyncio.CancelledError, SupervisorError):
                pass
        await self._cleanup()
        self._closed = True
        self._supervisor._admissions.discard(self)
