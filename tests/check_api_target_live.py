"""Real HTTP + PG14 TLS target with a fake service DB. No resource cleanup.

The service database is intentionally simulated. This is not a PG18 service
database integration test and never claims to be one.
"""
import asyncio
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "tests/spike003_86d346a49a7e493a8e200143e77f401d"
SOURCE_ID = UUID("decaabb0-1234-4123-8123-123456789abc")
BAD_AUTH_ID = UUID("decaabb0-1234-4123-8123-123456789abd")
DNS_ID = UUID("decaabb0-1234-4123-8123-123456789abe")


async def serve(fd, target_port):
    from cryptography.fernet import Fernet
    import dataflow_manager.main as main
    import dataflow_manager.services.sources as sources
    import uvicorn

    class Session:
        def begin(self): pass
        def rollback(self): pass
        def close(self): pass

    class Engine:
        def dispose(self): pass

    key = Fernet.generate_key()
    password = (TARGET / "synthetic_password").read_text().strip()
    token = Fernet(key).encrypt(password.encode()).decode()
    wrong_token = Fernet(key).encrypt(b"synthetic-incorrect-password").decode()
    item = SimpleNamespace(host="127.0.0.1", port=target_port, database_name="postgres",
                           username="spike003", password_encrypted=token)
    bad_auth = SimpleNamespace(host=item.host, port=item.port, database_name=item.database_name,
                               username=item.username, password_encrypted=wrong_token)
    dns_item = SimpleNamespace(host="localhost", port=item.port, database_name=item.database_name,
                               username=item.username, password_encrypted=token)

    class Repo:
        def __init__(self, _work): pass
        def get(self, identifier):
            if identifier == SOURCE_ID: return item
            if identifier == BAD_AUTH_ID: return bad_auth
            if identifier == DNS_ID: return dns_item
            return None

    sources.SourceRepository = Repo
    main._initialize_database = lambda: (Engine(), Session)
    os.environ["DATAFLOW_FERNET_KEY"] = key.decode()
    os.environ["DATAFLOW_NETWORK_POLICY"] = os.environ.get("DFM_FAKE_POLICY", str(TARGET / "check_policy.toml"))
    os.environ["DATAFLOW_SOURCE_CA"] = str(TARGET / os.environ.get("DFM_FAKE_TARGET_CA", "ca.pem"))
    sock = socket.socket(fileno=fd)
    config = uvicorn.Config(main.app, log_level="critical", access_log=False, timeout_graceful_shutdown=2)
    await uvicorn.Server(config).serve(sockets=[sock])


