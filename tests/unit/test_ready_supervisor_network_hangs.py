"""Controlled network hangs through the production supervisor and worker.

The TLS peer is synthetic and no service database/HTTP endpoint is involved.
These tests complement, rather than claim completion of, SPIKE-001.
"""
import asyncio
import json
import os
from pathlib import Path
import socket
import ssl
import struct
import subprocess
import threading

import pytest
from cryptography.fernet import Fernet
from dataflow_manager.security.check_supervisor import SupervisorDeadline
from dataflow_manager.security.ready_supervisor import ReadyCheckSupervisor

TARGET = Path(__file__).resolve().parents[1] / "spike003_86d346a49a7e493a8e200143e77f401d"


def payload(port, ca_file=None):
    key = Fernet.generate_key()
    return json.dumps({"host": "127.0.0.1", "port": port, "database": "synthetic",
        "username": "synthetic", "token": Fernet(key).encrypt(b"synthetic-password").decode(),
        "fernet_key": key.decode(), "ca_file": str(ca_file or (TARGET / "ca.pem").resolve()),
        "policy": [{"host": "127.0.0.1", "ports": [port], "cidrs": ["127.0.0.1/32"]}]}).encode()


def _read_exact(sock, count):
    result = b""
    while len(result) < count:
        chunk = sock.recv(count - len(result))
        if not chunk:
            raise RuntimeError("premature EOF")
        result += chunk
    return result


def test_production_worker_authentication_hang_closes_tls_peer(tmp_path, monkeypatch):
    # A dated certificate must not turn an authentication-hang test into a
    # TLS-rejection test. Reuse the live harness's fresh synthetic trust pair.
    monkeypatch.syspath_prepend(str(TARGET.parent))
    from e2e_concurrent_snapshot import write_ephemeral_tls
    ca, certificate, private_key = write_ephemeral_tls(tmp_path / "tls")

    async def exercise():
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(8)
        reached, eof = threading.Event(), threading.Event()
        failures = []

        def peer():
            try:
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(8)
                    assert _read_exact(conn, 8) == struct.pack("!II", 8, 80877103)
                    conn.sendall(b"S")
                    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    context.load_cert_chain(certificate, private_key)
                    with context.wrap_socket(conn, server_side=True) as stream:
                        size = struct.unpack("!I", _read_exact(stream, 4))[0]
                        assert 8 <= size <= 65536
                        _read_exact(stream, size - 4)
                        mechanisms = struct.pack("!I", 10) + b"SCRAM-SHA-256\0\0"
                        stream.sendall(b"R" + struct.pack("!I", len(mechanisms) + 4) + mechanisms)
                        assert _read_exact(stream, 1) == b"p"
                        length = struct.unpack("!I", _read_exact(stream, 4))[0]
                        _read_exact(stream, length - 4)
                        reached.set()
                        assert stream.recv(1) == b""
                        eof.set()
            except Exception as error:
                failures.append(type(error).__name__)
            finally:
                listener.close()

        thread = threading.Thread(target=peer)
        thread.start()
        supervisor = ReadyCheckSupervisor(limit=1)
        try:
            await supervisor.start()
            admission = supervisor.admit()
            worker = admission._pid
            started = asyncio.get_running_loop().time()
            async with admission:
                task = asyncio.create_task(admission.run(payload(listener.getsockname()[1], ca)))
                assert await asyncio.to_thread(reached.wait, 3), "SCRAM initial response was not observed"
                with pytest.raises(SupervisorDeadline):
                    await task
            elapsed = asyncio.get_running_loop().time() - started
            assert elapsed < 5
            assert await asyncio.to_thread(eof.wait, 2)
            with pytest.raises(ProcessLookupError):
                os.kill(worker, 0)
            assert not failures
            print(f"auth_hang: elapsed={elapsed:.3f}s; worker_reaped=yes; TLS_peer_eof=yes")
        finally:
            await supervisor.shutdown()
            listener.close()
            await asyncio.to_thread(thread.join, 9)
            assert not thread.is_alive()
    asyncio.run(exercise())


def test_production_worker_tcp_backlog_hang_reaped():
    async def exercise():
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        fillers = []
        saturated = False
        for _ in range(32):
            candidate = socket.socket()
            candidate.settimeout(0.2)
            try:
                candidate.connect(("127.0.0.1", port))
                fillers.append(candidate)
            except TimeoutError:
                candidate.close()
                saturated = True
                break
        assert saturated, "positive control did not demonstrate TCP backlog saturation"
        supervisor = ReadyCheckSupervisor(limit=1)
        try:
            await supervisor.start()
            admission = supervisor.admit()
            worker = admission._pid
            started = asyncio.get_running_loop().time()
            async with admission:
                task = asyncio.create_task(admission.run(payload(port)))
                observed = False
                while asyncio.get_running_loop().time() - started < 1.5:
                    probe = await asyncio.to_thread(subprocess.run,
                        ["/usr/sbin/lsof", "-nP", "-a", "-p", str(worker), "-iTCP"],
                        capture_output=True, timeout=2)
                    if b"SYN_SENT" in probe.stdout:
                        observed = True
                        break
                    await asyncio.sleep(0.02)
                assert observed, "did not observe owned worker in TCP SYN_SENT"
                with pytest.raises(SupervisorDeadline):
                    await task
            elapsed = asyncio.get_running_loop().time() - started
            assert elapsed < 5
            with pytest.raises(ProcessLookupError):
                os.kill(worker, 0)
            print(f"tcp_hang: elapsed={elapsed:.3f}s; owned_worker_SYN_SENT=yes; worker_reaped=yes")
        finally:
            await supervisor.shutdown()
            for sock in fillers:
                sock.close()
            listener.close()
    asyncio.run(exercise())
