"""Opt-in production HTTP E2E against two specifically identified local stands.

No provisioning, migration or credential rotation happens here. The PG18
Docker gate and live SQL identity are checked before any application write.
Only synthetic credentials, owned source rows and owned child processes are
used. Diagnostics intentionally never include responses or exception text.
"""
import http.client
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from uuid import UUID, uuid4

import psycopg
from cryptography.fernet import Fernet
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from target_sql_log import has_sql_event, verify_logging_controls

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "tests/integration"
TARGET = ROOT / "tests/spike003_86d346a49a7e493a8e200143e77f401d"
SECRET_BYTES = ()


def require(condition, code):
    if not condition:
        raise RuntimeError(code)


def log_at(path, offset):
    with path.open("rb") as stream:
        stream.seek(offset)
        return stream.read()


def children(pid):
    result = subprocess.run(["/usr/bin/pgrep", "-P", str(pid)], capture_output=True, timeout=5)
    require(result.returncode in (0, 1), "PROCESS_INVENTORY")
    return [int(item) for item in result.stdout.split()]


def wait_target_ready(process, host, port):
    """Wait for the owned fixture to accept PostgreSQL startup, not just TCP.

    This bootstrap probe precedes the measured production check. It never
    retries a Connection Check or changes its one-address/no-fallback policy.
    """
    require(host == "127.0.0.1" and port != 5432, "TARGET_ENDPOINT")
    deadline = time.monotonic() + 10
    pidfile = TARGET / "data/postmaster.pid"
    while time.monotonic() < deadline:
        require(process.poll() is None, "TARGET_EXIT")
        if pidfile.exists() and pidfile.read_text().splitlines()[0] == str(process.pid):
            probe = subprocess.run(["/usr/local/bin/pg_isready", "-h", host, "-p", str(port),
                                    "-U", "spike003", "-d", "postgres", "-t", "1"],
                                   capture_output=True, timeout=2,
                                   env={k: v for k, v in os.environ.items() if not k.startswith("PG")})
            require(probe.returncode in (0, 1, 2), "TARGET_READINESS_PROBE")
            if probe.returncode == 0:
                return
        time.sleep(0.05)
    raise RuntimeError("TARGET_START_TIMEOUT")


def request(port, method, path, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=7)
    try:
        content = None if body is None else json.dumps(body).encode()
        connection.request(method, path, body=content,
                           headers={} if content is None else {"Content-Type": "application/json"})
        response = connection.getresponse()
        data = response.read()
        headers = repr(response.getheaders()).encode()
        require(not any(secret in data + headers for secret in SECRET_BYTES), "SECRET_RESPONSE")
        return response.status, None if not data else json.loads(data)
    finally:
        connection.close()


