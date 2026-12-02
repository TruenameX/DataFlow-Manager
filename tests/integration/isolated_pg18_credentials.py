"""Rotate one synthetic test-role password in the reviewed disposable PG18 stand."""
import importlib.util
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from uuid import UUID

BASE = Path(__file__).resolve().parent


def execute(args, data=None, *, allow_failure=False):
    result = subprocess.run(args, input=data, capture_output=True, timeout=30)
    if not allow_failure and result.returncode:
        raise RuntimeError("COMMAND_FAILED")
    return result


def main(run_id):
    uid = UUID(run_id)
    if uid.version != 4 or uid.hex != run_id:
        raise RuntimeError("ID_REJECTED")
    path = BASE / ("pg18_resources_" + run_id + ".json")
    state = json.loads(path.read_text())
    if state["status"] != "tests_finished" or state.get("pytest_returncode") != 0:
        raise RuntimeError("STAND_NOT_READY")
    name = "dfm_pg18_" + run_id
    private = BASE / (".pg18_" + run_id)
    if private.is_symlink() or private.resolve().parent != BASE or not private.is_dir():
        raise RuntimeError("PRIVATE_DIRECTORY_REJECTED")
    registry_environment = {"DFM_TEST_RUN_ID": str(uid), "DFM_TEST_STAND_REGISTRY": str(path),
        "DFM_DB_HOST": "127.0.0.1", "DFM_DB_PORT": str(state["host_port"]),
        "DFM_TEST_APPROVED_CLIENT_PORT": str(state["host_port"]), "DFM_DB_NAME": state["database"],
        "DFM_DB_USER": state["test_role"], "DFM_TEST_EXPECTED_SERVER_ADDRESS": state["server_address"]}
    spec = importlib.util.spec_from_file_location("_dfm_stand_identity", BASE / "isolated_pg18_gate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.verify_stand(registry_environment)
    cid, admin, role = state["container_id"], state["admin_role"], state["test_role"]
    if admin != "admin_" + run_id or role != "task005_test_" + run_id:
        raise RuntimeError("ROLE_IDENTITY_REJECTED")
    psql = ["docker", "exec", "-i", cid, "psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-U", admin, "-d", "postgres"]

    def query(value):
        return execute(psql, (value + "\n").encode()).stdout.decode().strip()

    def logs():
        result = execute(["docker", "logs", cid])
        return (result.stdout + result.stderr).decode("utf-8", "replace")

    identity = query("SELECT current_user,current_database(),current_setting('server_version_num'),current_setting('data_directory'),current_setting('log_statement'),current_setting('log_min_error_statement'),current_setting('password_encryption');")
    if identity != admin + "|postgres|180006|/var/lib/postgresql/18/docker|none|panic|scram-sha-256":
        raise RuntimeError("SERVER_IDENTITY_REJECTED")
    for statement in ("SELECT count(*) FROM pg_file_settings WHERE error IS NOT NULL;",
                      "SELECT count(*) FROM pg_event_trigger;", "SELECT count(*) FROM pg_db_role_setting;",
                      "SELECT count(*) FROM pg_extension WHERE extname <> 'plpgsql';"):
        if query(statement) != "0":
            raise RuntimeError("AUDIT_REJECTED")
    marker = "dfm_rotate_pos_" + run_id
    query("DO $$ BEGIN RAISE LOG '" + marker + "'; END $$;")
    if marker not in logs():
        raise RuntimeError("AUDIT_POSITIVE_FAILED")
    negative = "dfm_rotate_neg_" + run_id
    result = execute(psql, ("SELECT 1 / 0 /* " + negative + " */;\n").encode(), allow_failure=True)
    if result.returncode == 0 or negative in logs():
        raise RuntimeError("AUDIT_NEGATIVE_FAILED")
    module.verify_stand(registry_environment)
    password = secrets.token_hex(32)
    secret_path = private / "test_password"
    fd = os.open(secret_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(password)
        stream.flush()
        os.fsync(stream.fileno())
    state["credential_status"] = "rotation_intended"
    path.write_text(json.dumps(state, indent=2) + "\n")
    query("ALTER ROLE " + role + " PASSWORD '" + password + "';")
    verifier = query("SELECT rolpassword FROM pg_authid WHERE rolname = '" + role + "';")
    if not verifier.startswith("SCRAM-SHA-256$") or any(value in logs() for value in (password, verifier)):
        raise RuntimeError("CREDENTIAL_AUDIT_FAILED")
    state["credential_status"] = "rotated_and_audited"
    state["test_password_file"] = str(secret_path)
    path.write_text(json.dumps(state, indent=2) + "\n")
    print("CREDENTIAL_READY registry=" + str(path))


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception as error:
        print("FAILED: " + type(error).__name__, file=sys.stderr)
        sys.exit(1)
