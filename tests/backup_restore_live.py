"""Opt-in backup/restore verification using one attested disposable PG18 stand.

This script creates only a UUID-named database and a UUID-named synthetic row.
It never prints SQL, backups, credentials, ciphertext or raw diagnostics.
The backup and run ledger stay in the stand's owner-only directory.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import socket
import time
from uuid import UUID, uuid4

import psycopg
from cryptography.fernet import Fernet
from dataflow_manager.security.secret_file import read_secret_file
from target_sql_log import has_sql_event, verify_logging_controls
from e2e_concurrent_snapshot import write_ephemeral_tls
from e2e_pg18_pg14 import wait_target_ready

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "tests/integration"
TARGET = ROOT / "tests/spike003_86d346a49a7e493a8e200143e77f401d"


def require(condition, code):
    if not condition:
        raise RuntimeError(code)


def run(*args, data=None):
    result = subprocess.run(args, input=data, capture_output=True, timeout=90)
    require(result.returncode == 0, "COMMAND_FAILED")
    return result.stdout


def main(run_id):
    require(not any(key.startswith("PG") for key in os.environ), "AMBIENT_PG_ENV")
    uid = UUID(run_id)
    require(uid.version == 4 and uid.hex == run_id, "RUN_ID")
    registry = BASE / ("pg18_resources_" + run_id + ".json")
    state = json.loads(registry.read_text())
    private = BASE / (".pg18_" + run_id)
    require(private.is_dir() and not private.is_symlink() and private.resolve().parent == BASE
            and private.stat().st_uid == os.getuid() and private.stat().st_mode & 0o077 == 0,
            "PRIVATE_DIRECTORY")
    password_file = private / "test_password"
    require(state["test_password_file"] == str(password_file) and not password_file.is_symlink()
            and password_file.stat().st_uid == os.getuid() and password_file.stat().st_mode & 0o077 == 0,
            "PASSWORD_FILE")
    env = {"DFM_TEST_RUN_ID": str(uid), "DFM_TEST_STAND_REGISTRY": str(registry),
           "DFM_DB_HOST": "127.0.0.1", "DFM_DB_PORT": str(state["host_port"]),
           "DFM_TEST_APPROVED_CLIENT_PORT": str(state["host_port"]), "DFM_DB_NAME": state["database"],
           "DFM_DB_USER": state["test_role"], "DFM_TEST_EXPECTED_SERVER_ADDRESS": state["server_address"]}
    spec = importlib.util.spec_from_file_location("_backup_identity_gate", BASE / "isolated_pg18_gate.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    gate.verify_stand(env)
    require(state["host_port"] != 5432, "PORT")
    source_id = uuid4()
    suffix = uuid4().hex
    restore_db = "dfm_restore_" + suffix
    name = "backup_" + suffix
    # Separate owner-only locations for this synthetic fixture. They reside
    # on the same test filesystem and do not prove independent off-host backup.
    backup_dir = private / ("backup_store_" + suffix)
    key_dir = private / ("key_store_" + suffix)
    dump = backup_dir / ("backup_" + suffix + ".dump")
    keyfile = key_dir / ("backup_" + suffix + ".key")
    policy = private / ("backup_policy_" + suffix + ".toml")
    ledger = private / "backup_restore_ledger.jsonl"
    admin, cid, database = state["admin_role"], state["container_id"], state["database"]

    def record(event):
        line = json.dumps({"event": event, "restore_db": restore_db, "source_id": str(source_id),
                           "source_name": name, "dump": str(dump), "keyfile": str(keyfile),
                           "policy": str(policy)}) + "\n"
        fd = os.open(ledger, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, line.encode())
            os.fsync(fd)
        finally:
            os.close(fd)

    def admin_sql(db, statement):
        return run("docker", "exec", "-i", cid, "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                   "-U", admin, "-d", db, data=(statement + "\n").encode())

    require(admin_sql("postgres", "SELECT count(*) FROM pg_catalog.pg_database WHERE datname='" + restore_db + "';").strip() == b"0", "COLLISION")
    password = read_secret_file(str(password_file))
    key = Fernet.generate_key()
    target_state = json.loads((TARGET / "resources.json").read_text())
    require(target_state["directory"] == str(TARGET) and target_state["server_version"] == "14.17", "TARGET_IDENTITY")
    host, raw_port = target_state["endpoint"].split(":")
    target_port = int(raw_port)
    require(host == "127.0.0.1" and target_port not in (5432, state["host_port"]), "TARGET_PORT")
    for option, expected in (("listen_addresses", host), ("port", str(target_port)), ("ssl", "on"),
                             ("ssl_cert_file", str(TARGET / "server.pem")),
                             ("ssl_key_file", str(TARGET / "server.key")),
                             ("hba_file", str(TARGET / "data/pg_hba.conf")), ("log_statement", "all")):
        probe = subprocess.run(["/usr/local/bin/postgres", "-D", str(TARGET / "data"), "-C", option],
                               capture_output=True, timeout=5)
        require(probe.returncode == 0 and probe.stdout.decode().strip() == expected, "TARGET_CONFIG")
    require(subprocess.run(["/usr/local/bin/pg_ctl", "-D", str(TARGET / "data"), "status"],
                           capture_output=True, timeout=5).returncode == 3, "TARGET_NOT_STOPPED")
    require((TARGET / "data/pg_hba.conf").read_text().splitlines() == [
        "local all all trust", "hostssl all all 127.0.0.1/32 scram-sha-256",
        "hostnossl all all 127.0.0.1/32 reject"], "TARGET_HBA")
    tls_dir = private / ("backup_tls_" + suffix)
    ca_path, cert_path, key_path = write_ephemeral_tls(tls_dir)
    plain = read_secret_file(str(TARGET / "synthetic_password")).strip().encode()
    token = Fernet(key).encrypt(plain).decode()
    inserted = created = False
    target = None
    record("intended")
    try:
        backup_dir.mkdir(mode=0o700)
        key_dir.mkdir(mode=0o700)
        record("private_directories_created")
        key_fd = os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            require(os.write(key_fd, key) == len(key), "KEY_BACKUP_FAILED")
            os.fsync(key_fd)
        finally:
            os.close(key_fd)
        record("key_backup_created")
        with psycopg.connect(host="127.0.0.1", port=state["host_port"], dbname=database,
                             user=state["test_role"], password=password, connect_timeout=3,
                             sslmode="disable", gssencmode="disable", require_auth="scram-sha-256",
                             passfile=os.devnull) as con:
            identity = con.execute("SELECT current_database(),current_user,current_setting('server_version_num'),host(inet_server_addr()),inet_server_port()").fetchone()
            require(identity == (database, state["test_role"], "180006", state["server_address"], 5432), "DB_IDENTITY")
            con.execute("INSERT INTO public.data_sources (id,name,host,port,database_name,username,password_encrypted) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                        (source_id, name, host, target_port, "postgres", "spike003", token))
            con.commit()
            inserted = True
        record("source_created")
        gate.verify_stand(env)
        fd = os.open(dump, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as stream:
            result = subprocess.run(["docker", "exec", cid, "pg_dump", "-Fc", "-U", admin, "-d", database],
                                    stdout=stream, stderr=subprocess.PIPE, timeout=120)
        require(result.returncode == 0 and dump.stat().st_size > 0, "DUMP_FAILED")
        record("dump_created")
        gate.verify_stand(env)
        admin_sql("postgres", "CREATE DATABASE " + restore_db + ";")
        created = True
        record("restore_database_created")
        with dump.open("rb") as stream:
            result = subprocess.run(["docker", "exec", "-i", cid, "pg_restore", "--exit-on-error", "--no-owner",
                                     "--no-acl", "-U", admin, "-d", restore_db], stdin=stream,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=120)
        require(result.returncode == 0, "RESTORE_FAILED")
        result = admin_sql(restore_db, "SELECT password_encrypted FROM public.data_sources WHERE id='" + str(source_id) + "' AND name='" + name + "';").decode().strip()
        restored_key = read_secret_file(str(keyfile), max_bytes=44).encode()
        require(result == token and Fernet(restored_key).decrypt(result.encode()) == plain, "RESTORE_MISMATCH")
        require(admin_sql(restore_db, "SELECT version_num FROM public.alembic_version;").strip() == b"0002_host_policy", "REVISION_MISMATCH")
        # Runtime role gets only the same application-table privileges on
        # the unique restored DB, never administrative privileges.
        role = state["test_role"]
        gate.verify_stand(env)
        admin_sql(restore_db, f"GRANT USAGE ON SCHEMA public TO {role}; GRANT SELECT, INSERT, UPDATE, DELETE ON public.data_sources TO {role};")
        record("restore_runtime_granted")
        fd = os.open(policy, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as stream:
            stream.write(f'version=1\n[[targets]]\nhost="127.0.0.1"\nports=[{target_port}]\ncidrs=["127.0.0.1/32"]\n')
        record("policy_created")
        log = TARGET / "postgres.log"
        offset = log.stat().st_size
        with log.open("ab") as output:
            target = subprocess.Popen(["/usr/local/bin/postgres", "-D", str(TARGET / "data"),
                                      "-c", "ssl_cert_file=" + str(cert_path), "-c", "ssl_key_file=" + str(key_path)],
                                      stdout=output, stderr=output)
            wait_target_ready(target, host, target_port)
            # Positive control proves target statement logging works; exclude
            # this explicit observer query from the subsequent no-SQL window.
            with psycopg.connect(host=host, port=target_port, dbname="postgres", user="spike003",
                                 password=plain.decode(), sslmode="verify-full", sslrootcert=str(ca_path),
                                 sslcertmode="disable", gssencmode="disable", require_auth="scram-sha-256", passfile=os.devnull,
                                 connect_timeout=3, autocommit=True) as observer:
                verify_logging_controls(observer, lambda pos: log.read_bytes()[pos:], offset)
            offset = log.stat().st_size
            from fastapi.testclient import TestClient
            from dataflow_manager.main import app
            app_env = {"DFM_DB_HOST": "127.0.0.1", "DFM_DB_PORT": str(state["host_port"]),
                "DFM_DB_NAME": restore_db, "DFM_DB_USER": role, "DFM_DB_PASSWORD_FILE": str(password_file),
                "DFM_DB_POOL_SIZE": "2", "DFM_DB_MAX_OVERFLOW": "1", "DFM_DB_POOL_TIMEOUT": "5",
                "DFM_DB_CONNECT_TIMEOUT": "3", "DFM_DB_POOL_PRE_PING": "true", "DFM_DB_POOL_RECYCLE": "1800",
                "DFM_DB_ISOLATION_LEVEL": "READ COMMITTED", "DATAFLOW_FERNET_KEY_FILE": str(keyfile),
                "DATAFLOW_NETWORK_POLICY": str(policy), "DATAFLOW_SOURCE_CA": str(ca_path)}
            saved = dict(os.environ)
            try:
                for k in tuple(os.environ):
                    if k.startswith("DFM_DB_") or k.startswith("DATAFLOW_"):
                        del os.environ[k]
                os.environ.update(app_env)
                with TestClient(app, base_url="http://127.0.0.1") as client:
                    path = "/api/v1/sources/" + str(source_id)
                    before = client.get(path)
                    require(before.status_code == 200 and before.json()["name"] == name, "RESTORED_HTTP_GET")
                    started = time.monotonic()
                    check = client.post(path + "/check")
                    require(check.status_code == 200 and check.json() == {"status": "success"}
                            and time.monotonic() - started < 5, "RESTORED_HTTP_CHECK")
                    require(client.get(path).json() == before.json(), "CHECK_MUTATED")
                    patch = client.patch(path, json={"name": name + "_updated"})
                    require(patch.status_code == 200 and patch.json()["name"] == name + "_updated", "RESTORED_HTTP_PATCH")
                    require(client.delete(path).status_code == 204 and client.get(path).status_code == 404,
                            "RESTORED_HTTP_DELETE")
            finally:
                os.environ.clear()
                os.environ.update(saved)
            require(not has_sql_event(log.read_bytes()[offset:]), "TARGET_SQL_OBSERVED")
        record("restored_http_crud_and_check_verified")
        record("verified")
    finally:
        failures = []
        try:
            if target is not None and target.poll() is None:
                pidfile = TARGET / "data/postmaster.pid"
                require(pidfile.exists() and pidfile.read_text().splitlines()[0] == str(target.pid), "TARGET_OWNERSHIP")
                result = subprocess.run(["/usr/local/bin/pg_ctl", "-D", str(TARGET / "data"), "-w", "stop", "-m", "fast"],
                                        capture_output=True, timeout=10)
                require(result.returncode == 0, "TARGET_CLEANUP")
                target.wait(timeout=5)
                record("target_stopped")
        except Exception:
            failures.append("TARGET_CLEANUP_FAILED")
        # A failure in one cleanup must not skip the others. Revalidate the
        # service identity before any SQL; never clean an unverified stand.
        try:
            gate.verify_stand(env)
            if inserted:
                with psycopg.connect(host="127.0.0.1", port=state["host_port"], dbname=database,
                                     user=state["test_role"], password=password, connect_timeout=3,
                                     sslmode="disable", gssencmode="disable", require_auth="scram-sha-256",
                                     passfile=os.devnull) as con:
                    deleted = con.execute("DELETE FROM public.data_sources WHERE id=%s AND name=%s", (source_id, name))
                    require(deleted.rowcount == 1, "SOURCE_CLEANUP_FAILED")
                    con.commit()
                record("source_deleted")
        except Exception:
            failures.append("SOURCE_CLEANUP_FAILED")
        try:
            if created:
                gate.verify_stand(env)
                admin_sql("postgres", "DROP DATABASE " + restore_db + ";")
                record("restore_database_dropped")
        except Exception:
            failures.append("RESTORE_DB_CLEANUP_FAILED")
        if failures:
            record("cleanup_failed")
            raise RuntimeError("CLEANUP_FAILED") from None
    print("PASS backup/restore: custom dump, migration revision, decrypt, restored HTTP CRUD/check, owned cleanup")


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 2, "RUN_ID_REQUIRED")
        main(sys.argv[1])
    except Exception as error:
        trace = error.__traceback__
        while trace is not None and trace.tb_next is not None and trace.tb_next.tb_next is not None:
            trace = trace.tb_next
        print("BACKUP_RESTORE_FAILED " + type(error).__name__ + " line=" + str(trace.tb_lineno if trace else 0), file=sys.stderr)
        sys.exit(1)
