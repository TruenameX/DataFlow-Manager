"""Process-level contract for the proposed one-shot READY handshake.

These checks do not implement or prove the launcher or its ownership model.
"""

import asyncio
import json
import sys


def test_ready_before_payload_then_single_response_and_exit():
    async def exercise():
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-B", "-m", "dataflow_manager.security.check_worker", "--ready",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            assert process.stdout is not None and process.stdin is not None
            assert await asyncio.wait_for(process.stdout.readline(), 3) == b"READY\n"
            assert process.returncode is None
            process.stdin.write(b"{}")
            await process.stdin.drain()
            process.stdin.close()
            result = await asyncio.wait_for(process.stdout.read(), 3)
            assert json.loads(result) == {"operation_error": "internal_error"}
            assert await asyncio.wait_for(process.wait(), 3) == 0
            assert process.stdin.is_closing()
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()

    asyncio.run(exercise())


def test_worker_exits_on_parent_pipe_close_before_credentials():
    async def exercise():
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-B", "-m", "dataflow_manager.security.check_worker", "--ready",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            assert process.stdout is not None and process.stdin is not None
            assert await asyncio.wait_for(process.stdout.readline(), 3) == b"READY\n"
            process.stdin.close()
            assert json.loads(await asyncio.wait_for(process.stdout.read(), 3)) == {
                "operation_error": "internal_error"
            }
            assert await asyncio.wait_for(process.wait(), 3) == 0
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()

    asyncio.run(exercise())
