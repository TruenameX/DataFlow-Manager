"""Inspect own PG18 logs without printing credentials or verifier values."""
import importlib.util
import json
from pathlib import Path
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
    private = BASE / (".pg18_" + run_id)
    if private.is_symlink() or private.resolve().parent != BASE:
        raise RuntimeError("PRIVATE_PATH_REJECTED")
    secret_files = ["admin_password", "test_password"]
    if (private / "prep_password").exists():
        secret_files.append("prep_password")
    passwords = [(private / name).read_text() for name in secret_files]
    target_path = BASE.parent / "spike003_86d346a49a7e493a8e200143e77f401d" / "synthetic_password"
    if target_path.is_file():
        passwords.append(target_path.read_text().strip())
    cid, admin = state["container_id"], state["admin_role"]
    query = ("SELECT rolpassword FROM pg_authid WHERE rolname IN ('" + admin + "','" + state["preparation_role"] + "','" + state["test_role"] + "');\n").encode()
    result = subprocess.run(["docker", "exec", "-i", cid, "psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-U", admin, "-d", "postgres"], input=query, capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError("QUERY_FAILED")
    verifiers = result.stdout.decode().splitlines()
    if len(verifiers) != 3 or any(not value.startswith("SCRAM-SHA-256$") for value in verifiers):
        raise RuntimeError("VERIFIER_AUDIT_FAILED")
    result = subprocess.run(["docker", "logs", cid], capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError("LOG_READ_FAILED")
    contents = (result.stdout + result.stderr).decode("utf-8", "replace")
    markers = ["synthetic-encrypted-token", "synthetic-conflict-password", "synthetic-http-credential-one",
               "synthetic-http-credential-two", "synthetic-long-password-111", "synthetic-new"]
    print("AUDIT_CATEGORY_HITS passwords=" + str(sum(value in contents for value in passwords))
          + " verifiers=" + str(sum(value in contents for value in verifiers))
          + " test_markers=" + str(sum(value in contents for value in markers)))
    lines = contents.splitlines()
    for index, marker in enumerate(markers):
        for position, line in enumerate(lines):
            if marker in line:
                kind = next((tag for tag in ("DETAIL", "STATEMENT", "ERROR", "CONTEXT", "LOG")
                             if tag + ":" in line), "other")
                print("MARKER_EVENT index=" + str(index) + " kind=" + kind)
                recent = " ".join(lines[max(0, position - 3):position]).lower()
                print("MARKER_ERROR_CLASS " + next((key for key in
                    ("check constraint", "duplicate key", "not-null constraint", "foreign key")
                    if key in recent), "unknown"))
    if any(value in contents for value in passwords + verifiers + markers):
        raise RuntimeError("SECRET_IN_SERVER_LOG")
    print("AUDIT_PASSED available_passwords=" + str(len(passwords)) + " scram_verifiers=3 synthetic_test_markers=6")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception as error:
        safe = {"ID_REJECTED", "PRIVATE_PATH_REJECTED", "QUERY_FAILED", "VERIFIER_AUDIT_FAILED",
                "LOG_READ_FAILED", "SECRET_IN_SERVER_LOG", "TASK005_STAND_IDENTITY_REJECTED"}
        code = str(error) if type(error) is RuntimeError and str(error) in safe else type(error).__name__
        print("FAILED: " + code, file=sys.stderr)
        sys.exit(1)
