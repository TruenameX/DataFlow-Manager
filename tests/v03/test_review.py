"""Independent cancellation regressions; no DB, sockets or OS workers.

The fake publisher models a non-cancellable commit independently of its awaiter.
The fake child reports reap separately from kill, so admission cannot be released
merely because kill was requested.
"""

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from dataflow_manager.metadata import service as service_module
from dataflow_manager.metadata.runner import CollectionError, MetadataRunner
from dataflow_manager.metadata.service import CollectionJobs, Saved
from dataflow_manager.services.sources import ServiceError


async def turns(count=3):
    for _ in range(count):
        await asyncio.sleep(0)


@pytest.mark.parametrize("publish_error", [None, "retention_limit"])
def test_repeated_cancel_observes_publication_outcome(monkeypatch, publish_error):
    async def scenario():
        publication_started = asyncio.Event()
        release_publication = asyncio.Event()
        committed = []
        snapshot_id = str(uuid4())
        config = Saved("localhost", 5432, "synthetic", "reader", "synthetic-token",
                       datetime.now(timezone.utc))

        class FakeService:
            def __init__(self, _factory):
                self.source = SimpleNamespace(_run=lambda _operation: config)

            def run(self, *_args, **_kwargs):
                raise AssertionError("the fake executor owns publication")

        class FakeRunner:
            async def run(self, *_args):
                return {"objects": []}

            async def shutdown(self):
                pass

        async def physical_publication():
            publication_started.set()
            await release_publication.wait()
            if publish_error:
                raise ServiceError(publish_error)
            committed.append(snapshot_id)
            return {"id": snapshot_id}

        side_effect = None

        async def fake_threadpool(function, *args, **kwargs):
            nonlocal side_effect
            if getattr(function, "__name__", "") == "run":
                side_effect = asyncio.create_task(physical_publication())
                return await asyncio.shield(side_effect)
            return function(*args, **kwargs)

        monkeypatch.setattr(service_module, "MetadataService", FakeService)
        monkeypatch.setattr(service_module, "run_in_threadpool", fake_threadpool)
        state = SimpleNamespace(
            _dfm_db_resources=(None, None), _dfm_check_key="synthetic-key",
            _dfm_check_policy=SimpleNamespace(entries=[]), _dfm_check_ca="synthetic-ca",
        )
        jobs = CollectionJobs(FakeRunner())
        job = jobs.start(state, uuid4(), ["public"])
        await asyncio.wait_for(publication_started.wait(), 1)
        cancellation_requests = []
        try:
            # Sequential delivery reaches multiple suspension points, as repeated
            # DELETEs followed by application shutdown can do in production.
            for _ in range(2):
                cancellation_requests.append(asyncio.create_task(jobs.cancel(job["id"])))
                await turns()
            shutdown = asyncio.create_task(jobs.shutdown())
            await turns()
            assert jobs.get(job["id"])["status"] == "running"
            assert job["id"] in jobs.tasks
            assert not shutdown.done()
            release_publication.set()
            await asyncio.wait_for(asyncio.gather(*cancellation_requests, shutdown), 1)
            outcome = jobs.get(job["id"])
            if publish_error:
                assert outcome["status"] == "failed"
                assert outcome["error"] == publish_error
                assert "result" not in outcome
                assert committed == []
            else:
                assert outcome["status"] == "succeeded"
                assert outcome["result"] == {"id": snapshot_id}
                assert committed == [snapshot_id]
            assert not jobs.tasks
        finally:
            release_publication.set()
            if side_effect is not None:
                await asyncio.gather(side_effect, return_exceptions=True)
            await asyncio.gather(*cancellation_requests, return_exceptions=True)
            await jobs.shutdown()

    asyncio.run(scenario())


class FakeInput:
    def write(self, _data):
        pass

    async def drain(self):
        pass

    def close(self):
        pass


class FakeChild:
    def __init__(self, *, wait_error=False):
        self.returncode = None
        self.stdin = FakeInput()
        self.stdout = self
        self.reading = asyncio.Event()
        self.killed = asyncio.Event()
        self.waiting = asyncio.Event()
        self.allow_reap = asyncio.Event()
        self.wait_cancelled = False
        self.wait_error = wait_error

    async def read(self, _limit):
        self.reading.set()
        await asyncio.Event().wait()

    def kill(self):
        self.killed.set()

    async def wait(self):
        self.waiting.set()
        try:
            await self.allow_reap.wait()
        except asyncio.CancelledError:
            self.wait_cancelled = True
            raise
        if self.wait_error:
            raise OSError("synthetic reap failure")
        self.returncode = -9
        return self.returncode


