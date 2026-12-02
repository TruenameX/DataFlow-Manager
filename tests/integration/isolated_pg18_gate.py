"""Fail-closed Docker identity check for the disposable PG18 stand."""
import json
from pathlib import Path
import subprocess
from uuid import UUID


def verify_stand(environment, inspect=None, inspect_network=None, inspect_server=None):
    try:
        run_id = UUID(environment["DFM_TEST_RUN_ID"])
        if run_id.version != 4:
            raise ValueError
        suffix = run_id.hex
        path = Path(environment["DFM_TEST_STAND_REGISTRY"])
        if path.parent.resolve() != Path(__file__).resolve().parent or path.name != f"pg18_resources_{suffix}.json":
            raise ValueError
        state = json.loads(path.read_text())
        name = f"dfm_pg18_{suffix}"
        volume, network = name + "_vol", name + "_net"
        if (state["run_id"] != suffix or state["container"] != name or state["volume"] != volume
                or state["network"] != network or state["database"] != f"task005_{suffix}"
                or state["preparation_role"] != f"task005_prep_{suffix}"
                or state["test_role"] != f"task005_test_{suffix}"):
            raise ValueError
        port = state["host_port"]
        if (type(port) is not int or port == 5432 or not 1024 <= port <= 65535
                or environment["DFM_DB_HOST"] != "127.0.0.1"
                or environment["DFM_DB_PORT"] != str(port)
                or environment["DFM_TEST_APPROVED_CLIENT_PORT"] != str(port)
                or environment["DFM_DB_NAME"] != state["database"]
                or environment["DFM_DB_USER"] != state["test_role"]
                or environment["DFM_TEST_EXPECTED_SERVER_ADDRESS"] != state["server_address"]):
            raise ValueError
        if inspect is None:
            result = subprocess.run(["docker", "inspect", state["container_id"]], capture_output=True, timeout=10)
            if result.returncode:
                raise ValueError
            info = json.loads(result.stdout)[0]
        else:
            info = inspect(state["container_id"])
        if (info["Id"] != state["container_id"] or info["Name"] != "/" + name
                or info["Config"]["Labels"].get("dfm.test.run") != suffix
                or info["Image"] != state["image_id"] or not info["State"]["Running"]):
            raise ValueError
        if inspect_network is None:
            result = subprocess.run(["docker", "network", "inspect", network], capture_output=True, timeout=10)
            if result.returncode:
                raise ValueError
            net = json.loads(result.stdout)[0]
        else:
            net = inspect_network(network)
        if (net["Labels"].get("dfm.test.run") != suffix
                or set((net.get("Containers") or {}).keys()) != {state["container_id"]}
                or set(info["NetworkSettings"]["Networks"]) != {network}):
            raise ValueError
        mounts = info["Mounts"]
        if not any(m.get("Name") == volume and m.get("Destination") == "/var/lib/postgresql" for m in mounts):
            raise ValueError
        ports = info["NetworkSettings"]["Ports"]["5432/tcp"]
        if ports != [{"HostIp": "127.0.0.1", "HostPort": str(port)}]:
            raise ValueError
        if info["NetworkSettings"]["Networks"][network]["IPAddress"] != state["server_address"]:
            raise ValueError
        admin = "admin_" + suffix
        if state["admin_role"] != admin:
            raise ValueError
        if inspect_server is None:
            query = b"SELECT current_user,current_setting('server_version_num'),current_setting('data_directory'),current_setting('log_error_verbosity');\n"
            result = subprocess.run(["docker", "exec", "-i", state["container_id"], "psql", "-XAt",
                                     "-v", "ON_ERROR_STOP=1", "-U", admin, "-d", "postgres"],
                                    input=query, capture_output=True, timeout=10)
            if result.returncode:
                raise ValueError
            server = result.stdout.decode("utf-8").strip()
        else:
            server = inspect_server()
        if server != admin + "|180006|/var/lib/postgresql/18/docker|terse":
            raise ValueError
    except Exception:
        raise RuntimeError("TASK005_STAND_IDENTITY_REJECTED") from None
