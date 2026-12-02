"""Compare server DETAIL logging on this disposable stand using session-local settings."""
import importlib.util
import json
from pathlib import Path
import secrets
import subprocess
import sys
from uuid import UUID

BASE = Path(__file__).resolve().parent


def main(run_id):
    uid = UUID(run_id)
    if uid.version != 4 or uid.hex != run_id:
        raise RuntimeError("ID_REJECTED")
    path = BASE / ("pg18_resources_" + run_id + ".json")
    state = json.loads(path.read_text())
    env = {"DFM_TEST_RUN_ID": str(uid), "DFM_TEST_STAND_REGISTRY": str(path),
           "DFM_DB_HOST": "127.0.0.1", "DFM_DB_PORT": str(state["host_port"]),
           "DFM_TEST_APPROVED_CLIENT_PORT": str(state["host_port"]), "DFM_DB_NAME": state["database"],
           "DFM_DB_USER": state["test_role"], "DFM_TEST_EXPECTED_SERVER_ADDRESS": state["server_address"]}
    spec = importlib.util.spec_from_file_location("_dfm_pg18_identity", BASE / "isolated_pg18_gate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.verify_stand(env)
    cid, admin = state["container_id"], state["admin_role"]
    if admin != "admin_" + run_id:
        raise RuntimeError("ROLE_REJECTED")

    def logs():
        result = subprocess.run(["docker", "logs", cid], capture_output=True, timeout=30)
        if result.returncode:
            raise RuntimeError("LOG_READ_FAILED")
        return result.stdout + result.stderr

    def probe(verbosity):
        marker = ("dfm_verbosity_" + secrets.token_hex(16)).encode()
        before = logs()
        # Temp table and setting exist only within this local psql session.
        sql = (b"SET log_error_verbosity = '" + verbosity.encode() + b"';\n"
               b"CREATE TEMP TABLE dfm_probe(secret text, port integer CHECK (port > 0));\n"
               b"INSERT INTO dfm_probe VALUES ('" + marker + b"', 0);\n")
        command = ["docker", "exec", "-i", cid, "psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-U", admin, "-d", "postgres"]
        result = subprocess.run(command, input=sql, capture_output=True, timeout=30)
        if result.returncode == 0:
            raise RuntimeError("PROBE_DID_NOT_FAIL")
        after = logs()
        if not after.startswith(before):
            raise RuntimeError("LOG_SEQUENCE_CHANGED")
        fragment = after[len(before):]
        if b"ERROR:" not in fragment or b"check constraint" not in fragment:
            raise RuntimeError("ERROR_CONTROL_FAILED")
        return marker in fragment, b"DETAIL:" in fragment

    if probe("default") != (True, True):
        raise RuntimeError("DEFAULT_POSITIVE_CONTROL_FAILED")
    if probe("terse") != (False, False):
        raise RuntimeError("TERSE_NEGATIVE_CONTROL_FAILED")
    print("VERBOSITY_PROBE_PASSED default_detail_leaks=YES terse_detail_leaks=NO errors_visible=YES")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception as error:
        print("FAILED: " + type(error).__name__, file=sys.stderr)
        sys.exit(1)
