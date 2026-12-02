"""Controlled HTTP PATCH/DELETE races with saved snapshots and real PG18/PG14.

Only UUID-named sources, a private policy/key and directly owned processes are
created. A local TLS-terminating proxy holds each admitted worker's SSLRequest,
then validates the upstream PG14 TLS connection and records only PostgreSQL
frontend message types. Authentication frame contents are never logged.
"""
import concurrent.futures
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import select
import socket
import ssl
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import psycopg
from cryptography.fernet import Fernet
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from dataflow_manager.security.secret_file import read_secret_file

import e2e_pg18_pg14 as base
from target_sql_log import has_sql_event, verify_logging_controls
from postgres_frontend_frames import FrontendFrames

ROOT, BASE, TARGET = base.ROOT, base.BASE, base.TARGET
require = base.require


class Proxy:
    def __init__(self, destination, ca_path, server_cert, server_key):
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(10)
        self.listener.settimeout(.2)
        self.port = self.listener.getsockname()[1]
        self.destination = destination
        self.ca_path, self.server_cert, self.server_key = ca_path, server_cert, server_key
        self.stopping = threading.Event()
        self.reached = threading.Event()
        self.release = threading.Event()
        self.armed = False
        self.count = 0
        self.errors = []
        self.frames = []
        self.lock = threading.Lock()
        self.threads = []
        self.server = threading.Thread(target=self.accept, daemon=True)
        self.server.start()

    def arm(self):
        with self.lock:
            self.reached.clear()
            self.release.clear()
            self.armed = True

    def accept(self):
        while not self.stopping.is_set():
            try:
                client, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with self.lock:
                self.count += 1
                held, self.armed = self.armed, False
            thread = threading.Thread(target=self.forward, args=(client, held), daemon=True)
            self.threads.append(thread)
            thread.start()

    def forward(self, client, held):
        server = None
        upstream = None
        inbound = None
        def record_frame(kind):
            with self.lock:
                self.frames.append(kind)
        parser = FrontendFrames(record_frame)
        try:
            client.settimeout(4)
            message = b""
            while len(message) < 8:
                chunk = client.recv(8 - len(message))
                require(bool(chunk), "PROXY_EOF")
                message += chunk
            require(message == b"\x00\x00\x00\x08\x04\xd2\x16\x2f", "SSL_REQUEST")
            if held:
                self.reached.set()
                require(self.release.wait(1.5), "PROXY_RELEASE_TIMEOUT")
            # Termination is test-only, using the same fixture identity that
            # the real worker verifies; independently verify PG14 upstream.
            client.sendall(b"S")
            downstream_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            downstream_context.load_cert_chain(self.server_cert, self.server_key)
            inbound = downstream_context.wrap_socket(client, server_side=True)
            upstream = socket.create_connection(self.destination, timeout=3)
            upstream.sendall(message)
            require(upstream.recv(1) == b"S", "UPSTREAM_TLS_REQUIRED")
            context = ssl.create_default_context(cafile=str(self.ca_path))
            server = context.wrap_socket(upstream, server_hostname="127.0.0.1")
            inbound.settimeout(2)
            server.settimeout(2)
            # One thread drives both TLS channels so reads cannot hold an SSL
            # lock while the reverse direction needs to write. Record only
            # frontend frame types; payload bytes are transient and never logged.
            end = time.monotonic() + 8
            while time.monotonic() < end:
                readable, _, _ = select.select([inbound, server], [], [], .2)
                for source, destination in ((inbound, server), (server, inbound)):
                    if source not in readable and not source.pending():
                        continue
                    data = source.recv(65536)
                    if not data:
                        parser.finish()
                        return
                    if source is inbound:
                        parser.feed(data)
                    destination.sendall(data)
            raise RuntimeError("PROXY_TIMEOUT")
        except (ConnectionResetError, BrokenPipeError, ssl.SSLEOFError):
            # Wrong credentials intentionally terminate the TLS connection;
            # a reset is an expected transport close after that failure.
            try:
                parser.finish()
            except ValueError:
                self.errors.append("PROTOCOL_TRUNCATED")
        except Exception as error:
            self.errors.append(type(error).__name__)
        finally:
            if server is not None:
                try:
                    server.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                server.close()
            elif upstream is not None:
                upstream.close()
            if inbound is not None:
                inbound.close()
            else:
                client.close()

    def close(self):
        self.release.set()
        self.stopping.set()
        self.listener.close()
        self.server.join(3)
        for thread in self.threads:
            thread.join(8)
        require(not self.server.is_alive() and not any(t.is_alive() for t in self.threads), "PROXY_CLEANUP")
        require(not self.errors, "PROXY_FAILURE")


