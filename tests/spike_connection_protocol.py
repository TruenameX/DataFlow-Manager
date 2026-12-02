"""Reproducible, partial SPIKE-001/003 probes; *not* integration acceptance.

Run directly: .venv/bin/python -B tests/spike_connection_protocol.py
Uses an ephemeral loopback listener and temporary synthetic certificates only.
The PostgreSQL wire peer is a stub, not a real PostgreSQL server.
"""
from __future__ import annotations

import datetime
import ipaddress
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import psycopg
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def process_probes() -> None:
    program = (
        "import signal,sys,time; "
        "signal.signal(signal.SIGTERM,signal.SIG_IGN if sys.argv[1]=='cleanup_stall' "
        "else signal.SIG_DFL); print('ready',flush=True); time.sleep(30)"
    )
    for mode in ("startup_delay", "simulated_dns_stall", "cleanup_stall"):
        start = time.monotonic()
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", program, mode],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, close_fds=True,
        )
        try:
            assert process.stdout is not None
            assert process.stdout.readline().strip() == "ready"
            time.sleep(max(0, 3.8 - (time.monotonic() - start)))
            process.terminate()
            forced = False
            try:
                process.wait(timeout=0.4)
            except subprocess.TimeoutExpired:
                forced = True
                process.kill()
                process.wait(timeout=0.5)
            print(f"{mode}: exited={process.poll() is not None} forced={forced} "
                  f"elapsed={time.monotonic() - start:.3f}s")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            if process.stdout is not None:
                process.stdout.close()


def tls_probes() -> None:
    now = datetime.datetime.now(datetime.timezone.utc)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "synthetic.test")])
    certificate = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
        .add_extension(x509.SubjectAlternativeName([
            x509.DNSName("synthetic.test"),
            x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
        ]), False).sign(key, hashes.SHA256())
    )
    with tempfile.TemporaryDirectory(prefix="spike_tls_", dir="tests") as tmp:
        path = Path(tmp)
        cert = path / "cert.pem"
        private_key = path / "key.pem"
        cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
        private_key.write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        ))
        private_key.chmod(0o600)
        for host in ("synthetic.test", "wrong.test", "127.0.0.1"):
            listener = socket.socket()
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            listener.settimeout(5)
            port = listener.getsockname()[1]
            observed: list[bool] = []

            def serve() -> None:
                try:
                    connection, _ = listener.accept()
                    connection.settimeout(4)
                    with connection:
                        connection.recv(8)
                        connection.sendall(b"S")
                        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                        context.load_cert_chain(cert, private_key)
                        with context.wrap_socket(connection, server_side=True) as peer:
                            observed.append(len(peer.recv(8192)) > 8)
                            messages = (
                                (b"R", struct.pack("!I", 0)),
                                (b"S", b"server_version\x0014.17\x00"),
                                (b"S", b"client_encoding\x00UTF8\x00"),
                                (b"S", b"DateStyle\x00ISO, MDY\x00"),
                                (b"S", b"integer_datetimes\x00on\x00"),
                                (b"S", b"standard_conforming_strings\x00on\x00"),
                                (b"K", struct.pack("!II", 42, 123)),
                                (b"Z", b"I"),
                            )
                            for kind, payload in messages:
                                peer.sendall(kind + struct.pack("!I", len(payload) + 4) + payload)
                            observed.append(peer.recv(8192) == b"X\x00\x00\x00\x04")
                except (ssl.SSLError, OSError, TimeoutError):
                    pass
                finally:
                    listener.close()

            thread = threading.Thread(target=serve)
            thread.start()
            success = False
            try:
                conn = psycopg.connect(
                    host=host, hostaddr="127.0.0.1", port=port, dbname="synthetic",
                    user="synthetic", password="synthetic", sslmode="verify-full",
                    sslrootcert=str(cert), gssencmode="disable", connect_timeout=3,
                    autocommit=True,
                )
                success = True
                conn.close()
            except psycopg.OperationalError:
                pass
            thread.join(5)
            print(f"tls host={host} success={success} startup_and_terminate={observed} "
                  f"peer_exited={not thread.is_alive()}")
            assert not thread.is_alive()
            assert success == (host != "wrong.test")
            if success:
                assert observed == [True, True]


if __name__ == "__main__":
    process_probes()
    tls_probes()
