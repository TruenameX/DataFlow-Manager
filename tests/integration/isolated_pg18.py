"""One-run isolated PG18 test stand. Execute only after independent review.

All resource names are UUID-scoped; synthetic secrets are created with 0600
permissions under an ignored directory. This file never touches port 5432 on
host or any existing container/volume/database. No cleanup is implicit.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from uuid import uuid4

from alembic import command
from alembic.config import Config
from dataclasses import replace
from sqlalchemy import text

from dataflow_manager.db.config import load_database_config
from dataflow_manager.db.session import _create_intermediate_resources

ROOT = Path(__file__).resolve().parents[2]
BASE = Path(__file__).resolve().parent
IMAGE = "postgres:18.6-bookworm"
DIGEST = "sha256:f1ea2a1a4fb7b68d4836be1fdcb8a6466a89b072158bf9d97663600538c294c5"


def run(*args, data=None):
    result = subprocess.run(args, input=data, capture_output=True, timeout=180)
    if result.returncode:
        raise RuntimeError("COMMAND_FAILED: " + args[0] + " " + args[1])
    return result.stdout.decode("utf-8").strip()


def docker(*args, data=None):
    return run("docker", *args, data=data)


def sql(container, admin, database, statement):
    # psql receives SQL only on stdin; raw output/errors never reach console.
    return docker("exec", "-i", container, "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                  "-U", admin, "-d", database, data=(statement + "\n").encode())


def logs(container):
    result = subprocess.run(["docker", "logs", container], capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError("LOG_READ_FAILED")
    return (result.stdout + result.stderr).decode("utf-8", "replace")


def main(*, revision="0002_host_policy"):
    run_id = uuid4().hex
    name = "dfm_pg18_" + run_id
    network = name + "_net"
    volume = name + "_vol"
    db = "task005_" + run_id
    admin = "admin_" + run_id
    prep = "task005_prep_" + run_id
    role = "task005_test_" + run_id
    private = BASE / (".pg18_" + run_id)
    private.mkdir(mode=0o700)
    (private / ".gitignore").write_text("*\n")
    passwords = [secrets.token_hex(32) for _ in range(3)]
    password_file = private / "admin_password"
    fd = os.open(password_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(passwords[0])
    for filename, password in (("prep_password", passwords[1]), ("test_password", passwords[2])):
        fd = os.open(private / filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as stream:
            stream.write(password)
    registry = BASE / ("pg18_resources_" + run_id + ".json")
    state = {"run_id": run_id, "container": name, "network": network, "volume": volume,
             "database": db, "admin_role": admin, "preparation_role": prep, "test_role": role,
             "private_dir": str(private), "image": IMAGE, "digest": DIGEST, "status": "planned"}

    def record(status):
        state["status"] = status
        registry.write_text(json.dumps(state, indent=2) + "\n")

    record("planned")
    image = json.loads(docker("image", "inspect", IMAGE))[0]
    if not any(d.endswith("@" + DIGEST) for d in (image.get("RepoDigests") or [])):
        raise RuntimeError("IMAGE_DIGEST_MISMATCH")
    state["image_id"] = image["Id"]
    record("image_verified")
    # Identity is recorded before each Docker mutation, never reuse existing names.
    if docker("ps", "-aq", "--filter", "name=^/" + name + "$"):
        raise RuntimeError("CONTAINER_COLLISION")
    if docker("volume", "ls", "-q", "--filter", "name=^" + volume + "$"):
        raise RuntimeError("VOLUME_COLLISION")
    if docker("network", "ls", "-q", "--filter", "name=^" + network + "$"):
        raise RuntimeError("NETWORK_COLLISION")
    label = "dfm.test.run=" + run_id
    docker("network", "create", "--driver", "bridge", "--label", label, network)
    record("network_created")
    docker("volume", "create", "--label", label, volume)
    record("volume_created")
    cid = docker("run", "-d", "--name", name, "--label", label,
                 "--network", network, "-p", "127.0.0.1::5432",
                 "-v", volume + ":/var/lib/postgresql",
                 "-v", str(password_file) + ":/run/dfm_admin_password:ro",
                 "-e", "POSTGRES_USER=" + admin, "-e", "POSTGRES_DB=postgres",
                 "-e", "POSTGRES_PASSWORD_FILE=/run/dfm_admin_password",
                 "-e", "POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 --auth-local=trust",
                 image["Id"], "postgres", "-c", "log_statement=none", "-c", "log_min_error_statement=panic",
                 "-c", "log_error_verbosity=terse",
                 "-c", "log_duration=off", "-c", "log_min_duration_statement=-1")
    state["container_id"] = cid
    record("container_created")

    def inspect_identity():
        info = json.loads(docker("inspect", cid))[0]
        if (info["Id"] != cid or info["Name"] != "/" + name
                or info["Config"]["Labels"].get("dfm.test.run") != run_id
                or info["Image"] != image["Id"] or not info["State"]["Running"]):
            raise RuntimeError("CONTAINER_IDENTITY_FAILED")
        net = json.loads(docker("network", "inspect", network))[0]
        if (net["Labels"].get("dfm.test.run") != run_id
                or set((net.get("Containers") or {}).keys()) != {cid}
                or set(info["NetworkSettings"]["Networks"]) != {network}):
            raise RuntimeError("NETWORK_IDENTITY_FAILED")
        mounts = info["Mounts"]
        if not any(m.get("Name") == volume and m.get("Destination") == "/var/lib/postgresql" for m in mounts):
            raise RuntimeError("VOLUME_IDENTITY_FAILED")
        ports = info["NetworkSettings"]["Ports"]["5432/tcp"]
        if len(ports) != 1 or ports[0]["HostIp"] != "127.0.0.1":
            raise RuntimeError("PORT_IDENTITY_FAILED")
        port = int(ports[0]["HostPort"])
        if port == 5432 or not 1024 <= port <= 65535:
            raise RuntimeError("PORT_IDENTITY_FAILED")
        address = info["NetworkSettings"]["Networks"][network]["IPAddress"]
        if "host_port" in state and (port, address) != (state["host_port"], state["server_address"]):
            raise RuntimeError("CONTAINER_IDENTITY_CHANGED")
        return port, address

    port, address = inspect_identity()
    state.update(host_port=port, server_address=address)
    record("container_running")
    deadline = time.monotonic() + 45
    while True:
        probe = subprocess.run(["docker", "exec", cid, "pg_isready", "-U", admin, "-d", "postgres"],
                               capture_output=True)
        if probe.returncode == 0:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError("POSTGRES_STARTUP_TIMEOUT")
        time.sleep(.25)
    inspect_identity()
    audit = sql(cid, admin, "postgres", "SELECT current_user, current_database(), current_setting('server_version_num'), "
        "current_setting('server_encoding'), current_setting('password_encryption'), current_setting('log_statement'), "
        "current_setting('log_min_error_statement'), current_setting('log_error_verbosity'), current_setting('log_duration'), current_setting('log_min_duration_statement'), "
        "current_setting('shared_preload_libraries'), current_setting('session_preload_libraries'), current_setting('local_preload_libraries');")
    if audit != admin + "|postgres|180006|UTF8|scram-sha-256|none|panic|terse|off|-1|||":
        raise RuntimeError("AUDIT_CONFIGURATION_FAILED")
    if sql(cid, admin, "postgres", "SELECT count(*) FROM pg_event_trigger;") != "0":
        raise RuntimeError("AUDIT_TRIGGER_FAILED")
    for query in ("SELECT count(*) FROM pg_file_settings WHERE error IS NOT NULL;",
                  "SELECT count(*) FROM pg_db_role_setting;",
                  "SELECT count(*) FROM pg_extension WHERE extname <> 'plpgsql';"):
        if sql(cid, admin, "postgres", query) != "0":
            raise RuntimeError("AUDIT_HOOK_FAILED")
    if sql(cid, admin, "postgres", "SHOW data_directory;") != "/var/lib/postgresql/18/docker":
        raise RuntimeError("DATA_DIRECTORY_IDENTITY_FAILED")
    if sql(cid, admin, "postgres", "SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL OR (type LIKE 'host%' AND auth_method <> 'scram-sha-256');") != "0":
        raise RuntimeError("HBA_POLICY_FAILED")
    if sql(cid, admin, "postgres", "SELECT count(*) FROM pg_collation WHERE collname = 'pg_unicode_fast' AND collnamespace = 'pg_catalog'::regnamespace;") != "1":
        raise RuntimeError("COLLATION_PROFILE_FAILED")
    # Controlled diagnostic positive control: ensure the scanned channel is real.
    marker = "dfm_audit_" + run_id
    sql(cid, admin, "postgres", "DO $$ BEGIN RAISE LOG '" + marker + "'; END $$;")
    if marker not in logs(cid):
        raise RuntimeError("AUDIT_POSITIVE_CONTROL_FAILED")
    negative = "dfm_secret_negative_" + run_id
    failed = subprocess.run(["docker", "exec", "-i", cid, "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                             "-U", admin, "-d", "postgres"],
                            input=("SELECT 1 / 0 /* " + negative + " */;\n").encode(), capture_output=True)
    if failed.returncode == 0 or negative in logs(cid):
        raise RuntimeError("AUDIT_NEGATIVE_CONTROL_FAILED")
    row_marker = "dfm_failing_row_" + run_id
    before = logs(cid)
    failed_row = subprocess.run(["docker", "exec", "-i", cid, "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                                 "-U", admin, "-d", "postgres"],
        input=("CREATE TEMP TABLE dfm_probe(secret text, port integer CHECK (port > 0));\n"
               "INSERT INTO dfm_probe VALUES ('" + row_marker + "', 0);\n").encode(), capture_output=True)
    after = logs(cid)
    if (failed_row.returncode == 0 or not after.startswith(before)
            or "ERROR:" not in after[len(before):] or row_marker in after[len(before):]):
        raise RuntimeError("AUDIT_ROW_CONTROL_FAILED")
    inspect_identity()
    # Passwords are hex-only, delivered through a local Unix socket via psql
    # stdin; explicit settings above prevent statement/error logging.
    sql(cid, admin, "postgres", f"CREATE ROLE {prep} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD '{passwords[1]}'; "
        f"CREATE ROLE {role} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD '{passwords[2]}';")
    record("roles_created")
    sql(cid, admin, "postgres", f"CREATE DATABASE {db};")
    record("database_created")
    sql(cid, admin, "postgres", f"REVOKE CONNECT, TEMP ON DATABASE {db} FROM PUBLIC; GRANT CONNECT ON DATABASE {db} TO {prep}, {role};")
    sql(cid, admin, db, f"GRANT USAGE, CREATE ON SCHEMA public TO {prep};")
    verifiers = sql(cid, admin, "postgres", f"SELECT rolpassword FROM pg_authid WHERE rolname IN ('{prep}','{role}');").splitlines()
    if len(verifiers) != 2 or any(not item.startswith("SCRAM-SHA-256$") for item in verifiers):
        raise RuntimeError("AUTH_VERIFIER_FAILED")
    if sql(cid, admin, "postgres", f"SELECT count(*) FROM pg_roles WHERE rolname IN ('{prep}','{role}') AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR NOT rolcanlogin);") != "0":
        raise RuntimeError("ROLE_ATTRIBUTES_FAILED")
    if sql(cid, admin, "postgres", f"SELECT count(*) FROM pg_auth_members WHERE member IN (SELECT oid FROM pg_roles WHERE rolname IN ('{prep}','{role}'));") != "0":
        raise RuntimeError("ROLE_MEMBERSHIP_FAILED")
    if sql(cid, admin, "postgres", f"SELECT has_database_privilege('{prep}', '{db}', 'CONNECT'), has_database_privilege('{role}', '{db}', 'CONNECT'), has_database_privilege('{role}', '{db}', 'CREATE'), has_database_privilege('{role}', '{db}', 'TEMP');") != "t|t|f|f":
        raise RuntimeError("ROLE_PRIVILEGES_FAILED")
    if any(secret in logs(cid) for secret in passwords + verifiers):
        raise RuntimeError("AUDIT_SECRET_LEAK")
    record("roles_and_database_configured")

    environment = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    environment.update({"DFM_DB_HOST": "127.0.0.1", "DFM_DB_PORT": str(port), "DFM_DB_NAME": db,
        "DFM_DB_USER": role, "DFM_DB_PASSWORD": passwords[2], "DFM_DB_POOL_SIZE": "2", "DFM_DB_MAX_OVERFLOW": "1",
        "DFM_DB_POOL_TIMEOUT": "5", "DFM_DB_CONNECT_TIMEOUT": "3", "DFM_DB_POOL_PRE_PING": "true",
        "DFM_DB_POOL_RECYCLE": "1800", "DFM_DB_ISOLATION_LEVEL": "READ COMMITTED",
        "DFM_TEST_INTEGRATION": "YES", "DFM_TEST_OWNER_APPROVED": "YES", "DFM_TEST_ISOLATED_SERVER": "YES",
        "DFM_TEST_SQL_APPROVED": "YES", "DFM_TEST_INVENTORY_VERIFIED": "YES", "DFM_TEST_APPROVED_DATABASE": db,
        "DFM_TEST_APPROVED_TEST_ROLE": role, "DFM_TEST_PREPARATION_ROLE": prep,
        "DFM_TEST_EXCLUDED_RESOURCES": "dataflow_pgdata,task004_4ad4a493c281,dataflow_app,dataflow_test",
        "DFM_TEST_RUN_ID": str(__import__("uuid").UUID(hex=run_id)), "DFM_TEST_EXPECTED_SERVER_ADDRESS": address,
        "DFM_TEST_APPROVED_CLIENT_PORT": str(port), "DFM_TEST_STAND_REGISTRY": str(registry),
        "DFM_TEST_LEDGER_PATH": str(BASE / ("task005_ledger_" + run_id + ".jsonl"))})
    config = load_database_config(environment)
    prep_config = replace(config, user=prep, password=passwords[1])
    inspect_identity()
    if sql(cid, admin, "postgres", "SHOW data_directory;") != "/var/lib/postgresql/18/docker":
        raise RuntimeError("DATA_DIRECTORY_IDENTITY_FAILED")
    engine, _ = _create_intermediate_resources(prep_config)
    try:
        with engine.begin() as connection:
            identity = connection.execute(text("SELECT current_database(),current_user,current_setting('server_version_num'),host(inet_server_addr()),inet_server_port(),current_setting('server_encoding')" )).one()
            if tuple(identity) != (db, prep, "180006", address, 5432, "UTF8"):
                raise RuntimeError("PREPARATION_IDENTITY_FAILED")
            inspect_identity()
            if sql(cid, admin, "postgres", "SELECT current_setting('log_statement'), current_setting('log_min_error_statement'), current_setting('log_error_verbosity'), current_setting('data_directory');") != "none|panic|terse|/var/lib/postgresql/18/docker":
                raise RuntimeError("PREPARATION_AUDIT_FAILED")
            alembic = Config(str(ROOT / "alembic.ini"))
            alembic.attributes["connection"] = connection
            command.upgrade(alembic, revision)
            connection.execute(text("CREATE TABLE task005_probe (probe_id text PRIMARY KEY, value text NOT NULL)"))
            connection.execute(text(f"GRANT USAGE ON SCHEMA public TO {role}"))
            connection.execute(text(f"GRANT SELECT, INSERT ON task005_probe TO {role}"))
            connection.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON data_sources TO {role}"))
            if revision in ("0003_metadata_snapshots", "0004_pipelines", "0005_execution"):
                connection.execute(text(f"GRANT SELECT, INSERT, DELETE ON metadata_snapshots TO {role}"))
            if revision in ("0004_pipelines", "0005_execution"):
                connection.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON pipelines TO {role}"))
                connection.execute(text(f"GRANT SELECT, INSERT, DELETE ON pipeline_versions TO {role}"))
            if revision == "0005_execution":
                for table in ("execution_target_grants","execution_runs","execution_nodes","execution_target_outcomes","execution_events"):
                    connection.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {role}"))
    finally:
        engine.dispose()
    record("migrated")
    inspect_identity()
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/integration"], cwd=ROOT,
                            env=environment, capture_output=True, timeout=600)
    post_verifiers = sql(cid, admin, "postgres", f"SELECT rolpassword FROM pg_authid WHERE rolname IN ('{admin}','{prep}','{role}');").splitlines()
    if len(post_verifiers) != 3 or any(not value.startswith("SCRAM-SHA-256$") for value in post_verifiers):
        raise RuntimeError("POSTTEST_VERIFIER_FAILED")
    markers = ["synthetic-encrypted-token", "synthetic-conflict-password", "synthetic-http-credential-one",
               "synthetic-http-credential-two", "synthetic-long-password-111", "synthetic-new"]
    if any(value in logs(cid) for value in passwords + post_verifiers + markers):
        record("posttest_log_audit_failed")
        raise RuntimeError("POSTTEST_SECRET_LEAK")
    # Save no raw logs or secrets; emit only an aggregate status.
    import re
    report = (result.stdout + result.stderr).decode("utf-8", "replace")
    summary = re.findall(r"\d+ (?:passed|failed|skipped|error(?:s)?)", report)
    state["pytest_returncode"] = result.returncode
    state["pytest_summary"] = summary
    state["test_password_file"] = str(private / "test_password")
    state["credential_status"] = "original_synthetic_audited"
    state["log_error_verbosity"] = "terse"
    state["posttest_log_audit"] = {"status": "passed", "passwords": 3, "verifiers": 3, "test_markers": 6}
    record("tests_finished")
    print(json.dumps({"registry": str(registry), "pytest_returncode": result.returncode, "pytest_summary": summary}))
    if result.returncode:
        raise RuntimeError("INTEGRATION_TESTS_FAILED")
    return registry


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("FAILED: " + type(error).__name__, file=sys.stderr)
        sys.exit(1)
