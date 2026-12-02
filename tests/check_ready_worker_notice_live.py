"""Controlled libpq NoticeResponse/ErrorResponse leak probe (no real PG).

Run: .venv/bin/python -B tests/check_worker_notice_live.py
The peer only implements enough TLS/PostgreSQL startup to send synthetic
diagnostics.  It does not authenticate a real server or execute SQL.
"""
import asyncio
import base64
import datetime
import hashlib
import hmac
import ipaddress
import json
import logging
from pathlib import Path
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading

from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from dataflow_manager.security.ready_supervisor import ReadyCheckSupervisor


MARKER = 'synthetic_sensitive_notice_f24b763e'


def frame(kind, payload):
    return kind + struct.pack('!I', len(payload) + 4) + payload


def diagnostics(kind):
    severity, code = (b'NOTICE', b'00000') if kind == b'N' else (b'FATAL', b'28P01')
    payload = b'S' + severity + b'\0V' + severity + b'\0C' + code + b'\0M' + MARKER.encode() + b'\0\0'
    return frame(kind, payload)


def receive_message(peer):
    kind = peer.recv(1)
    assert kind
    header = peer.recv(4)
    assert len(header) == 4
    remaining = struct.unpack('!I', header)[0] - 4
    data = b''
    while remaining:
        part = peer.recv(remaining)
        assert part
        data += part
        remaining -= len(part)
    return kind, data