def write_private(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(value)
        out.flush()
        os.fsync(out.fileno())


def write_ephemeral_tls(directory):
    """Create synthetic fixture certificates, without changing PG14 files."""
    directory.mkdir(mode=0o700)
    now = datetime.now(timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DFM synthetic test CA")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
          .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=1))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .sign(ca_key, hashes.SHA256()))
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    ca_path, cert_path, key_path = directory / "ca.pem", directory / "server.pem", directory / "server.key"
    write_private(ca_path, ca.public_bytes(serialization.Encoding.PEM))
    write_private(cert_path, cert.public_bytes(serialization.Encoding.PEM))
    write_private(key_path, key.private_bytes(serialization.Encoding.PEM,
                  serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return ca_path, cert_path, key_path


def main(run_id):
    require(not any(k.startswith("PG") for k in os.environ), "PG_ENV")
    uid = UUID(run_id)
    require(uid.version == 4 and uid.hex == run_id, "RUN_ID")
    registry = BASE / ("pg18_resources_" + run_id + ".json")
    state = json.loads(registry.read_text())
    private = BASE / (".pg18_" + run_id)
    require(private.is_dir() and not private.is_symlink() and private.resolve().parent == BASE
            and private.stat().st_uid == os.getuid() and private.stat().st_mode & 0o077 == 0, "PRIVATE")
    db_password = private / "test_password"
    require(state.get("test_password_file") == str(db_password), "SECRET_PATH")
    service_password = read_secret_file(str(db_password))
    env = {"DFM_TEST_RUN_ID": str(uid), "DFM_TEST_STAND_REGISTRY": str(registry),
           "DFM_DB_HOST": "127.0.0.1", "DFM_DB_PORT": str(state["host_port"]),
           "DFM_TEST_APPROVED_CLIENT_PORT": str(state["host_port"]), "DFM_DB_NAME": state["database"],
           "DFM_DB_USER": state["test_role"], "DFM_TEST_EXPECTED_SERVER_ADDRESS": state["server_address"]}
    spec = importlib.util.spec_from_file_location("_snapshot_gate", BASE / "isolated_pg18_gate.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    gate.verify_stand(env)
    require(state["host_port"] != 5432, "PORT")
    with psycopg.connect(host="127.0.0.1", port=state["host_port"], dbname=state["database"], user=state["test_role"],
                         password=service_password, connect_timeout=3, sslmode="disable", gssencmode="disable",
                         require_auth="scram-sha-256", passfile=os.devnull, autocommit=True) as conn:
        row = conn.execute("SELECT current_database(),current_user,current_setting('server_version_num'),host(inet_server_addr()),inet_server_port()").fetchone()
        require(row == (state["database"], state["test_role"], "180006", state["server_address"], 5432), "IDENTITY")
    target_state = json.loads((TARGET / "resources.json").read_text())
    require(target_state["directory"] == str(TARGET) and target_state["server_version"] == "14.17", "TARGET")
    host, raw_port = target_state["endpoint"].split(":")
    port = int(raw_port)
    require(host == "127.0.0.1" and port not in (5432, state["host_port"]), "TARGET_PORT")
    for option, expected in (("listen_addresses", host), ("port", str(port)), ("ssl", "on"),
                             ("ssl_cert_file", str(TARGET / "server.pem")), ("ssl_key_file", str(TARGET / "server.key")),
                             ("hba_file", str(TARGET / "data/pg_hba.conf")), ("log_statement", "all")):
        result = subprocess.run(["/usr/local/bin/postgres", "-D", str(TARGET / "data"), "-C", option], capture_output=True, timeout=5)
        require(result.returncode == 0 and result.stdout.decode().strip() == expected, "TARGET_CONFIG")
    require((TARGET / "data/pg_hba.conf").read_text().splitlines() == ["local all all trust", "hostssl all all 127.0.0.1/32 scram-sha-256", "hostnossl all all 127.0.0.1/32 reject"], "TARGET_HBA")
    require(subprocess.run(["/usr/local/bin/pg_ctl", "-D", str(TARGET / "data"), "status"], capture_output=True, timeout=5).returncode == 3, "TARGET_RUNNING")
    password = read_secret_file(str(TARGET / "synthetic_password")).strip()
    wrong = "synthetic-snapshot-" + uuid4().hex
    key = Fernet.generate_key()
    base.SECRET_BYTES = tuple(v.encode() for v in (service_password, password, wrong, key.decode()))
    require(any(s in b"control:" + base.SECRET_BYTES[0] for s in base.SECRET_BYTES), "DETECTOR")
    tag = uuid4().hex
    policy, keyfile = private / ("snapshot_policy_" + tag + ".tomoml"), private / ("snapshot_key_" + tag)
    tlsdir = private / ("snapshot_tls_" + tag)
    logfile, journal = private / ("snapshot_api_" + tag + ".log"), private / "snapshot_ledger.jsonl"
    pglog = TARGET / "postgres.log"
    ids, target, api, proxy, listener = [], None, None, None, None
    children = []
    timings = {}
    done = False

    def record(event, source=None, name=None, **fields):
        data = (json.dumps({"event": event, "source": source, "name": name, "run": tag, **fields}) + "\n").encode()
        fd = os.open(journal, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            require(os.write(fd, data) == len(data), "LEDGER_WRITE")
            os.fsync(fd)
        finally:
            os.close(fd)

    def ready_request(method, path, body=None):
        end = time.monotonic() + 3
        while True:
            result = base.request(api_port, method, path, body)
            if result[0] != 503 or time.monotonic() >= end:
                return result
            time.sleep(.03)

    def no_open_application_transaction():
        # Same role may inspect its own backends; exclude this observer. The
        # admitted network operation must not retain a service DB transaction.
        with psycopg.connect(host="127.0.0.1", port=state["host_port"], dbname=state["database"],
                             user=state["test_role"], password=service_password, connect_timeout=3,
                             sslmode="disable", gssencmode="disable", require_auth="scram-sha-256",
                             passfile=os.devnull, autocommit=True) as observer:
            observed, open_transactions = observer.execute(
                "SELECT count(*),count(*) FILTER (WHERE xact_start IS NOT NULL) "
                "FROM pg_catalog.pg_stat_activity WHERE datname=current_database() "
                "AND usename=current_user AND pid<>pg_backend_pid()"
            ).fetchone()
            require(observed >= 1 and open_transactions == 0, "OPEN_SERVICE_TRANSACTION")

    try:
        record("tls_intended", tls_directory=str(tlsdir))
        ca_path, cert_path, server_key = write_ephemeral_tls(tlsdir)
        record("tls_created", tls_directory=str(tlsdir))
        write_private(keyfile, key)
        output_fd = os.open(logfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with pglog.open("ab") as pgout, os.fdopen(output_fd, "wb") as appout:
            clean = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
            target = subprocess.Popen(["/usr/local/bin/postgres", "-D", str(TARGET / "data"),
                                       "-c", "ssl_cert_file=" + str(cert_path),
                                       "-c", "ssl_key_file=" + str(server_key)], stdout=pgout, stderr=pgout, env=clean)
            record("target_started", pid=target.pid)
            end = time.monotonic() + 10
            while time.monotonic() < end:
                require(target.poll() is None, "TARGET_EXIT")
                pidfile = TARGET / "data/postmaster.pid"
                if pidfile.exists() and pidfile.read_text().splitlines()[0] == str(target.pid):
                    with socket.socket() as sock:
                        sock.settimeout(.1)
                        if sock.connect_ex((host, port)) == 0:
                            break
                time.sleep(.05)
            else:
                raise RuntimeError("TARGET_START")
            offset = pglog.stat().st_size
            observer_deadline = time.monotonic() + 8
            while True:
                try:
                    with psycopg.connect(host=host, port=port, dbname="postgres", user="spike003", password=password,
                                         sslmode="verify-full", sslrootcert=str(ca_path), sslcertmode="disable",
                                         gssencmode="disable", require_auth="scram-sha-256", passfile=os.devnull,
                                         connect_timeout=3, autocommit=True) as observer:
                        verify_logging_controls(observer, lambda pos: base.log_at(pglog, pos), offset)
                    break
                except psycopg.OperationalError:
                    require(target.poll() is None and time.monotonic() < observer_deadline, "TARGET_NOT_READY")
                    time.sleep(.05)
            offset = pglog.stat().st_size
            proxy = Proxy((host, port), ca_path, cert_path, server_key)
            # Wire-level positive control: deliberately send both simple and
            # extended queries through this exact TLS-terminating proxy, then
            # discard only their message-type observations before checks.
            with psycopg.connect(host=host, port=proxy.port, dbname="postgres", user="spike003", password=password,
                                 sslmode="verify-full", sslrootcert=str(ca_path), sslcertmode="disable",
                                 gssencmode="disable", require_auth="scram-sha-256", passfile=os.devnull,
                                 connect_timeout=3, autocommit=True) as control:
                with psycopg.ClientCursor(control) as cursor:
                    cursor.execute("SELECT 1")
                control.execute("SELECT %s", (1,))
            for thread in proxy.threads:
                thread.join(4)
            if any(thread.is_alive() for thread in proxy.threads) or proxy.errors:
                print("WIRE_CONTROL_STATE live=" + str(sum(thread.is_alive() for thread in proxy.threads))
                      + " errors=" + ",".join(proxy.errors), file=sys.stderr)
            require(not any(thread.is_alive() for thread in proxy.threads) and not proxy.errors, "WIRE_CONTROL_CLEANUP")
            with proxy.lock:
                require({"Q", "P", "B", "E"}.issubset(set(proxy.frames)), "WIRE_POSITIVE_CONTROL")
                proxy.frames.clear()
            offset = pglog.stat().st_size
            write_private(policy, f'version=1\n[[targets]]\nhost="127.0.0.1"\nports=[{proxy.port}]\ncidrs=["127.0.0.1/32"]\n'.encode())
            listener = socket.socket()
            listener.bind(("127.0.0.1", 0))
            listener.listen(20)
            api_port = listener.getsockname()[1]
            app_env = {k: v for k, v in clean.items() if not k.startswith("DFM_DB_") and not k.startswith("DATAFLOW_")}
            app_env.update(env)
            app_env.update(DFM_DB_PASSWORD_FILE=str(db_password), DFM_DB_POOL_SIZE="2", DFM_DB_MAX_OVERFLOW="1",
                DFM_DB_POOL_TIMEOUT="5", DFM_DB_CONNECT_TIMEOUT="3", DFM_DB_POOL_PRE_PING="true",
                DFM_DB_POOL_RECYCLE="1800", DFM_DB_ISOLATION_LEVEL="READ COMMITTED", DATAFLOW_FERNET_KEY_FILE=str(keyfile),
                DATAFLOW_SOURCE_CA=str(ca_path), DATAFLOW_NETWORK_POLICY=str(policy))
            gate.verify_stand(env)
            api = subprocess.Popen([sys.executable, "-m", "uvicorn", "dataflow_manager.main:app", "--fd", str(listener.fileno()),
                                    "--log-level", "warning"], pass_fds=(listener.fileno(),), env=app_env,
                                   stdout=appout, stderr=appout)
            record("api_started", pid=api.pid)
            listener.close()
            listener = None
            end = time.monotonic() + 10
            while time.monotonic() < end:
                require(api.poll() is None, "API_EXIT")
                try:
                    if base.request(api_port, "GET", "/health") == (200, {"status": "ok"}):
                        break
                except (OSError, Exception):
                    pass
                time.sleep(.05)
            else:
                raise RuntimeError("API_START")
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                for mode in ("patch", "delete"):
                    name = "snapshot_" + uuid4().hex
                    record("create_intended", name=name)
                    code, snapshot = base.request(api_port, "POST", "/api/v1/sources", {"name": name, "host": host,
                        "port": proxy.port, "database": "postgres", "username": "spike003", "password": password})
                    require(code == 201, "CREATE")
                    identifier = str(UUID(snapshot["id"]))
                    ids.append(identifier)
                    record("created", identifier, name)
                    path = "/api/v1/sources/" + identifier
                    proxy.arm()
                    began = time.monotonic()
                    future = pool.submit(ready_request, "POST", path + "/check")
                    require(proxy.reached.wait(1.5), "CHECK_NOT_ADMITTED")
                    no_open_application_transaction()
                    if mode == "patch":
                        status, patched = base.request(api_port, "PATCH", path, {"password": wrong})
                        require(status == 200, "PATCH")
                    else:
                        require(base.request(api_port, "DELETE", path)[0] == 204, "DELETE")
                        ids.remove(identifier)
                        record("deleted", identifier, name)
                    proxy.release.set()
                    require(future.result(timeout=5) == (200, {"status": "success"}), "SNAPSHOT_CHECK")
                    timings[mode] = time.monotonic() - began
                    require(timings[mode] < 5, "CHECK_DEADLINE")
                    if mode == "patch":
                        require(base.request(api_port, "GET", path) == (200, patched), "PATCH_SNAPSHOT_CHANGED")
                        auth_offset = pglog.stat().st_size
                        status, failed = ready_request("POST", path + "/check")
                        require(status == 200 and failed.get("status") == "failed", "PATCH_NEXT_PASSWORD")
                        auth_log = base.log_at(pglog, auth_offset)
                        require(b'password authentication failed for user "spike003"' in auth_log,
                                "PATCH_AUTH_FAILURE_NOT_OBSERVED")
                        require(base.request(api_port, "DELETE", path)[0] == 204, "PATCH_CLEANUP")
                        ids.remove(identifier)
                        record("deleted", identifier, name)
                    else:
                        count = proxy.count
                        require(base.request(api_port, "POST", path + "/check")[0] == 404, "DELETED_CHECK")
                        time.sleep(.15)
                        require(proxy.count == count, "DELETED_CONNECT")
            for thread in proxy.threads:
                thread.join(4)
            require(not any(thread.is_alive() for thread in proxy.threads) and not proxy.errors, "WIRE_CHECK_CLEANUP")
            with proxy.lock:
                # Startup was separately parsed; only SASL/password and
                # termination messages are expected after it. This rejects
                # Parse/Bind/Execute even when no SQL reaches server logging.
                require(bool(proxy.frames) and set(proxy.frames) <= {"p", "X"}, "UNEXPECTED_FRONTEND_MESSAGE")
            require(not has_sql_event(base.log_at(pglog, offset)), "TARGET_SQL")
            require(all(s not in base.log_at(pglog, offset) + logfile.read_bytes() for s in base.SECRET_BYTES), "SECRET_LOG")
            children = base.children(api.pid)
            children += [worker for child in children for worker in base.children(child)]
            require(len(children) == 12, "PROCESS_INVENTORY")
            record("process_inventory", api_pid=api.pid, children=children)
            done = True
    finally:
        failed = False
        if listener is not None:
            listener.close()
        if proxy is not None:
            proxy.release.set()
        # Only IDs returned by this exact application are eligible for
        # cleanup. If the API is unavailable, retain their ledger entries.
        if api is not None and api.poll() is None:
            for identifier in tuple(ids):
                try:
                    status, _ = base.request(api_port, "DELETE", "/api/v1/sources/" + identifier)
                    if status in (204, 404):
                        ids.remove(identifier)
                        record("cleanup_deleted", identifier)
                except Exception:
                    failed = True
        if proxy is not None:
            try:
                proxy.close()
            except Exception:
                print("SNAPSHOT_CLEANUP_PROXY_FAILURES " + ",".join(proxy.errors), file=sys.stderr)
                failed = True
        if api is not None and api.poll() is None:
            api.terminate()
            try:
                api.wait(timeout=5)
            except subprocess.TimeoutExpired:
                api.kill()
                api.wait(timeout=5)
                failed = True
            for pid in children:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    continue
                print("SNAPSHOT_CLEANUP_OWNED_PROCESS_PRESENT", file=sys.stderr)
                failed = True
            record("api_stopped", pid=api.pid, returncode=api.returncode)
        if target is not None and target.poll() is None:
            pidfile = TARGET / "data/postmaster.pid"
            if pidfile.exists() and pidfile.read_text().splitlines()[0] == str(target.pid):
                result = subprocess.run(["/usr/local/bin/pg_ctl", "-D", str(TARGET / "data"), "-w", "stop", "-m", "fast"], capture_output=True, timeout=10)
                if result.returncode != 0:
                    failed = True
                target.wait(timeout=5)
                record("target_stopped", pid=target.pid, returncode=target.returncode)
            else:
                target.terminate()
                failed = True
        if ids:
            record("owned_rows_require_cleanup", name=",".join(ids))
            failed = True
        if failed:
            raise RuntimeError("CLEANUP_FAILED") from None
    require(done, "INCOMPLETE")
    print("PASS concurrent HTTP snapshots: PATCH and DELETE during admitted checks; target PG14 TLS, PG18 service, no SQL; "
          + "patch_seconds=" + str(round(timings["patch"], 3)) + " delete_seconds=" + str(round(timings["delete"], 3)))


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 2, "RUN_ID")
        main(sys.argv[1])
    except Exception as error:
        trace = error.__traceback__
        while trace is not None and trace.tb_next is not None and trace.tb_next.tb_next is not None:
            trace = trace.tb_next
        safe = str(error) if type(error) is RuntimeError and str(error) in {
            "CLEANUP_FAILED", "TARGET_NOT_READY", "PROXY_FAILURE", "PROXY_CLEANUP",
            "SNAPSHOT_CHECK", "CHECK_NOT_ADMITTED", "PATCH_AUTH_FAILURE_NOT_OBSERVED"} else type(error).__name__
        print("SNAPSHOT_FAILED " + safe + " line=" + str(trace.tb_lineno if trace else 0), file=sys.stderr)
        sys.exit(1)