@pytest.mark.parametrize("cancel_during_spawn", [False, True])
def test_repeated_cancel_holds_admission_until_reaped(monkeypatch, cancel_during_spawn):
    async def scenario():
        spawn_started = asyncio.Event()
        allow_spawn = asyncio.Event()
        child = FakeChild()

        async def fake_spawn(*_args, **_kwargs):
            spawn_started.set()
            await allow_spawn.wait()
            return child

        monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_spawn)
        runner = MetadataRunner(limit=1)
        running = asyncio.create_task(runner.run("source", {}))
        await asyncio.wait_for(spawn_started.wait(), 1)
        if not cancel_during_spawn:
            allow_spawn.set()
            await asyncio.wait_for(child.reading.wait(), 1)
        running.cancel()
        await turns()
        if cancel_during_spawn:
            for _ in range(2):
                running.cancel()
                await turns()
            assert not running.done()
            assert "source" in runner.active
            allow_spawn.set()
        await asyncio.wait_for(child.killed.wait(), 1)
        await asyncio.wait_for(child.waiting.wait(), 1)
        try:
            for _ in range(4):
                running.cancel()
                await turns()
            assert not running.done()
            assert "source" in runner.active
            assert running in runner.tasks
            assert not child.wait_cancelled
            with pytest.raises(CollectionError, match="collection_busy"):
                await runner.run("another-source", {})
            child.allow_reap.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(running, 1)
            assert child.returncode == -9
            assert not runner.active
            assert not runner.tasks
            assert not child.wait_cancelled
            assert not runner.closing
        finally:
            allow_spawn.set()
            child.allow_reap.set()
            await asyncio.gather(running, return_exceptions=True)
            await runner.shutdown()

    asyncio.run(scenario())


def test_failed_reap_quarantines_runner_instead_of_reusing_slot(monkeypatch):
    async def scenario():
        child = FakeChild(wait_error=True)

        async def fake_spawn(*_args, **_kwargs):
            return child

        monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_spawn)
        runner = MetadataRunner(limit=1)
        running = asyncio.create_task(runner.run("source", {}))
        await asyncio.wait_for(child.reading.wait(), 1)
        running.cancel()
        await asyncio.wait_for(child.waiting.wait(), 1)
        child.allow_reap.set()
        outcome = await asyncio.wait_for(asyncio.gather(running, return_exceptions=True), 1)
        assert isinstance(outcome[0], Exception)
        assert runner.closing
        assert "source" in runner.active
        assert not runner.tasks
        with pytest.raises(CollectionError, match="collection_busy"):
            await runner.run("another-source", {})
        await runner.shutdown()

    asyncio.run(scenario())


def test_delayed_reap_quarantines_bounded_wait_but_keeps_cleanup_owner(monkeypatch):
    async def scenario():
        child = FakeChild()

        async def fake_spawn(*_args, **_kwargs):
            return child

        monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_spawn)
        runner = MetadataRunner(limit=1, budget=1, cleanup_timeout=0.02)
        running = asyncio.create_task(runner.run("source", {}))
        try:
            await asyncio.wait_for(child.reading.wait(), 1)
            running.cancel()
            await asyncio.wait_for(child.waiting.wait(), 1)
            for _ in range(3):
                running.cancel()
                await turns()
            with pytest.raises(CollectionError, match="cleanup_failed"):
                await asyncio.wait_for(running, 1)
            assert runner.closing
            assert "source" in runner.active
            assert runner.reapers
            assert not runner.tasks
            assert child.returncode is None
            assert not child.wait_cancelled
            with pytest.raises(CollectionError, match="collection_busy"):
                await runner.run("another-source", {})
            # Shutdown has its own bounded wait and must retain the reaper
            # when the OS has not yet acknowledged process termination.
            with pytest.raises(CollectionError, match="cleanup_failed"):
                await asyncio.wait_for(runner.shutdown(), 1)
            assert runner.reapers
            assert "source" in runner.active
            assert not child.wait_cancelled
            child.allow_reap.set()
            await asyncio.wait_for(asyncio.gather(*tuple(runner.reapers)), 1)
            await turns()
            assert child.returncode == -9
            assert not runner.reapers
            assert not runner.active
            assert runner.closing
            assert not child.wait_cancelled
            await runner.shutdown()
        finally:
            child.allow_reap.set()
            await asyncio.gather(running, return_exceptions=True)
            if runner.reapers:
                await asyncio.gather(*tuple(runner.reapers), return_exceptions=True)

    asyncio.run(scenario())
