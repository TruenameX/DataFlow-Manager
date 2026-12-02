"""Partial SPIKE-001: actual local DNS and PostgreSQL auth wire hangs.

Research fixtures only; not a proof of the production lifecycle or all hangs.
Run: .venv/bin/python -B tests/spike_connection_deadline.py
"""
import os
import asyncio
import socket
import struct
import subprocess
import sys
import threading
import time

import psycopg


def child(mode, port):
    if mode == 'dns':
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(b'local synthetic DNS query', ('127.0.0.1', port))
            sock.recvfrom(512)
    else:
        psycopg.connect(host='127.0.0.1', port=port, dbname='synthetic',
                        user='synthetic', password='synthetic', sslmode='disable',
                        gssencmode='disable', connect_timeout=10)


def probe(mode):
    kind = socket.SOCK_DGRAM if mode == 'dns' else socket.SOCK_STREAM
    listener = socket.socket(socket.AF_INET, kind)
    listener.bind(('127.0.0.1', 0)); listener.settimeout(8)
    if mode == 'auth':
        listener.listen()
    port = listener.getsockname()[1]
    reached = threading.Event()
    finished = threading.Event()
    results = []

    def peer():
        try:
            if mode == 'dns':
                _, client = listener.recvfrom(512)
                assert client[0] == '127.0.0.1'
                reached.set()
                finished.wait(7)
            else:
                stream, _ = listener.accept()
                with stream:
                    stream.settimeout(7)
                    assert stream.recv(8192)
                    stream.sendall(b'R' + struct.pack('!II', 8, 3))
                    assert stream.recv(8192).startswith(b'p')
                    reached.set()
                    results.append(stream.recv(8192) == b'')
        finally:
            finished.set()
            listener.close()

    thread = threading.Thread(target=peer)
    thread.start()
    start = time.monotonic()
    process = subprocess.Popen([sys.executable, '-B', __file__, '--child', mode, str(port)],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, close_fds=True)
    try:
        assert reached.wait(3), 'fixture stage not reached'
        time.sleep(max(0, 3.7 - (time.monotonic() - start)))
        process.terminate()
        process.wait(timeout=0.5)
        elapsed = time.monotonic() - start
        assert elapsed <= 5 and process.poll() is not None
        if mode == 'auth':
            assert finished.wait(1) and results == [True]
        print(f'{mode}_hang: reaped=True elapsed={elapsed:.3f}s peer_eof={results if mode == "auth" else "not-applicable-UDP"}')
    finally:
        if process.poll() is None:
            process.kill(); process.wait()
        finished.set(); thread.join(8)
        assert not thread.is_alive()


def tcp_probe():
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(('127.0.0.1', 0)); listener.listen(1)
    port = listener.getsockname()[1]
    filling = []
    process = None
    try:
        saturated = False
        for _ in range(32):
            candidate = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            candidate.settimeout(0.2)
            try:
                candidate.connect(('127.0.0.1', port)); filling.append(candidate)
            except TimeoutError:
                candidate.close(); saturated = True; break
        assert saturated, 'unable to establish a controlled blocked TCP connect'
        program = ('import socket,sys; s=socket.socket(); '
                   'print("ready", flush=True); s.connect(("127.0.0.1",int(sys.argv[1])))')
        start = time.monotonic()
        process = subprocess.Popen([sys.executable, '-B', '-c', program, str(port)],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=True, close_fds=True)
        assert process.stdout.readline().strip() == 'ready'
        time.sleep(0.3)
        assert process.poll() is None, 'TCP connect did not block'
        time.sleep(max(0, 3.7 - (time.monotonic() - start)))
        process.terminate(); process.wait(timeout=0.5)
        elapsed = time.monotonic() - start
        assert elapsed <= 5 and process.poll() is not None
        print(f'tcp_hang: reaped=True elapsed={elapsed:.3f}s queued_peers={len(filling)}')
    finally:
        if process is not None:
            if process.poll() is None:
                process.kill(); process.wait()
            if process.stdout is not None:
                process.stdout.close()
        for sock in filling:
            sock.close()
        listener.close()


async def cancellation_probe(label):
    child = await asyncio.create_subprocess_exec(
        sys.executable, '-B', '-c', 'import time; print("ready",flush=True); time.sleep(30)',
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL)
    assert child.stdout is not None and await asyncio.wait_for(child.stdout.readline(), 2) == b'ready\n'

    async def supervised():
        try:
            await child.wait()
        finally:
            if child.returncode is None:
                child.terminate()
                try:
                    await asyncio.wait_for(child.wait(), 0.5)
                except asyncio.TimeoutError:
                    child.kill()
                    await child.wait()

    task = asyncio.create_task(supervised())
    await asyncio.sleep(0)
    start = time.monotonic()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    elapsed = time.monotonic() - start
    assert child.returncode is not None and elapsed <= 5
    print(f'{label}_simulation: reaped=True elapsed={elapsed:.3f}s')


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--child':
        child(sys.argv[2], int(sys.argv[3]))
    else:
        probe('dns'); probe('auth'); tcp_probe()
        asyncio.run(cancellation_probe('task_cancel'))
        asyncio.run(cancellation_probe('shutdown_cancel'))
        print('limitations: synthetic peers, no production supervisor, packet capture or HTTP cancellation')
