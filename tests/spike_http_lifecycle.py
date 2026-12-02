"""SPIKE-001 partial: real Uvicorn disconnect/shutdown with child socket.

Run: .venv/bin/python -B tests/spike_http_lifecycle.py
Controlled loopback only; this is a research fixture, not production code.
"""
import asyncio
from contextlib import asynccontextmanager
import os
import select
import signal
import socket
import subprocess
import sys
import time
import tomllib


async def serve(fd, upstream_port):
    from cryptography.fernet import Fernet
    from fastapi import FastAPI, Request
    import uvicorn

    active = set()

    @asynccontextmanager
    async def lifespan(_app):
        yield
        for child in tuple(active):
            if child.returncode is None:
                child.terminate()
                await child.wait()

    app = FastAPI(lifespan=lifespan)

    @app.get('/probe')
    async def probe(request: Request):
        started = time.monotonic()
        deadline = started + 4.0  # reserves one second for termination/reap
        mode = request.query_params.get('mode', '')
        assert tomllib.loads('host = "127.0.0.1"')['host'] == '127.0.0.1'
        fernet = Fernet(Fernet.generate_key())
        secret = fernet.decrypt(fernet.encrypt(b'synthetic-secret'))
        prelude = ('import sys; sys.exit(0)' if mode == 'ipc' else
                   'import time; time.sleep(10)' if mode == 'startup' else '')
        program = (prelude + ';' if prelude else '') + (
            'import socket,sys; sys.stdin.buffer.readline(); '
            's=socket.create_connection(("127.0.0.1",int(sys.argv[1]))); '
            'print("ready",flush=True); s.recv(1)'
        )
        child = await asyncio.create_subprocess_exec(
            sys.executable, '-B', '-c', program, str(upstream_port),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        active.add(child)
        print(f'START {child.pid} {mode}', flush=True)
        reason = 'cancelled'
        try:
            child.stdin.write(secret + b'\n')
            await child.stdin.drain()
            child.stdin.close()
            try:
                ready = await asyncio.wait_for(child.stdout.readline(), max(0, deadline - time.monotonic()))
                if ready != b'ready\n':
                    reason = 'ipc'
                else:
                    print(f'READY {child.pid}', flush=True)
                    while not await request.is_disconnected():
                        if time.monotonic() >= deadline:
                            reason = 'timeout'
                            break
                        await asyncio.sleep(0.02)
                    else:
                        reason = 'disconnect'
            except asyncio.TimeoutError:
                reason = 'startup_timeout'
            except (BrokenPipeError, ConnectionResetError):
                reason = 'ipc'
        except (BrokenPipeError, ConnectionResetError):
            reason = 'ipc'
        finally:
            if child.returncode is None:
                child.terminate()
                try:
                    await asyncio.wait_for(child.wait(), 0.5)
                except asyncio.TimeoutError:
                    child.kill()
                    await child.wait()
            active.discard(child)
            print(f'REAP {child.pid} {time.monotonic() - started:.3f} {reason}', flush=True)
        return {'ok': True}

    sock = socket.socket(fileno=fd)
    config = uvicorn.Config(app, log_level='error', access_log=False,
                            timeout_graceful_shutdown=1)
    await uvicorn.Server(config).serve(sockets=[sock])


def line(stream, timeout):
    deadline = time.monotonic() + timeout
    result = bytearray()
    while not result.endswith(b'\n'):
        ready, _, _ = select.select([stream], [], [], max(0, deadline - time.monotonic()))
        assert ready, 'server did not emit expected lifecycle event'
        chunk = os.read(stream.fileno(), 1)
        assert chunk, 'server terminated before lifecycle event'
        result.extend(chunk)
    return result.decode().strip()


def run():
    upstream = socket.socket()
    upstream.bind(('127.0.0.1', 0))
    upstream.listen(2)
    upstream.settimeout(4)
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(20)
    server = subprocess.Popen(
        [sys.executable, '-B', __file__, '--server', str(listener.fileno()),
         str(upstream.getsockname()[1])], pass_fds=(listener.fileno(),),
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
    )
    port = listener.getsockname()[1]
    listener.close()
    client = None
    peer = None
    try:
        time.sleep(0.5)
        assert server.poll() is None
        for mode in ('ipc', 'startup', 'timeout', 'disconnect', 'shutdown'):
            client = socket.create_connection(('127.0.0.1', port), timeout=3)
            client.sendall(f'GET /probe?mode={mode} HTTP/1.1\r\nHost: localhost\r\n\r\n'.encode())
            event = line(server.stdout, 4)
            assert event.startswith('START '), event
            if mode in ('ipc', 'startup'):
                event = line(server.stdout, 5)
                values = event.split()
                assert values[0] == 'REAP' and float(values[2]) <= 5
                assert values[3] == ('ipc' if mode == 'ipc' else 'startup_timeout')
                print(f'{mode}: from_t0={values[2]}s child_reaped=True reason={values[3]}')
                client.close()
                client = None
                continue
            peer, _ = upstream.accept()
            peer.settimeout(6)
            event = line(server.stdout, 4)
            assert event.startswith('READY '), event
            started = time.monotonic()
            if mode == 'disconnect':
                client.close()
                client = None
            elif mode == 'shutdown':
                server.send_signal(signal.SIGTERM)
            event = line(server.stdout, 6)
            values = event.split()
            assert values[0] == 'REAP' and float(values[2]) <= 5
            if mode == 'timeout':
                assert values[3] == 'timeout'
            assert peer.recv(1) == b'', 'worker socket remained open'
            elapsed = time.monotonic() - started
            assert elapsed < 5
            print(f'{mode}: elapsed={elapsed:.3f}s from_t0={values[2]}s child_reaped=True peer_eof=True reason={values[3]}')
            peer.close()
            peer = None
            if client is not None and mode != 'shutdown':
                client.close()
                client = None
        server.wait(timeout=4)
        # Uvicorn 0.54 restores the previous signal handler and re-raises the
        # captured SIGTERM after graceful shutdown; subprocess reports -SIGTERM.
        print(f'uvicorn_returncode={server.returncode}')
        assert server.returncode == -signal.SIGTERM
    finally:
        if client is not None:
            client.close()
        if peer is not None:
            peer.close()
        upstream.close()
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=3)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
        server.stdout.close()


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--server':
        asyncio.run(serve(int(sys.argv[2]), int(sys.argv[3])))
    else:
        run()
