"""Experimental launcher, not connected to the application lifecycle.

One worker is spawned only while this slot is idle. The launcher is its parent
and reports completion only after wait() has reaped the worker.
Shutdown and deadline guarantees have not been established; do not deploy it.
"""
import asyncio
import base64
import json
import os
import sys


async def main():
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=100000)
    protocol = asyncio.StreamReaderProtocol(reader)
    await loop.connect_read_pipe(lambda: protocol, sys.stdin.buffer)

    def send(value):
        sys.stdout.buffer.write(json.dumps(value, separators=(",", ":")).encode() + b"\n")
        sys.stdout.buffer.flush()

    while True:
        child = None
        try:
            child = await asyncio.create_subprocess_exec(
                sys.executable, "-B", "-m", "dataflow_manager.security.check_worker", "--ready",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, close_fds=True,
                env={"PATH": os.defpath, "PYTHONUTF8": "1"},
            )
            assert child.stdin is not None and child.stdout is not None
            async with asyncio.timeout(3):
                if await child.stdout.readline() != b"READY\n":
                    raise ValueError
            send({"ready": child.pid})
            # READY is a lease on a live child, not a permanent assertion.
            # Detect an idle worker exit even if no request arrives.
            idle_child = asyncio.create_task(child.wait())
            idle_command = asyncio.create_task(reader.readline())
            done, _ = await asyncio.wait((idle_child, idle_command), return_when=asyncio.FIRST_COMPLETED)
            if idle_child in done or child.returncode is not None:
                idle_command.cancel()
                await asyncio.gather(idle_command, return_exceptions=True)
                return
            line = idle_command.result()
            idle_child.cancel()
            await asyncio.gather(idle_child, return_exceptions=True)
            if not line:
                return
            command = json.loads(line)
            if command == {"stop": True}:
                return
            if not isinstance(command, dict) or set(command) != {"payload"}:
                raise ValueError
            payload = base64.b64decode(command["payload"], validate=True)
            if not 0 < len(payload) <= 65536:
                raise ValueError
            child.stdin.write(payload)
            await child.stdin.drain()
            child.stdin.close()
            # Do not retain the previous job's secret-bearing JSON and bytes
            # in this long-lived launcher during the next replenishment.
            del payload, command, line
            async def collect():
                output = await child.stdout.read(4097)
                return output, await child.wait()

            collected = asyncio.create_task(collect())
            control = asyncio.create_task(reader.readline())
            done, _ = await asyncio.wait((collected, control), return_when=asyncio.FIRST_COMPLETED)
            if control in done:
                try:
                    request = json.loads(control.result())
                except (ValueError, TypeError):
                    request = None
                if request != {"cancel": True}:
                    collected.cancel()
                    await asyncio.gather(collected, return_exceptions=True)
                    return
                if child.returncode is None:
                    child.kill()
            else:
                control.cancel()
                await asyncio.gather(control, return_exceptions=True)
            output, code = await collected
            send({"done": child.pid, "code": code,
                  "output": base64.b64encode(output).decode("ascii")})
        except Exception:
            return
        finally:
            if child is not None and child.returncode is None:
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
                await child.wait()


if __name__ == "__main__":
    asyncio.run(main())