def run():
    registry_path = TARGET / "resources.json"
    registry = json.loads(registry_path.read_text())
    assert registry["directory"] == str(TARGET) and registry["server_version"] == "14.17"
    assert registry["endpoint"].startswith("127.0.0.1:")
    target_port = int(registry["endpoint"].split(":")[-1])
    assert (TARGET / "data/pg_hba.conf").read_text().splitlines() == [
        "local all all trust", "hostssl all all 127.0.0.1/32 scram-sha-256",
        "hostnossl all all 127.0.0.1/32 reject"]
    for option, expected in (("listen_addresses", "127.0.0.1"), ("ssl", "on"), ("port", str(target_port)),
                             ("ssl_cert_file", str(TARGET / "server.pem")),
                             ("ssl_key_file", str(TARGET / "server.key")),
                             ("hba_file", str(TARGET / "data/pg_hba.conf"))):
        value = subprocess.run(["/usr/local/bin/postgres", "-D", str(TARGET / "data"), "-C", option],
                               capture_output=True, text=True, check=True).stdout.strip()
        assert value == expected
    probe = subprocess.run(["/usr/local/bin/pg_ctl", "-D", str(TARGET / "data"), "status"], capture_output=True)
    assert probe.returncode == 3
    policy = TARGET / "check_policy.toml"
    policy.write_text(f'version=1\n[[targets]]\nhost="127.0.0.1"\nports=[{target_port}]\ncidrs=["127.0.0.1/32"]\n'
                      f'[[targets]]\nhost="localhost"\nports=[{target_port}]\ncidrs=["127.0.0.1/32","::1/128"]\n')
    registry["check_api_policy"] = str(policy)
    api_log_path = TARGET / "check_api.log"
    registry["check_api_log"] = str(api_log_path)
    registry["check_api_live"] = {"state": "starting", "service_db": "fake"}
    registry_path.write_text(json.dumps(registry, indent=2) + "\n")
    target_process = api_process = None
    listener = None
    log_path = TARGET / "postgres.log"
    log_offset = log_path.stat().st_size
    api_log_offset = api_log_path.stat().st_size if api_log_path.exists() else 0
    with log_path.open("ab") as pglog, api_log_path.open("ab") as apilog:
        try:
            target_process = subprocess.Popen(["/usr/local/bin/postgres", "-D", str(TARGET / "data")],
                                              stdout=pglog, stderr=pglog)
            registry["check_api_live"]["target_pid"] = target_process.pid
            registry_path.write_text(json.dumps(registry, indent=2) + "\n")
            pid_path = TARGET / "data/postmaster.pid"
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                if target_process.poll() is not None:
                    raise RuntimeError("fixture server exited")
                if pid_path.exists() and pid_path.read_text().splitlines()[0] == str(target_process.pid):
                    with socket.socket() as test:
                        test.settimeout(0.1)
                        if test.connect_ex(("127.0.0.1", target_port)) == 0:
                            break
                time.sleep(0.05)
            else:
                raise RuntimeError("fixture server did not start")

            listener = socket.socket()
            listener.bind(("127.0.0.1", 0))
            listener.listen(20)
            port = listener.getsockname()[1]
            api_process = subprocess.Popen([sys.executable, "-B", __file__, "--server", str(listener.fileno()),
                                            str(target_port)], pass_fds=(listener.fileno(),),
                                           stdout=apilog, stderr=apilog)
            registry["check_api_live"].update(api_pid=api_process.pid, api_port=port, state="running")
            registry_path.write_text(json.dumps(registry, indent=2) + "\n")
            listener.close()
            listener = None

            def request(method, path):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=7)
                try:
                    conn.request(method, path)
                    response = conn.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    conn.close()

            deadline = time.monotonic() + 10
            while True:
                try:
                    if request("GET", "/health") == (200, {"status": "ok"}): break
                except (OSError, http.client.HTTPException):
                    pass
                if time.monotonic() > deadline or api_process.poll() is not None:
                    raise RuntimeError("fixture API did not start")
                time.sleep(0.05)
            start = time.monotonic()
            status, body = request("POST", f"/api/v1/sources/{SOURCE_ID}/check")
            elapsed = time.monotonic() - start
            assert status == 200 and body == {"status": "success"} and elapsed <= 5
            status, body = request("POST", f"/api/v1/sources/{BAD_AUTH_ID}/check")
            assert status == 200 and body == {"status": "failed", "error_category": "unknown_error"}
            assert "synthetic-incorrect-password" not in json.dumps(body)
            before_dns = log_path.stat().st_size
            status, body = request("POST", f"/api/v1/sources/{DNS_ID}/check")
            assert status == 200 and body == {"status": "failed", "error_category": "unknown_error"}
            with log_path.open("rb") as stream:
                stream.seek(before_dns)
                assert b"connection received" in stream.read(), "OS DNS path did not reach target"
            assert request("POST", "/api/v1/sources/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/check")[0] == 404
            with log_path.open("rb") as stream:
                stream.seek(log_offset)
                pg_log = stream.read()
                assert b"statement:" not in pg_log
            with api_log_path.open("rb") as stream:
                stream.seek(api_log_offset)
                app_log = stream.read()
            secret_marker = (TARGET / "synthetic_password").read_bytes().strip()
            assert secret_marker not in app_log + pg_log and b"synthetic-incorrect-password" not in app_log + pg_log
            registry["check_api_live"].update(state="passed", duration_seconds=round(elapsed, 3))
        except BaseException as error:
            registry["check_api_live"].update(state="failed", failure_type=type(error).__name__)
            print("FAIL real HTTP + target:", type(error).__name__)
            raise SystemExit(1) from None
        finally:
            if listener is not None: listener.close()
            try:
                if api_process is not None and api_process.poll() is None:
                    api_process.terminate()
                    try:
                        api_process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        api_process.kill()  # This is our exact Popen child.
                        api_process.wait(timeout=5)
                registry["check_api_live"]["api_stopped"] = api_process is None or api_process.poll() is not None
            except Exception:
                registry["check_api_live"]["api_stopped"] = False
                registry["check_api_live"]["state"] = "cleanup failed"
            try:
                if target_process is not None and target_process.poll() is None:
                    own = pid_path.exists() and pid_path.read_text().splitlines()[0] == str(target_process.pid)
                    if own:
                        stop = subprocess.run(["/usr/local/bin/pg_ctl", "-D", str(TARGET / "data"), "-w", "stop", "-m", "fast"],
                                              capture_output=True)
                        registry["check_api_live"]["target_stop"] = "stopped" if stop.returncode == 0 else "STOP FAILED"
                    else:
                        # Only our directly spawned process is signalled, never
                        # an unrelated postmaster discovered in a raced pidfile.
                        target_process.terminate()
                        registry["check_api_live"]["target_stop"] = "ownership not established"
                    target_process.wait(timeout=5)
            except Exception:
                registry["check_api_live"]["target_stop"] = "STOP FAILED"
                registry["check_api_live"]["state"] = "cleanup failed"
            finally:
                registry_path.write_text(json.dumps(registry, indent=2) + "\n")
    if registry["check_api_live"]["state"] == "cleanup failed":
        print("FAIL owned-process cleanup")
        raise SystemExit(1)
    print(f"PASS real HTTP + PG14 TLS target, fake service DB, no target SQL; elapsed={elapsed:.3f}s")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--server":
        asyncio.run(serve(int(sys.argv[2]), int(sys.argv[3])))
    else:
        run()
