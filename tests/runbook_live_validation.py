"""Opt-in local runbook smoke against the UUID-attested PG18 test stand.

Only an owned synthetic source is modified. Secrets never enter argv or output.
The target is denied by policy, so this harness does not start a target server.
"""
from __future__ import annotations

import http.client
import importlib.util
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from uuid import UUID, uuid4

from cryptography.fernet import Fernet
from dataflow_manager.db.deployment_preflight import preflight

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "tests/integration"
TARGET = ROOT / "tests/spike003_86d346a49a7e493a8e200143e77f401d"


def require(condition, code):
    if not condition:
        raise RuntimeError(code)


def request(port, method, path, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    try:
        raw = None if body is None else json.dumps(body).encode()
        connection.request(method, path, body=raw, headers={} if raw is None else {"Content-Type": "application/json"})
        response = connection.getresponse()
        data = response.read()
        return response.status, response.getheader("Content-Type"), None if not data else json.loads(data)
    finally:
        connection.close()


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def main(run_id):
    uid = UUID(run_id)
    require(uid.version == 4 and uid.hex == run_id, "RUN_ID")
    registry = BASE / ("pg18_resources_" + run_id + ".json")
    state = json.loads(registry.read_text())
    private = BASE / (".pg18_" + run_id)
    require(private.is_dir() and not private.is_symlink() and private.resolve().parent == BASE, "PRIVATE_DIR")
    def read_secret(name):
        path = private / name
        require(path.is_file() and not path.is_symlink() and path.stat().st_uid == os.getuid()
                and path.stat().st_mode & 0o077 == 0, "SECRET_FILE")
        value = path.read_text().strip()
        require(bool(value), "EMPTY_SECRET")
        return value

    environment = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    for key in ("DFM_DB_PASSWORD_FILE", "DATAFLOW_FERNET_KEY", "DATAFLOW_FERNET_KEY_FILE"):
        environment.pop(key, None)
    environment.update({"DFM_TEST_RUN_ID": str(uid), "DFM_TEST_STAND_REGISTRY": str(registry),
        "DFM_DB_HOST": "127.0.0.1", "DFM_DB_PORT": str(state["host_port"]),
        "DFM_TEST_APPROVED_CLIENT_PORT": str(state["host_port"]), "DFM_DB_NAME": state["database"],
        "DFM_DB_USER": state["test_role"], "DFM_TEST_EXPECTED_SERVER_ADDRESS": state["server_address"],
        "DFM_DB_PASSWORD": read_secret("test_password"), "DFM_DB_POOL_SIZE": "2", "DFM_DB_MAX_OVERFLOW": "1",
        "DFM_DB_POOL_TIMEOUT": "5", "DFM_DB_CONNECT_TIMEOUT": "3", "DFM_DB_POOL_PRE_PING": "true",
        "DFM_DB_POOL_RECYCLE": "1800", "DFM_DB_ISOLATION_LEVEL": "READ COMMITTED",
        "DFM_AUDIT_DB_USER": state["admin_role"], "DFM_AUDIT_DB_PASSWORD": read_secret("admin_password")})
    spec = importlib.util.spec_from_file_location("_dfm_runbook_gate", BASE / "isolated_pg18_gate.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    gate.verify_stand(environment)
    preflight(environment)
    environment.pop("DFM_AUDIT_DB_USER")
    environment.pop("DFM_AUDIT_DB_PASSWORD")
    fernet_key = Fernet.generate_key().decode()
    key_path = private / ("runbook_key_" + uuid4().hex)
    key_fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(key_fd, "w") as stream:
        stream.write(fernet_key)
    service_password = environment.pop("DFM_DB_PASSWORD")
    environment["DFM_DB_PASSWORD_FILE"] = str(private / "test_password")
    environment["DATAFLOW_FERNET_KEY_FILE"] = str(key_path)
    # A deliberate deny policy checks not-ready/denied behavior without any
    # attempt to reach a potentially unrelated listener on the host.
    policy = private / ("runbook_policy_" + uuid4().hex + ".toml")
    fd = os.open(policy, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write('version=1\n[[targets]]\nhost="blocked.example.test"\nports=[5432]\ncidrs=["127.0.0.1/32"]\n')
    environment["DATAFLOW_NETWORK_POLICY"] = str(policy)
    environment["DATAFLOW_SOURCE_CA"] = str(TARGET / "ca.pem")
    port = free_port()
    process = None
    source = None
    marker = "runbook_" + uuid4().hex
    ledger = private / "runbook_ledger.jsonl"

    def record(event, identifier=None):
        with ledger.open("a") as stream:
            stream.write(json.dumps({"event": event, "name": marker, "id": identifier}) + "\n")
            stream.flush()
            os.fsync(stream.fileno())

    def start(env):
        gate.verify_stand(environment)
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "dataflow_manager.main:app", "--host",
                                 "127.0.0.1", "--port", str(port), "--log-level", "critical"],
                                cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.monotonic() + 12
        while time.monotonic() < end:
            require(proc.poll() is None, "API_EXIT")
            try:
                status, content_type, body = request(port, "GET", "/health")
                if (status, content_type, body) == (200, "application/json", {"status": "ok"}):
                    info = subprocess.run(["/bin/ps", "eww", "-p", str(proc.pid)], capture_output=True, timeout=5)
                    require(info.returncode == 0 and service_password.encode() not in info.stdout
                            and fernet_key.encode() not in info.stdout, "PROCESS_SECRET_EXPOSURE")
                    return proc
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(.05)
        proc.terminate()
        proc.wait(timeout=5)
        raise RuntimeError("API_START")

    def stop(proc):
        if proc is not None and proc.poll() is None:
            def children(pid):
                result = subprocess.run(["/usr/bin/pgrep", "-P", str(pid)], capture_output=True, timeout=5)
                require(result.returncode in (0, 1), "PROCESS_INVENTORY")
                return [int(value) for value in result.stdout.split()]
            infrastructure = children(proc.pid)
            owned = infrastructure + [child for parent in infrastructure for child in children(parent)]
            proc.terminate()
            proc.wait(timeout=8)
            for pid in owned:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    continue
                raise RuntimeError("OWNED_PROCESS_LIVE")
        # Uvicorn re-raises a captured SIGTERM after its graceful shutdown.
        require(proc is None or proc.returncode in (0, -signal.SIGTERM), "API_STOP")

    try:
        process = start(environment)
        # Clean only exact IDs and names previously created by this harness;
        # verify each live row before deletion to avoid touching other data.
        if ledger.exists():
            outstanding = {}
            for line in ledger.read_text().splitlines():
                entry = json.loads(line)
                identifier, previous_name = entry.get("id"), entry.get("name")
                if entry.get("event") == "created" and identifier and isinstance(previous_name, str) and previous_name.startswith("runbook_"):
                    outstanding[str(UUID(identifier))] = previous_name
                elif entry.get("event") in ("deleted", "recovered_deleted") and identifier:
                    outstanding.pop(str(UUID(identifier)), None)
            for identifier, previous_name in outstanding.items():
                code, _, existing = request(port, "GET", "/api/v1/sources/" + identifier)
                if code == 404:
                    continue
                require(code == 200 and existing.get("name") == previous_name, "LEDGER_IDENTITY")
                require(request(port, "DELETE", "/api/v1/sources/" + identifier)[0] == 204, "LEDGER_CLEANUP")
                with ledger.open("a") as stream:
                    stream.write(json.dumps({"event": "recovered_deleted", "name": previous_name, "id": identifier}) + "\n")
                    stream.flush()
                    os.fsync(stream.fileno())
        record("create_intended")
        code, _, item = request(port, "POST", "/api/v1/sources", {"name": marker, "host": "127.0.0.1",
            "port": 1, "database": "postgres", "username": "synthetic", "password": "runbook-" + uuid4().hex})
        require(code == 201 and isinstance(item, dict), "CREATE")
        source = str(UUID(item["id"]))
        record("created", source)
        path = "/api/v1/sources/" + source
        require(request(port, "GET", path)[2] == item, "GET")
        code, _, result = request(port, "POST", path + "/check")
        require(code == 200 and result.get("status") == "failed", "POLICY_DENIAL")
        stop(process)
        process = None
        process = start(environment)
        require(request(port, "GET", path)[2] == item, "RESTART_PERSISTENCE")
        require(request(port, "DELETE", path)[0] == 204, "DELETE")
        record("deleted", source)
        source = None
        stop(process)
        process = None
        process = start(environment)
        require(request(port, "GET", path)[0] == 404, "RESTART_DELETE")
        stop(process)
        process = None
        # Missing database configuration does not turn /health into readiness.
        absent = dict(environment)
        del absent["DFM_DB_NAME"]
        process = start(absent)
        require(request(port, "GET", "/api/v1/sources")[0] == 503, "DB_NOT_READY")
        stop(process)
        process = None
        # Keep a bound but non-listening loopback socket so the failure is a
        # real refused connection without touching the live service server.
        with socket.socket() as unavailable:
            unavailable.bind(("127.0.0.1", 0))
            failed_db = dict(environment)
            failed_db["DFM_DB_PORT"] = str(unavailable.getsockname()[1])
            process = start(failed_db)
            require(request(port, "GET", "/api/v1/sources")[0] == 503, "DB_CONNECTION_FAILURE")
            require(request(port, "GET", "/health") == (200, "application/json", {"status": "ok"}),
                    "HEALTH_DURING_DB_FAILURE")
            stop(process)
            process = None
        print("PASS runbook: identity, preflight, owner-only secret source, loopback listener, health, CRUD, deny check, restart persistence/delete, missing DB configuration, refused DB connection and shutdown")
    finally:
        try:
            if process is not None:
                stop(process)
        finally:
            if source is not None:
                print("OWNED_SOURCE_REQUIRES_CLEANUP " + source, file=sys.stderr)


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 2, "RUN_ID_REQUIRED")
        main(sys.argv[1])
    except Exception as error:
        trace = error.__traceback__
        while trace is not None and trace.tb_next is not None and trace.tb_next.tb_next is not None:
            trace = trace.tb_next
        print("RUNBOOK_FAILED " + type(error).__name__ + " line=" + str(trace.tb_lineno if trace else 0), file=sys.stderr)
        sys.exit(1)