def run(run_id):
    global SECRET_BYTES
    os.umask(0o077)
    require(not any(key.startswith("PG") for key in os.environ), "AMBIENT_PG_ENV")
    uid = UUID(run_id)
    require(uid.version == 4 and uid.hex == run_id, "RUN_ID")
    registry = BASE / ("pg18_resources_" + run_id + ".json")
    state = json.loads(registry.read_text())
    require(state.get("credential_status") in ("rotated_and_audited", "original_synthetic_audited"),
            "CREDENTIAL_GATE")
    private = BASE / (".pg18_" + run_id)
    require(private.is_dir() and not private.is_symlink() and private.resolve().parent == BASE, "PRIVATE_DIR")
    credential = private / "test_password"
    require(state.get("test_password_file") == str(credential) and not credential.is_symlink(), "CREDENTIAL_FILE")
    require(credential.stat().st_uid == os.getuid() and credential.stat().st_mode & 0o077 == 0, "CREDENTIAL_MODE")
    service_password = credential.read_text().strip()
    require(bool(service_password), "CREDENTIAL_EMPTY")
    environment = {"DFM_TEST_RUN_ID": str(uid), "DFM_TEST_STAND_REGISTRY": str(registry),
        "DFM_DB_HOST": "127.0.0.1", "DFM_DB_PORT": str(state["host_port"]),
        "DFM_TEST_APPROVED_CLIENT_PORT": str(state["host_port"]), "DFM_DB_NAME": state["database"],
        "DFM_DB_USER": state["test_role"], "DFM_TEST_EXPECTED_SERVER_ADDRESS": state["server_address"]}
    spec = importlib.util.spec_from_file_location("_dfm_e2e_gate", BASE / "isolated_pg18_gate.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    gate.verify_stand(environment)
    require(state["host_port"] != 5432, "SERVICE_PORT")
    with psycopg.connect(host="127.0.0.1", port=state["host_port"], dbname=state["database"],
                         user=state["test_role"], password=service_password, connect_timeout=3,
                         sslmode="disable", gssencmode="disable", require_auth="scram-sha-256",
                         passfile=os.devnull, autocommit=True) as service:
        row = service.execute("SELECT current_database(),current_user,current_setting('server_version_num'),host(inet_server_addr()),inet_server_port()").fetchone()
        require(row == (state["database"], state["test_role"], "180006", state["server_address"], 5432), "SERVICE_IDENTITY")
        # The minimally privileged runtime role cannot read alembic_version;
        # verify that its actual application table is accessible instead.
        service.execute("SELECT id FROM public.data_sources LIMIT 0")

    target_state = json.loads((TARGET / "resources.json").read_text())
    require(target_state["directory"] == str(TARGET) and target_state["server_version"] == "14.17", "TARGET_IDENTITY")
    host, raw_port = target_state["endpoint"].split(":")
    target_port = int(raw_port)
    require(host == "127.0.0.1" and target_port not in (5432, state["host_port"]), "TARGET_PORT")
    for key, expected in (("listen_addresses", host), ("port", str(target_port)), ("ssl", "on"),
                          ("log_statement", "all"), ("log_connections", "on"),
                          ("ssl_cert_file", str(TARGET / "server.pem")),
                          ("ssl_key_file", str(TARGET / "server.key")),
                          ("hba_file", str(TARGET / "data/pg_hba.conf"))):
        result = subprocess.run(["/usr/local/bin/postgres", "-D", str(TARGET / "data"), "-C", key], capture_output=True, timeout=5)
        require(result.returncode == 0 and result.stdout.decode().strip() == expected, "TARGET_CONFIG")
    require((TARGET / "data/pg_hba.conf").read_text().splitlines() == [
        "local all all trust", "hostssl all all 127.0.0.1/32 scram-sha-256",
        "hostnossl all all 127.0.0.1/32 reject"], "TARGET_HBA")
    status = subprocess.run(["/usr/local/bin/pg_ctl", "-D", str(TARGET / "data"), "status"], capture_output=True, timeout=5)
    require(status.returncode == 3, "TARGET_NOT_STOPPED")
    # Import after this module's helpers exist: the concurrent harness also
    # reuses them, and direct entry must not form a partial-module cycle.
    from e2e_concurrent_snapshot import write_ephemeral_tls
    tls_dir = private / ("e2e_tls_" + uuid4().hex)
    ca_path, cert_path, key_path = write_ephemeral_tls(tls_dir)
    target_password = (TARGET / "synthetic_password").read_text().strip()
    require(bool(target_password), "TARGET_CREDENTIAL")
    wrong_password = "dfm-wrong-" + uuid4().hex
    key = Fernet.generate_key().decode()
    SECRET_BYTES = tuple(value.encode() for value in (service_password, target_password, wrong_password, key))
    # Positive control verifies that the same detector used for responses and
    # logs would reject a known secret if it appeared in an observed channel.
    require(any(secret in b"positive:" + SECRET_BYTES[0] for secret in SECRET_BYTES), "DETECTOR_CONTROL")
    policy = private / ("e2e_policy_" + uuid4().hex + ".toml")
    policy.write_text(f'version=1\n[[targets]]\nhost="127.0.0.1"\nports=[{target_port}]\ncidrs=["127.0.0.1/32"]\n')
    os.chmod(policy, 0o600)
    journal = private / "e2e_ledger.jsonl"
    app_log = private / ("e2e_api_" + uuid4().hex + ".log")
    pg_log = TARGET / "postgres.log"
    target = api = listener = None
    browser_ledger = None
    source_id = None
    elapsed = None
    completed = False
    owned_children = []
    target_offset = pg_log.stat().st_size
    try:
        app_fd = os.open(app_log, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with pg_log.open("ab") as output, os.fdopen(app_fd, "wb") as app_output:
            clean_env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
            target = subprocess.Popen(["/usr/local/bin/postgres", "-D", str(TARGET / "data"),
                "-c", "ssl_cert_file=" + str(cert_path), "-c", "ssl_key_file=" + str(key_path)], stdout=output, stderr=output, env=clean_env)
            wait_target_ready(target, host, target_port)
            with psycopg.connect(host=host, port=target_port, dbname="postgres", user="spike003", password=target_password,
                                 sslmode="verify-full", sslrootcert=str(ca_path), passfile=os.devnull,
                                 sslcertmode="disable", gssencmode="disable", require_auth="scram-sha-256",
                                 connect_timeout=3, autocommit=True) as control:
                verify_logging_controls(control, lambda offset: log_at(pg_log, offset), target_offset)
            target_offset = pg_log.stat().st_size
            listener = socket.socket()
            listener.bind(("127.0.0.1", 0))
            listener.listen(20)
            api_port = listener.getsockname()[1]
            app_env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
            app_env.update(environment)
            app_env.update(DFM_DB_PASSWORD=service_password, DFM_DB_POOL_SIZE="2", DFM_DB_MAX_OVERFLOW="1",
                DFM_DB_POOL_TIMEOUT="5", DFM_DB_CONNECT_TIMEOUT="3", DFM_DB_POOL_PRE_PING="true",
                DFM_DB_POOL_RECYCLE="1800", DFM_DB_ISOLATION_LEVEL="READ COMMITTED", DATAFLOW_FERNET_KEY=key,
                DATAFLOW_SOURCE_CA=str(ca_path), DATAFLOW_NETWORK_POLICY=str(policy))
            gate.verify_stand(environment)
            api = subprocess.Popen([sys.executable, "-m", "uvicorn", "dataflow_manager.main:app", "--fd", str(listener.fileno()),
                                    "--log-level", "warning"], pass_fds=(listener.fileno(),), env=app_env,
                                   stdout=app_output, stderr=app_output)
            listener.close()
            listener = None
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                require(api.poll() is None, "API_EXIT")
                try:
                    if request(api_port, "GET", "/health") == (200, {"status": "ok"}):
                        break
                except (OSError, http.client.HTTPException):
                    pass
                time.sleep(0.05)
            else:
                raise RuntimeError("API_START_TIMEOUT")
            # Exact owned row retained by the first v0.2 failed browser attempt.
            orphan = '1ed3876a-264e-49ae-aa5f-b15f61ecfc10'
            code, prior = request(api_port, 'GET', '/api/v1/sources/' + orphan)
            if code == 200:
                require(prior['name'].startswith('e2e_'), 'OWNED_ORPHAN_IDENTITY')
                require(request(api_port, 'DELETE', '/api/v1/sources/' + orphan)[0] == 204, 'OWNED_ORPHAN_CLEANUP')
            else:
                require(code == 404, 'OWNED_ORPHAN_LOOKUP')
            code, rows = request(api_port, 'GET', '/api/v1/sources')
            require(code == 200, 'OWNED_BROWSER_ORPHAN_LOOKUP')
            for row in rows:
                if row['name'] in ('Browser 1796217340340 edited', 'Browser 1796217387625 edited'):
                    require(request(api_port, 'DELETE', '/api/v1/sources/' + row['id'])[0] == 204, 'OWNED_BROWSER_ORPHAN_CLEANUP')
            name = "e2e_" + uuid4().hex
            with journal.open("a") as ledger:
                ledger.write(json.dumps({"event": "create_intended", "name": name}) + "\n")
                ledger.flush()
                os.fsync(ledger.fileno())
            code, snapshot = request(api_port, "POST", "/api/v1/sources", {"name": name, "host": host,
                "port": target_port, "database": "postgres", "username": "spike003", "password": target_password})
            require(code == 201 and isinstance(snapshot, dict), "CREATE")
            source_id = str(UUID(snapshot["id"]))
            with psycopg.connect(host="127.0.0.1", port=state["host_port"], dbname=state["database"],
                                 user=state["test_role"], password=service_password, connect_timeout=3,
                                 sslmode="disable", gssencmode="disable", require_auth="scram-sha-256",
                                 passfile=os.devnull, autocommit=True) as service:
                ciphertext = service.execute("SELECT password_encrypted FROM public.data_sources WHERE id=%s",
                                             (UUID(source_id),)).fetchone()[0]
            require(isinstance(ciphertext, str) and ciphertext, "CIPHERTEXT_MISSING")
            SECRET_BYTES += (ciphertext.encode(),)
            with journal.open("a") as ledger:
                ledger.write(json.dumps({"event": "created", "name": name, "id": source_id}) + "\n")
                ledger.flush()
                os.fsync(ledger.fileno())
            path = "/api/v1/sources/" + source_id
            started = time.monotonic()
            require(request(api_port, "POST", path + "/check") == (200, {"status": "success"}), "CHECK_SUCCESS")
            elapsed = time.monotonic() - started
            require(elapsed < 5, "CHECK_DEADLINE")
            require(request(api_port, "GET", path) == (200, snapshot), "CHECK_MUTATED")
            code, wrong_snapshot = request(api_port, "PATCH", path, {"password": wrong_password})
            require(code == 200, "PATCH_WRONG")
            with psycopg.connect(host="127.0.0.1", port=state["host_port"], dbname=state["database"],
                                 user=state["test_role"], password=service_password, connect_timeout=3,
                                 sslmode="disable", gssencmode="disable", require_auth="scram-sha-256",
                                 passfile=os.devnull, autocommit=True) as service:
                changed_token = service.execute("SELECT password_encrypted FROM public.data_sources WHERE id=%s",
                                                (UUID(source_id),)).fetchone()[0]
            require(isinstance(changed_token, str) and changed_token, "CIPHERTEXT_MISSING")
            SECRET_BYTES += (changed_token.encode(),)
            started = time.monotonic()
            code, outcome = request(api_port, "POST", path + "/check")
            require(time.monotonic() - started < 5, "WRONG_DEADLINE")
            require(code == 200 and outcome.get("status") == "failed", "WRONG_PASSWORD")
            require(request(api_port, "GET", path) == (200, wrong_snapshot), "FAILED_CHECK_MUTATED")
            code, restored = request(api_port, "PATCH", path, {"password": target_password})
            require(code == 200, "PATCH_RESTORE")
            with psycopg.connect(host="127.0.0.1", port=state["host_port"], dbname=state["database"],
                                 user=state["test_role"], password=service_password, connect_timeout=3,
                                 sslmode="disable", gssencmode="disable", require_auth="scram-sha-256",
                                 passfile=os.devnull, autocommit=True) as service:
                restored_token = service.execute("SELECT password_encrypted FROM public.data_sources WHERE id=%s",
                                                 (UUID(source_id),)).fetchone()[0]
            require(isinstance(restored_token, str) and restored_token, "CIPHERTEXT_MISSING")
            SECRET_BYTES += (restored_token.encode(),)
            started = time.monotonic()
            require(request(api_port, "POST", path + "/check") == (200, {"status": "success"}), "CHECK_AFTER_PATCH")
            require(time.monotonic() - started < 5, "RESTORE_DEADLINE")
            require(request(api_port, "GET", path) == (200, restored), "RESTORED_CHECK_MUTATED")
            require(not has_sql_event(log_at(pg_log, target_offset)), "TARGET_SQL")
            combined = log_at(pg_log, target_offset) + app_log.read_bytes()
            require(all(secret not in combined for secret in SECRET_BYTES), "SECRET_LOG")
            # Browser receives synthetic credentials only through inherited environment.
            browser_ledger = private / ('v02_browser_owned_' + uuid4().hex + '.jsonl')
            browser_env = dict(os.environ, DFM_E2E_LEDGER=str(browser_ledger), DFM_E2E_REPORT=str(private/'ui-scaling-browser-results.json'), DFM_E2E_ARTIFACTS=str(private/'ui-scaling-browser-artifacts'), PLAYWRIGHT_BROWSERS_PATH=str(ROOT/'frontend/.browsers'), DFM_E2E_URL=f"http://127.0.0.1:{api_port}",
                DFM_E2E_TARGET_PORT=str(target_port), DFM_E2E_TARGET_PASSWORD=target_password)
            result = subprocess.run([str(ROOT/'frontend/node_modules/.bin/node'),
                str(ROOT/'frontend/node_modules/@playwright/test/cli.js'), 'test', '--config', 'playwright.scaling.config.ts'],
                cwd=ROOT/'frontend', env=browser_env, capture_output=True, timeout=480)
            # Raw browser diagnostics may contain field values: retain privately, never publish.
            browser_log = private / ('v02_browser_' + uuid4().hex + '.log')
            fd = os.open(browser_log, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as stream:stream.write(result.stdout+result.stderr)
            require(result.returncode == 0, 'BROWSER_E2E_FAILED')
            print('PASS browser E2E real FastAPI/PG18/PG14', flush=True)
            require(request(api_port, "DELETE", path)[0] == 204, "DELETE")
            docker_log = subprocess.run(["docker", "logs", state["container_id"]], capture_output=True, timeout=30)
            require(docker_log.returncode == 0, "SERVICE_LOG_READ")
            require(all(secret not in docker_log.stdout + docker_log.stderr for secret in SECRET_BYTES),
                    "SERVICE_LOG_SECRET")
            with journal.open("a") as ledger:
                ledger.write(json.dumps({"event": "deleted", "id": source_id}) + "\n")
                ledger.flush()
                os.fsync(ledger.fileno())
            source_id = None
            limit = time.monotonic() + 3
            while time.monotonic() < limit:
                infrastructure = children(api.pid)
                workers = [worker for parent in infrastructure for worker in children(parent)]
                if len(infrastructure) == 8 and len(workers) == 4:
                    owned_children = infrastructure + workers
                    break
                time.sleep(0.03)
            require(len(owned_children) == 12, "PROCESS_INVENTORY")
            completed = True
    finally:
        cleanup_failed = False
        if browser_ledger is not None and browser_ledger.exists() and api is not None and api.poll() is None:
            try:
                gate.verify_stand(environment)
                for line in browser_ledger.read_text().splitlines():
                    owned = json.loads(line)
                    identifier = str(UUID(owned['id']))
                    code, row = request(api_port, 'GET', '/api/v1/sources/' + identifier)
                    if code == 404:
                        continue
                    require(code == 200 and row['name'] in (owned['name'], owned['name']+' edited'), 'BROWSER_OWNED_IDENTITY')
                    require(request(api_port, 'DELETE', '/api/v1/sources/' + identifier)[0] == 204, 'BROWSER_OWNED_CLEANUP')
            except Exception:
                cleanup_failed = True
        if source_id is not None and api is not None and api.poll() is None:
            try:
                gate.verify_stand(environment)
                require(request(api_port, 'DELETE', '/api/v1/sources/' + source_id)[0] in (204,404), 'OWNED_SOURCE_CLEANUP')
                source_id = None
            except Exception:
                cleanup_failed = True
        if listener is not None:
            listener.close()
        if api is not None and api.poll() is None:
            shutdown_start = time.monotonic()
            api.terminate()
            try:
                api.wait(timeout=5)
            except subprocess.TimeoutExpired:
                api.kill()
                api.wait(timeout=5)
                cleanup_failed = True
            if time.monotonic() - shutdown_start >= 5:
                cleanup_failed = True
            for pid in owned_children:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    continue
                cleanup_failed = True
        if target is not None and target.poll() is None:
            try:
                pid_file = TARGET / "data/postmaster.pid"
                if pid_file.exists() and pid_file.read_text().splitlines()[0] == str(target.pid):
                    result = subprocess.run(["/usr/local/bin/pg_ctl", "-D", str(TARGET / "data"), "-w", "stop", "-m", "fast"], capture_output=True, timeout=10)
                    require(result.returncode == 0, "TARGET_CLEANUP")
                else:
                    target.terminate()
                    cleanup_failed = True
                target.wait(timeout=5)
            except Exception:
                cleanup_failed = True
        if source_id is not None:
            print("OWNED_SOURCE_REQUIRES_CLEANUP id=" + source_id, file=sys.stderr)
            cleanup_failed = True
        if cleanup_failed:
            raise RuntimeError("CLEANUP_FAILED") from None
    if completed:
        print("PASS real production HTTP + PG18 + PG14 TLS; success/wrong/PATCH/no-SQL; first_check_seconds=" + str(round(elapsed, 3)))


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 2, "RUN_ID_REQUIRED")
        run(sys.argv[1])
    except Exception as error:
        # Exception messages can carry connection details; retain only the
        # last local call site so infrastructure failures remain diagnosable.
        trace = error.__traceback__
        local_line = 0
        while trace is not None:
            if trace.tb_frame.f_code.co_filename == __file__:
                local_line = trace.tb_lineno
            trace = trace.tb_next
        print("E2E FAILED: " + type(error).__name__ + " line=" + str(local_line), file=sys.stderr)
        sys.exit(1)
