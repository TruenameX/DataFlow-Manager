"""Per-worker observations only. Neither RSS sampling nor ru_maxrss limits allocations."""
import asyncio
import resource
import subprocess
import sys


def peak_rss_bytes() -> int:
    """High-water mark of this process so far. No child waits or aggregate claims."""
    if sys.platform not in ('darwin', 'linux'):
        return 0
    try:
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except (OSError, ValueError):
        return 0
    return max(0, peak) * (1 if sys.platform == 'darwin' else 1024)


class _PossibleExit(ValueError):
    """ps saw no process or a zero-sized task during teardown."""


def _rss_bytes(pid: int) -> int:
    result = subprocess.run(
        ['/bin/ps', '-p', str(pid), '-o', 'rss='],
        capture_output=True, timeout=2, stdin=subprocess.DEVNULL,
        env={'LC_ALL': 'C'},
    )
    raw = result.stdout.strip()
    if (result.returncode, raw) in ((0, b'0'), (1, b'')) and not getattr(result, 'stderr', b''):
        raise _PossibleExit
    if result.returncode or not raw.isdigit() or int(raw) <= 0:
        raise ValueError('invalid_rss')
    return int(raw) * 1024


class RssGuard:
    """One guard per owned process. The spawning runner remains the sole reaper."""

    def __init__(self, limit_mb: int):
        self.limit_bytes = limit_mb * 1024**2
        self.sampled_peak_bytes = 0
        self.error = None

    async def sample(self, process):
        if self.error is not None or getattr(process, 'returncode', None) is not None:
            return
        try:
            # Include executor queueing in the budget. The subprocess itself is
            # also bounded, even if this monitor is cancelled during the probe.
            async with asyncio.timeout(2):
                try:
                    size = await asyncio.to_thread(_rss_bytes, process.pid)
                except _PossibleExit:
                    # Darwin ps can see RSS 0 before the child watcher publishes
                    # returncode. Give that watcher at most one sampling interval
                    # within the original timeout. Never reap or accept a zero RSS.
                    await asyncio.sleep(.25)
                    if getattr(process, 'returncode', None) is None:
                        self.error = 'worker_failed'
                    return
        except Exception:
            # ps may race normal termination. Never signal an already reaped PID.
            await asyncio.sleep(0)
            if getattr(process, 'returncode', None) is None:
                self.error = 'worker_failed'
            return
        if getattr(process, 'returncode', None) is None:
            self.sampled_peak_bytes = max(self.sampled_peak_bytes, size)
            if size > self.limit_bytes:
                self.error = 'resource_limit'

    async def watch(self, process):
        """One-shot connector workers have no cooperative cancellation protocol."""
        while process.returncode is None:
            await asyncio.sleep(.25)
            await self.sample(process)
            if self.error is not None:
                if process.returncode is None:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                return
