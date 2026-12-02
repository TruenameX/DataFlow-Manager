"""Per-slot launcher supervisor for Connection Check.

Each launcher owns and reaps its worker; launchers are started only at app
startup, before checks can be admitted. A slot launches its next worker only
after the previous worker has been reaped. Loss of a launcher fails closed.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import signal
import sys

from dataflow_manager.security.check_supervisor import (
    SupervisorCleanupFailure, SupervisorDeadline, SupervisorFailure,
    SupervisorUnavailable,
)


async def _spawn_owned(*args, cancel_cleanup=None, **kwargs):
    """Do not abandon a spawn that completes after startup cancellation.

    A non-returning OS spawn is outside the approved bounded-shutdown model;
    keep ownership rather than claiming a clean shutdown while it is pending.
    """
    spawning = asyncio.create_task(asyncio.create_subprocess_exec(*args, **kwargs))
    try:
        return await asyncio.shield(spawning)
    except asyncio.CancelledError:
        while not spawning.done():
            try:
                await asyncio.shield(spawning)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not spawning.cancelled() and spawning.exception() is None:
            process = spawning.result()
            if cancel_cleanup is None:
                if process.returncode is None:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                reaping = asyncio.create_task(process.wait())
            else:
                reaping = asyncio.create_task(cancel_cleanup(process))
            while not reaping.done():
                try:
                    await asyncio.shield(reaping)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            reaping.result()
        raise


class Slot:
    def __init__(self, supervisor, process, anchor):
        self.supervisor = supervisor
        self.process = process
        self.anchor = anchor
        self.abort_task = None
        self.recovery_task = None
        self.ready_pid = None
        self.pending = None
        self.ready = asyncio.Event()
        self.reader = asyncio.create_task(self._read())

    async def _read(self):
        try:
            assert self.process.stdout is not None
            while True:
                raw = await self.process.stdout.readline()
                if not raw or len(raw) > 8192:
                    raise ValueError
                value = json.loads(raw)
                if set(value) == {"ready"} and type(value["ready"]) is int and value["ready"] > 0:
                    if self.ready_pid is not None or self.pending is not None:
                        raise ValueError
                    self.ready_pid = value["ready"]
                    self.ready.set()
                elif set(value) == {"done", "code", "output"} and self.pending is not None:
                    pid, future = self.pending
                    if value["done"] != pid or type(value["code"]) is not int:
                        raise ValueError
                    output = base64.b64decode(value["output"], validate=True)
                    if len(output) > 4096:
                        raise ValueError
                    self.pending = None
                    if not future.done():
                        future.set_result((value["code"], output))
                else:
                    raise ValueError
        except (Exception, asyncio.CancelledError):
            if not self.supervisor._closing:
                # Revoke admission and register recovery before publishing the
                # IPC failure to an already admitted request.
                self.supervisor._register_recovery(self)
            if self.pending is not None:
                _, future = self.pending
                if not future.done():
                    future.set_exception(SupervisorCleanupFailure())
                self.pending = None
            self.ready.set()

    def write(self, value):
        if self.process.stdin is None or self.process.returncode is not None:
            raise SupervisorUnavailable()
        self.process.stdin.write(json.dumps(value, separators=(",", ":")).encode() + b"\n")


class ReadyCheckSupervisor:
    def __init__(self, *, limit=4, budget=5.0, cleanup_reserve=3.0, recovery_budget=10.0):
        if (type(limit) is not int or not 1 <= limit <= 4 or not 0 < cleanup_reserve < budget <= 5
                or not 0 < recovery_budget <= 10):
            raise ValueError("invalid supervisor settings")
        self._limit, self._budget, self._reserve = limit, budget, cleanup_reserve
        self._recovery_budget = recovery_budget
        self._slots = []
        self._admissions = set()
        self._healthy = False
        self._closing = False
        self._shutdown_task = None

    async def start(self):
        if self._slots or self._closing:
            raise SupervisorUnavailable()
        try:
            # Spawns occur before lifespan publishes the application as ready.
            for _ in range(self._limit):
                # The live anchor holds the process-group id while launcher or
                # worker may still exist, preventing unsafe PGID reuse.
                anchor = await _spawn_owned(
                    sys.executable, "-B", "-c", "import sys; sys.stdin.buffer.read()",
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL, close_fds=True, process_group=0,
                    env={"PATH": os.defpath, "PYTHONUTF8": "1"},
                )
                try:
                    async def cleanup_launcher(process):
                        # The launcher can already own a ready worker before
                        # create_subprocess_exec returns to this coroutine.
                        # Give it a chance to reap the worker before the
                        # anchored group is forcibly terminated and checked.
                        try:
                            if process.stdin is not None and process.returncode is None:
                                process.stdin.write(b'{"stop":true}\n')
                                async with asyncio.timeout(1):
                                    await process.stdin.drain()
                                    await process.wait()
                        except Exception:
                            pass
                        class StartingSlot:
                            pass
                        slot = StartingSlot()
                        slot.anchor, slot.process = anchor, process
                        await self._abort_slot_impl(slot)

                    process = await _spawn_owned(
                        sys.executable, "-B", "-m", "dataflow_manager.security.check_launcher",
                        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.DEVNULL, close_fds=True, process_group=anchor.pid,
                        env={"PATH": os.defpath, "PYTHONUTF8": "1"},
                        cancel_cleanup=cleanup_launcher,
                    )
                except BaseException:
                    if anchor.returncode is None:
                        try:
                            anchor.kill()
                        except ProcessLookupError:
                            pass
                    reaping = asyncio.create_task(anchor.wait())
                    while not reaping.done():
                        try:
                            await asyncio.shield(reaping)
                        except asyncio.CancelledError:
                            continue
                    reaping.result()
                    raise
                self._slots.append(Slot(self, process, anchor))
            async with asyncio.timeout(5):
                await asyncio.gather(*(slot.ready.wait() for slot in self._slots))
            if any(slot.ready_pid is None or slot.reader.done() or slot.process.returncode is not None
                   for slot in self._slots):
                raise SupervisorUnavailable()
            self._healthy = True
        except BaseException:
            await self.shutdown()
            raise

    def admit(self):
        # Shutdown is terminal; do not create recovery work after its finalizer.
        if self._closing:
            raise SupervisorUnavailable()
        for slot in self._slots:
            if slot.anchor.returncode is not None:
                # Losing an anchor means the process group cannot safely be
                # signalled: record a failed recovery, require external action.
                self._register_recovery(slot)
        if not self._healthy or self._closing or len(self._admissions) >= self._limit:
            raise SupervisorUnavailable()
        for slot in self._slots:
            if slot.ready_pid is not None and slot.process.returncode is None:
                pid = slot.ready_pid
                slot.ready_pid = None
                slot.ready.clear()
                admission = ReadyAdmission(self, slot, pid, asyncio.get_running_loop().time() + self._budget)
                self._admissions.add(admission)
                return admission
        raise SupervisorUnavailable()

    async def _abort_slot(self, slot):
        if slot.abort_task is None:
            slot.abort_task = asyncio.create_task(self._abort_slot_impl(slot))
        await asyncio.shield(slot.abort_task)

    def _register_recovery(self, slot):
        """Revoke admission before returning and retain one recovery per slot.

        A recovered slot is retired, never reused. An operator must restart
        the supervisor after all owned resources are confirmed stopped.
        """
        self._healthy = False
        if getattr(slot, "recovery_task", None) is None:
            slot.recovery_task = asyncio.create_task(self._recover_slot(slot))
        return slot.recovery_task

    async def _recover_slot(self, slot):
        try:
            if slot.abort_task is None:
                slot.abort_task = asyncio.create_task(self._abort_slot_impl(slot))
            async with asyncio.timeout(self._recovery_budget):
                # On timeout cancel the managed operation itself, not merely
                # its waiter. Unconfirmed OS resources require external recovery.
                await slot.abort_task
            return True
        except Exception:
            return False

    async def _abort_slot_impl(self, slot):
        self._healthy = False
        # Never signal an unanchored group whose id might have been reused.
        if slot.anchor.returncode is not None:
            raise SupervisorCleanupFailure()
        try:
            os.killpg(slot.anchor.pid, signal.SIGKILL)
        except ProcessLookupError:
            raise SupervisorCleanupFailure() from None
        try:
            async with asyncio.timeout(2):
                await asyncio.gather(slot.process.wait(), slot.anchor.wait())
                while True:
                    try:
                        os.killpg(slot.anchor.pid, 0)
                    except ProcessLookupError:
                        break
                    await asyncio.sleep(0.02)
        except (TimeoutError, PermissionError):
            raise SupervisorCleanupFailure() from None

    async def shutdown(self):
        if self._shutdown_task is None:
            self._closing = True
            self._shutdown_task = asyncio.create_task(self._shutdown_impl())
        finalizer = self._shutdown_task
        interrupted = False
        while not finalizer.done():
            try:
                await asyncio.shield(finalizer)
            except asyncio.CancelledError:
                interrupted = True
            except Exception:
                break
        finalizer.result()
        if interrupted:
            raise asyncio.CancelledError()

    async def _shutdown_impl(self):
        self._closing = True
        self._healthy = False
        failures = await asyncio.gather(
            *(admission.close() for admission in tuple(self._admissions)),
            return_exceptions=True,
        )
        recoveries = [slot.recovery_task for slot in self._slots if slot.recovery_task is not None]
        if recoveries:
            results = await asyncio.gather(*recoveries, return_exceptions=True)
            if any(result is not True for result in results):
                failures.append(SupervisorCleanupFailure())
        for slot in self._slots:
            if slot.process.returncode is None:
                try:
                    slot.write({"stop": True})
                except Exception as error:
                    failures.append(error)
        for slot in self._slots:
            try:
                if slot.anchor.returncode is not None and slot.abort_task is None:
                    # Without the anchor, the group identity is no longer
                    # safe to signal and cleanup cannot be confirmed.
                    raise SupervisorCleanupFailure()
                if slot.abort_task is not None:
                    if slot.abort_task.cancelled():
                        raise SupervisorCleanupFailure()
                    await slot.abort_task
                elif slot.process.returncode is not None and slot.anchor.returncode is None:
                    await self._abort_slot(slot)
                elif slot.process.returncode is None:
                    try:
                        async with asyncio.timeout(1):
                            await slot.process.wait()
                    except TimeoutError:
                        await self._abort_slot(slot)
                # Even a launcher which exits during shutdown may have left a
                # worker behind. Kill and verify its still-anchored group.
                if slot.anchor.returncode is None and slot.abort_task is None:
                    await self._abort_slot(slot)
                if slot.anchor.returncode is None:
                    assert slot.anchor.stdin is not None
                    slot.anchor.stdin.close()
                    await slot.anchor.wait()
            except Exception as error:
                failures.append(error)
            finally:
                slot.reader.cancel()
                await asyncio.gather(slot.reader, return_exceptions=True)
        if any(isinstance(failure, BaseException) for failure in failures):
            raise SupervisorCleanupFailure() from None


class ReadyAdmission:
    def __init__(self, supervisor, slot, pid, deadline):
        self._supervisor, self._slot, self._pid, self.deadline = supervisor, slot, pid, deadline
        self._task = None
        self._closed = False
        self._running = False

    def _response_deadline(self):
        # Leave a small interval for scheduling and projecting the error;
        # waiting exactly until the deadline made a normal timeout return late.
        return self.deadline - min(0.05, self._supervisor._reserve * 0.1)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self.close()

    async def run(self, payload):
        if self._closed or self._running or self._supervisor._closing:
            raise SupervisorUnavailable()
        if type(payload) is not bytes or not 0 < len(payload) <= 65536:
            raise SupervisorFailure()
        self._running = True
        self._task = asyncio.current_task()
        future = asyncio.get_running_loop().create_future()
        # The launcher can report an error after the response deadline. Always
        # retrieve it; this callback does not mark cleanup as successful.
        def consume_failure(value):
            if not value.cancelled():
                value.exception()
        future.add_done_callback(consume_failure)
        self._slot.pending = (self._pid, future)
        try:
            self._slot.write({"payload": base64.b64encode(payload).decode("ascii")})
            assert self._slot.process.stdin is not None
            async with asyncio.timeout_at(self.deadline - self._supervisor._reserve):
                await self._slot.process.stdin.drain()
                code, output = await asyncio.shield(future)
            if self._slot.anchor.returncode is not None:
                # The launcher may have completed while ownership of its
                # process group was lost. Never report a successful check.
                self._supervisor._healthy = False
                self._supervisor._register_recovery(self._slot)
                raise SupervisorCleanupFailure()
            if code != 0 or not output:
                raise SupervisorFailure()
            # A scheduler delay after IPC completion must not turn a late
            # result into a success outside the admitted budget.
            if asyncio.get_running_loop().time() >= self.deadline:
                raise SupervisorDeadline()
            return output
        except TimeoutError:
            raise SupervisorDeadline() from None
        finally:
            try:
                if not future.done():
                    try:
                        self._slot.write({"cancel": True})
                        # Reserve part of the cleanup budget for a forced
                        # process-group stop if the cooperative cancel stalls.
                        async with asyncio.timeout_at(self.deadline - self._supervisor._reserve * 0.9):
                            await asyncio.shield(future)
                    except BaseException:
                        self._supervisor._healthy = False
                        # EOF instructs the launcher to terminate and reap
                        # its child even if the cancel frame was lost. Give
                        # it a small bounded window before killing the group.
                        try:
                            if self._slot.process.stdin is not None:
                                self._slot.process.stdin.close()
                            async with asyncio.timeout_at(self.deadline - self._supervisor._reserve * 0.8):
                                await self._slot.process.wait()
                        except BaseException:
                            pass
                        # This synchronous transition closes admission before
                        # any error can escape. The supervisor retains exactly
                        # one recovery operation for this slot after return.
                        recovery = self._supervisor._register_recovery(self._slot)
                        try:
                            async with asyncio.timeout_at(self._response_deadline()):
                                await asyncio.shield(recovery)
                        except (TimeoutError, asyncio.CancelledError):
                            pass
                        if future.done() and not future.cancelled():
                            # The reader may report failure while the abort is
                            # awaited. Retrieve it to avoid an unsafe async
                            # diagnostic from an unobserved future exception.
                            future.exception()
                        raise SupervisorCleanupFailure() from None
            finally:
                self._task = None

    async def close(self):
        if self._closed:
            return
        task = self._task
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        # A reserved but unused worker must never be reused after cancellation.
        if not self._running:
            recovery = self._supervisor._register_recovery(self._slot)
            try:
                async with asyncio.timeout_at(self._response_deadline()):
                    completed = await asyncio.shield(recovery)
                if not completed:
                    raise SupervisorCleanupFailure()
            except TimeoutError:
                raise SupervisorCleanupFailure() from None
        self._closed = True
        self._supervisor._admissions.discard(self)
