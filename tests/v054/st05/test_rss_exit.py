"""ST05. Model a ps observation before asyncio publishes the actual exit status."""
import asyncio
from types import SimpleNamespace

import pytest

from dataflow_manager.security import resource_limits as limits


@pytest.mark.parametrize('rc,raw', [(0,b' 0\n'), (1,b'')])
@pytest.mark.parametrize('exit_code', [0, -9, None])
def test_exit_notification_race(monkeypatch, rc, raw, exit_code):
    async def check():
        child = SimpleNamespace(pid=123, returncode=None)
        loop = asyncio.get_running_loop()

        def sample(*args, **kwargs):
            if exit_code is not None:
                loop.call_soon_threadsafe(loop.call_later, .02, setattr, child, 'returncode', exit_code)
            return SimpleNamespace(returncode=rc,stdout=raw)

        monkeypatch.setattr(limits.subprocess, 'run', sample)
        guard = limits.RssGuard(512)
        async with asyncio.timeout(1):
            await guard.sample(child)
        assert guard.error == ('worker_failed' if exit_code is None else None)
        assert child.returncode == exit_code
        assert guard.sampled_peak_bytes == 0
    asyncio.run(check())
