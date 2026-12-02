"""SPIKE-001: thread timeout negative control and TLS stall process cleanup.

Run: .venv/bin/python -B tests/spike_tls_compare.py
This synthetic loopback fixture does not establish a full production guarantee.
"""
import asyncio
import socket
import subprocess
import sys
import threading
import time

from spike_connection_deadline import cancellation_probe


def thread_negative_control():
    client, peer = socket.socketpair()
    entered = threading.Event()
    exited = threading.Event()

    def blocked():
        try:
            entered.set()
            assert client.recv(1) == b''
        finally:
            client.close()
            exited.set()

    worker = threading.Thread(target=blocked)
    worker.start()
    try:
        assert entered.wait(1)
        worker.join(0.2)
        assert worker.is_alive() and not exited.is_set()
        print('thread_timeout: worker_still_running=True')
    finally:
        peer.close()
        worker.join(2)
    assert exited.is_set() and not worker.is_alive()
    print('thread_cleanup: worker_stopped=True')


def tls_stall():
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(('127.0.0.1', 0))
    listener.listen(1)
    listener.settimeout(3)
    program = (
        'import psycopg,sys; '
        'psycopg.connect(host="localhost",hostaddr="127.0.0.1",'
        'port=int(sys.argv[1]),dbname="synthetic",user="synthetic",'
        'password="synthetic",sslmode="verify-full",gssencmode="disable",'
        'connect_timeout=10)'
    )
    started = time.monotonic()
    worker = subprocess.Popen(
        [sys.executable, '-B', '-c', program, str(listener.getsockname()[1])],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, close_fds=True,
    )
    peer = None
    try:
        peer, _ = listener.accept()
        peer.settimeout(2)
        request = peer.recv(8)
        assert request == b'\x00\x00\x00\x08\x04\xd2\x16\x2f', 'expected SSLRequest'
        assert worker.poll() is None
        time.sleep(max(0, 3.7 - (time.monotonic() - started)))
        worker.terminate()
        worker.wait(timeout=0.5)
        assert peer.recv(1) == b'', 'peer did not observe socket closure'
        elapsed = time.monotonic() - started
        assert elapsed <= 5 and worker.poll() is not None
        print(f'tls_stall: elapsed={elapsed:.3f}s child_reaped=True peer_eof=True')
    finally:
        if worker.poll() is None:
            worker.kill()
            worker.wait()
        if peer is not None:
            peer.close()
        listener.close()


async def async_tls_stall():
    import psycopg

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(('127.0.0.1', 0))
    listener.listen(1)
    listener.settimeout(3)
    peer_ready = threading.Event()
    peer_finished = threading.Event()
    observed = []

    def peer_fixture():
        try:
            peer, _ = listener.accept()
            with peer:
                peer.settimeout(4)
                observed.append(peer.recv(8) == b'\x00\x00\x00\x08\x04\xd2\x16\x2f')
                peer_ready.set()
                observed.append(peer.recv(1) == b'')
        except OSError:
            observed.append(False)
        finally:
            peer_finished.set()
            listener.close()

    port = listener.getsockname()[1]
    thread = threading.Thread(target=peer_fixture)
    thread.start()
    started = time.monotonic()
    task = asyncio.create_task(psycopg.AsyncConnection.connect(
        host='localhost', hostaddr='127.0.0.1', port=port,
        dbname='synthetic', user='synthetic', password='synthetic',
        sslmode='verify-full', gssencmode='disable', connect_timeout=10,
    ))
    try:
        assert await asyncio.to_thread(peer_ready.wait, 3), 'TLS fixture was not reached'
        task.cancel()
        try:
            await asyncio.wait_for(task, 2)
            raise AssertionError('cancelled connection unexpectedly succeeded')
        except asyncio.CancelledError:
            pass
        assert await asyncio.to_thread(peer_finished.wait, 3), 'TLS peer did not finish'
        thread.join(0.5)
        elapsed = time.monotonic() - started
        assert observed == [True, True] and not thread.is_alive() and elapsed <= 5
        print(f'async_tls_cancel: elapsed={elapsed:.3f}s task_done={task.done()} peer_eof=True')
    finally:
        if not task.done():
            task.cancel()
            try:
                await asyncio.wait_for(task, 2)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
        listener.close()
        thread.join(5)
        assert not thread.is_alive()


if __name__ == '__main__':
    thread_negative_control()
    asyncio.run(cancellation_probe('async_task_cancel'))
    asyncio.run(async_tls_stall())
    tls_stall()
