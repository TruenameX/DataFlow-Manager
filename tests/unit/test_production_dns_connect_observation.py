"""Production-worker DNS policy acceptance on controlled macOS loopback peers.

Python resolver answers are controlled; dyld observes real libc connect calls.
This is process-scoped observation, not kernel capture or a real DNS server.
Set DFM_DNS_EVIDENCE to persist sanitized evidence; no credentials are saved.
"""
import asyncio
from datetime import datetime, timedelta, timezone
import errno
import ipaddress
import json
import os
from pathlib import Path
import shlex
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading

import pytest
from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from dataflow_manager.security.ready_supervisor import ReadyCheckSupervisor

ROOT = Path(__file__).resolve().parents[2]
HOST = "controlled-dns.test"


def _certificates(temp):
    now = datetime.now(timezone.utc)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DNS acceptance synthetic CA")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
          .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=1))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .sign(ca_key, hashes.SHA256()))
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST),
                           x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
                           x509.IPAddress(ipaddress.IPv6Address("::ffff:127.0.0.1"))]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    for name, data in (("ca.pem", ca.public_bytes(serialization.Encoding.PEM)),
                       ("server.pem", cert.public_bytes(serialization.Encoding.PEM)),
                       ("server.key", key.private_bytes(serialization.Encoding.PEM,
                        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))):
        fd = os.open(temp / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(temp / "server.pem", temp / "server.key")
    return context


def _exact(sock, count):
    result = b""
    while len(result) < count:
        piece = sock.recv(count - len(result))
        if not piece:
            return result
        result += piece
    return result


def test_production_policy_connects_observed_by_dyld(monkeypatch):
    if sys.platform != "darwin":
        pytest.skip("requires macOS dyld interposition")
    original = asyncio.create_subprocess_exec
    evidence = {"scope": "macOS process-scoped dyld + real loopback TCP/TLS; controlled Python resolver",
                "timestamp": datetime.now(timezone.utc).isoformat(), "cases": [], "status": "NOT RUN"}
    with tempfile.TemporaryDirectory(prefix="dns_policy_observe_", dir=ROOT / "tests") as directory:
        temp = Path(directory)
        context = _certificates(temp)
        dylib, trace = temp / "probe.dylib", temp / "trace"
        trace.touch(mode=0o600)
        subprocess.run(["/usr/bin/clang", "-dynamiclib", "-o", str(dylib),
                        str(ROOT / "tests/dns_policy_production_probe.c")], check=True, capture_output=True)
        (temp / "sitecustomize.py").write_text('''import json, os, socket
_original = socket.getaddrinfo
_calls = 0
def controlled(host, port, *args, **kwargs):
    global _calls
    if host not in ("controlled-dns.test", "wrong-name.test"):
        return _original(host, port, *args, **kwargs)
    _calls += 1
    mode = os.environ["DFM_DNS_MODE"]
    def v4(addr): return (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (addr, port))
    def v6(addr): return (socket.AF_INET6, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (addr, port, 0, 0))
    if mode == "mixed": records = [v4("127.0.0.1"), v6("::1")]
    elif mode in ("mapped", "mapped_denied"): records = [v6("::ffff:127.0.0.1")]
    elif mode == "mixed_mapped": records = [v4("127.0.0.1"), v6("::ffff:127.0.0.2")]
    elif mode == "rebinding": records = [v4("127.0.0.1")] if _calls == 1 else [v6("::1")]
    else: records = [v4("127.0.0.1")]
    with open(os.environ["DFM_DNS_TRACE"], "a") as f:
        f.write("controlled_resolve " + json.dumps({"pid":os.getpid(), "host":host, "mode":mode,
               "call":_calls, "answers":[r[4][0] for r in records]}) + "\\n")
    return records
socket.getaddrinfo = controlled
''')
        state = {"mode": "allowed"}
        bootstrap, wrapper = temp / "launcher.py", temp / "python_wrapper"

        async def instrumented_spawn(*args, **kwargs):
            if "dataflow_manager.security.check_launcher" in args:
                wrapper.write_text("#!/bin/sh\nexport PYTHONPATH=" + shlex.quote(str(temp)) +
                    "\nexport DYLD_INSERT_LIBRARIES=" + shlex.quote(str(dylib)) +
                    "\nexport DFM_DNS_TRACE=" + shlex.quote(str(trace)) +
                    "\nexport DFM_DNS_MODE=" + shlex.quote(state["mode"]) +
                    "\nexec " + shlex.quote(sys.executable) + " \"$@\"\n")
                wrapper.chmod(0o700)
                bootstrap.write_text("import runpy, sys\n" + f"sys.executable = {str(wrapper)!r}\n" +
                                     "runpy.run_module('dataflow_manager.security.check_launcher', run_name='__main__')\n")
                args = (sys.executable, "-B", str(bootstrap))
            return await original(*args, **kwargs)

        monkeypatch.setattr(asyncio, "create_subprocess_exec", instrumented_spawn)

        async def exercise():
            allowed, denied = socket.socket(), socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
            allowed.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            allowed.bind(("127.0.0.1", 0))
            port = allowed.getsockname()[1]
            allowed.listen(10)
            allowed.settimeout(4)
            denied.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            denied.bind(("::1", port))
            denied.listen(10)
            denied.setblocking(False)
            key = Fernet.generate_key()
            token = Fernet(key).encrypt(b"synthetic-password").decode()

            async def run_case(mode, *, host=HOST, permit=True, cidrs=None, policy=True,
                               policy_host=None, policy_port=None):
                state["mode"] = mode
                trace.write_text("")
                case = {"mode": mode, "host": host, "port": port,
                        "expected_policy": "allow_pinned" if permit else "deny_no_connect",
                        "cidrs": cidrs or ["127.0.0.1/32"], "policy_host": policy_host or host,
                        "policy_port": policy_port or port, "applicable_policy": policy, "status": "RUNNING"}
                evidence["cases"].append(case)
                peer = {"accepted": False, "startup_received": False, "tls_handshake": False}
                def serve():
                    try:
                        conn, remote = allowed.accept()
                        with conn:
                            conn.settimeout(4)
                            peer.update(accepted=True, remote=list(remote), destination=list(conn.getsockname()))
                            assert _exact(conn, 8) == struct.pack("!II", 8, 80877103)
                            conn.sendall(b"S")
                            with context.wrap_socket(conn, server_side=True) as tls:
                                peer["tls_handshake"] = True
                                length = _exact(tls, 4)
                                if not length:
                                    peer["eof_before_startup"] = True
                                    return
                                size = struct.unpack("!I", length)[0]
                                assert 8 <= size <= 65536
                                assert len(_exact(tls, size - 4)) == size - 4
                                peer["startup_received"] = True
                                # Synthetic authentication rejection, no SQL or credential exchange.
                                error = b"SFATAL\0C28P01\0Msynthetic rejection\0\0"
                                tls.sendall(b"E" + struct.pack("!I", len(error) + 4) + error)
                    except ssl.SSLError as error:
                        peer["tls_alert"] = error.reason
                    except Exception as error:
                        peer["error"] = type(error).__name__
                thread = threading.Thread(target=serve) if permit else None
                if thread:
                    thread.start()
                sup = ReadyCheckSupervisor(limit=1)
                try:
                    await sup.start()
                    slot = sup._slots[0]
                    worker = slot.ready_pid
                    case["worker_pid"] = worker
                    case["launcher_pid"], case["anchor_pgid"] = slot.process.pid, slot.anchor.pid
                    payload = json.dumps({"host": host, "port": port, "database": "synthetic", "username": "synthetic",
                        "token": token, "fernet_key": key.decode(), "ca_file": str(temp / "ca.pem"),
                        "policy": [{"host": case["policy_host"], "ports": [case["policy_port"]],
                                    "cidrs": case["cidrs"]}] if policy else []}).encode()
                    async with sup.admit() as admission:
                        assert admission._pid == worker
                        case["result"] = json.loads(await admission.run(payload))
                    with pytest.raises(ProcessLookupError):
                        os.kill(worker, 0)
                finally:
                    await sup.shutdown()
                    if thread:
                        await asyncio.to_thread(thread.join, 5)
                        assert not thread.is_alive()
                    case["peer"] = peer
                    case["trace"] = trace.read_text().splitlines()
                    for slot in sup._slots:
                        assert slot.process.returncode is not None and slot.anchor.returncode is not None
                        with pytest.raises(ProcessLookupError):
                            os.killpg(slot.anchor.pid, 0)
                    # Constructor events include replenished workers as well.
                    for line in case["trace"]:
                        if line.startswith("probe_loaded "):
                            with pytest.raises(ProcessLookupError):
                                os.kill(int(line.split()[1]), 0)
                    case["owned_processes_and_group_absent"] = True
                events = case["trace"]
                assert f"probe_loaded {worker}" in events
                # libpq may pass numeric hostaddr to getaddrinfo for parsing.
                # No symbolic resolution is allowed after policy validation.
                numeric_resolutions = [line.split()[2] for line in events
                                       if line.startswith(f"libpq_resolve {worker} ")]
                for name in numeric_resolutions:
                    address = ipaddress.ip_address(name)  # Reject every symbolic name.
                    assert (getattr(address, "ipv4_mapped", None) or address) == ipaddress.ip_address("127.0.0.1")
                case["libpq_numeric_resolutions"] = numeric_resolutions
                calls = [json.loads(line.split(" ", 1)[1]) for line in events if line.startswith("controlled_resolve ")]
                connects = [line.split() for line in events if line.startswith("connect ")]
                assert all(int(call[1]) == worker for call in connects)
                case["resolver_calls"] = calls
                case["connects"] = [{"pid":int(c[1]), "address":c[2], "port":int(c[3]),
                                     "returncode":int(c[4]), "errno":int(c[5])} for c in connects]
                if host in (HOST, "wrong-name.test") and policy and case["policy_port"] == port:
                    assert len(calls) == 1 and calls[0]["pid"] == worker and calls[0]["call"] == 1
                else:
                    assert calls == []
                if permit:
                    assert len(connects) == 1
                    assert connects[0][2:4] == ["127.0.0.1", str(port)]
                    assert int(connects[0][4]) == 0 or int(connects[0][5]) == errno.EINPROGRESS
                    assert peer["accepted"] and peer["destination"] == ["127.0.0.1", port]
                    assert "error" not in peer
                    if host == "wrong-name.test":
                        assert not peer["startup_received"]
                        assert peer.get("tls_alert") or peer.get("eof_before_startup")
                    else:
                        assert peer["tls_handshake"] and peer["startup_received"]
                    assert case["result"]["status"] == "failed"  # Deliberate auth rejection, or wrong TLS name.
                else:
                    assert connects == []
                    assert case["result"] == {"status":"failed", "error_category":"network_policy_denied"}
                    with pytest.raises(TimeoutError):
                        await asyncio.wait_for(asyncio.get_running_loop().sock_accept(denied), .05)
                    allowed.setblocking(False)
                    with pytest.raises(BlockingIOError):
                        allowed.accept()
                    allowed.settimeout(4)
                case["status"] = "PASS"
            try:
                await run_case("allowed")
                await run_case("mixed", permit=False)
                await run_case("rebinding")
                await run_case("rebinding", host="wrong-name.test")
                await run_case("mapped")
                await run_case("mapped_denied", permit=False, cidrs=["127.0.0.2/32"])
                await run_case("mixed_mapped", permit=False)
                await run_case("literal_allowed", host="127.0.0.1")
                await run_case("literal_mapped", host="::ffff:127.0.0.1")
                await run_case("literal_mapped_denied", host="::ffff:127.0.0.1", permit=False, cidrs=["127.0.0.2/32"])
                await run_case("literal_denied", host="::1", permit=False)
                await run_case("no_policy", permit=False, policy=False)
                await run_case("unlisted_host", host="unlisted.test", policy_host=HOST, permit=False)
                await run_case("unlisted_port", policy_port=1024 if port != 1024 else 1025, permit=False)
            finally:
                allowed.close()
                denied.close()
                assert allowed.fileno() == denied.fileno() == -1
                # The exact fixture port can be reclaimed after closure. TCP
                # TIME_WAIT is harmless; SO_REUSEADDR never masks a live listener.
                for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
                    with socket.socket(family, socket.SOCK_STREAM) as probe:
                        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                        probe.bind((address, port))
                evidence["listeners_closed_and_port_reclaimed"] = True
        try:
            asyncio.run(exercise())
            evidence["status"] = "PASS"
        except BaseException as error:
            evidence["status"] = "FAIL"
            for case in evidence["cases"]:
                if case["status"] == "RUNNING":
                    case["status"] = "FAIL"
                    case["failure_type"] = type(error).__name__
            raise
        finally:
            destination = os.environ.get("DFM_DNS_EVIDENCE")
            if destination:
                Path(destination).write_text(json.dumps(evidence, indent=2) + "\n")
    print("production DNS/IP: mixed/rebinding/mapped and TLS name controls PASS; owned groups/listeners cleaned")