def run():
    now = datetime.datetime.now(datetime.timezone.utc)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'fixture.invalid')])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
            .add_extension(x509.SubjectAlternativeName([
                x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), False)
            .sign(key, hashes.SHA256()))
    with tempfile.TemporaryDirectory(prefix='notice_probe_', dir='tests') as tmp:
        ca = Path(tmp) / 'ca.pem'
        private_key = Path(tmp) / 'server.key'
        ca.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        private_key.write_bytes(key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
        private_key.chmod(0o600)
        listener = socket.socket()
        listener.bind(('127.0.0.1', 0))
        listener.listen(2)
        listener.settimeout(8)
        port = listener.getsockname()[1]
        attempts = []
        server_stages = []

        def serve():
            try:
                for attempt in range(2):
                    conn, _ = listener.accept()
                    with conn:
                        conn.settimeout(5)
                        assert conn.recv(8) == struct.pack('!II', 8, 80877103)
                        conn.sendall(b'S')
                        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                        context.load_cert_chain(ca, private_key)
                        with context.wrap_socket(conn, server_side=True) as peer:
                            startup = peer.recv(8192)
                            assert len(startup) > 8
                            attempts.append(True)
                            server_stages.append('startup')
                            # Initiate SCRAM so libpq's require_auth gate accepts
                            # the actual authentication mechanism, then send a
                            # controlled notice and rejection after client proof.
                            peer.sendall(frame(b'R', struct.pack('!I', 10) + b'SCRAM-SHA-256\0\0'))
                            kind, initial = receive_message(peer)
                            assert kind == b'p' and initial.startswith(b'SCRAM-SHA-256\0')
                            server_stages.append('sasl_initial')
                            client_first = initial.split(b'\0', 1)[1][4:]
                            assert client_first.startswith((b'n,,', b'y,,'))
                            client_first_bare = client_first[3:]
                            nonce = client_first.split(b'r=', 1)[1].split(b',', 1)[0]
                            salt = b'test-salt'
                            first = b'r=' + nonce + b'servernonce,s=' + base64.b64encode(salt) + b',i=4096'
                            peer.sendall(frame(b'R', struct.pack('!I', 11) + first))
                            kind, client_final = receive_message(peer)
                            assert kind == b'p'
                            server_stages.append('sasl_response')
                            client_final_no_proof = client_final.rsplit(b',p=', 1)[0]
                            auth = client_first_bare + b',' + first + b',' + client_final_no_proof
                            salted = hashlib.pbkdf2_hmac('sha256', b'synthetic_password', salt, 4096)
                            server_key = hmac.digest(salted, b'Server Key', 'sha256')
                            signature = base64.b64encode(hmac.digest(server_key, auth, 'sha256'))
                            auth_ok = frame(b'R', struct.pack('!I', 12) + b'v=' + signature) + frame(b'R', struct.pack('!I', 0))
                            if attempt == 0:
                                statuses = b''.join(frame(b'S', name + b'\0' + value + b'\0') for name, value in (
                                    (b'server_version', b'14.17'), (b'client_encoding', b'UTF8'),
                                    (b'DateStyle', b'ISO, MDY'), (b'integer_datetimes', b'on'),
                                    (b'standard_conforming_strings', b'on')))
                                peer.sendall(auth_ok + statuses + frame(b'Z', b'I'))
                                assert peer.recv(8192)  # synthetic control query; no real SQL server
                                peer.sendall(diagnostics(b'N') + diagnostics(b'E') + frame(b'Z', b'I'))
                            else:
                                peer.sendall(auth_ok + diagnostics(b'N') + diagnostics(b'E'))
                            server_stages.append('diagnostics_sent')
                            try:
                                peer.recv(1024)
                            except (TimeoutError, ssl.SSLError, OSError):
                                pass
            except Exception as error:
                server_stages.append('peer_error_' + type(error).__name__)
            finally:
                listener.close()

        thread = threading.Thread(target=serve)
        thread.start()
        fernet_key = Fernet.generate_key()
        payload = json.dumps({'host': '127.0.0.1', 'port': port, 'database': 'synthetic',
            'username': 'synthetic', 'token': Fernet(fernet_key).encrypt(b'synthetic_password').decode(),
            'fernet_key': fernet_key.decode(), 'ca_file': str(ca.resolve()),
            'policy': [{'host': '127.0.0.1', 'ports': [port], 'cidrs': ['127.0.0.1/32']}]}).encode()
        try:
            # Positive control is a raw psycopg client with identical TLS/auth;
            # its child prints only booleans and captures any notices in stderr.
            # No exception message, notice or payload is written to our output.
            control_code = '''import psycopg,sys
seen=[]
try:
 conn=psycopg.connect(host="127.0.0.1",hostaddr="127.0.0.1",port=int(sys.argv[1]),dbname="synthetic",user="synthetic",password="synthetic_password",sslmode="verify-full",sslrootcert=sys.argv[2],gssencmode="disable",require_auth="scram-sha-256")
 conn.add_notice_handler(lambda diag: seen.append("synthetic_sensitive_notice_f24b763e" in diag.message_primary))
 conn.execute("SELECT 1")
except psycopg.Error as e:
 text = str(e)
 flags = [s for s in ("authentication", "password", "SCRAM", "protocol", "server closed", "connection") if s in text]
 print("type=" + type(e).__name__ + ";sqlstate=" + str(e.sqlstate) + ";flags=" + ",".join(flags) + ";notice=" + str(seen == [True]) + ";marker=" + str("synthetic_sensitive_notice_f24b763e" in text))
else:
 raise SystemExit(2)
'''
            direct = subprocess.run([sys.executable, '-B', '-c', control_code, str(port), str(ca.resolve())],
                                    capture_output=True, timeout=7)
            assert direct.returncode == 0 and direct.stdout.strip().endswith(b';notice=True;marker=True'), (
                f'driver positive control failed: stdout={direct.stdout!r}, '
                f'stderr_bytes={len(direct.stderr)}, attempts={len(attempts)}, stages={server_stages!r}')
            notice_seen = True

            async def supervised():
                supervisor = ReadyCheckSupervisor(limit=1)
                await supervisor.start()
                try:
                    async with supervisor.admit() as admission:
                        return await admission.run(payload)
                finally:
                    await supervisor.shutdown()

            records = []
            class Capture(logging.Handler):
                def emit(self, record):
                    records.append(self.format(record))
            handler = Capture()
            logging.getLogger().addHandler(handler)
            try:
                output = asyncio.run(supervised())
            finally:
                logging.getLogger().removeHandler(handler)
            assert json.loads(output) == {'status': 'failed', 'error_category': 'unknown_error'}
            assert MARKER.encode() not in output and all(MARKER not in line for line in records)
            thread.join(5)
            assert not thread.is_alive() and attempts == [True, True]
            print(f'PASS synthetic libpq error and notice positive controls; notice_seen={notice_seen}; '
                  'supervised JSON/logs redacted')
        finally:
            thread.join(8)
            assert not thread.is_alive()


if __name__ == '__main__':
    run()
