"""Offline negative tests for the disposable-cluster identity gate."""
import importlib.util
import json
from uuid import uuid4

import pytest

from pathlib import Path

spec = importlib.util.spec_from_file_location("isolated_pg18_gate", Path(__file__).with_name("isolated_pg18_gate.py"))
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def snapshot(tmp_path, monkeypatch):
    uid = uuid4()
    run_id = uid.hex
    name = "dfm_pg18_" + run_id
    state = {"run_id": run_id, "container": name, "volume": name + "_vol", "network": name + "_net",
             "admin_role": "admin_" + run_id,
             "database": "task005_" + run_id, "preparation_role": "task005_prep_" + run_id,
             "test_role": "task005_test_" + run_id, "container_id": "container-id", "image_id": "image-id",
             "host_port": 55432, "server_address": "172.20.0.2"}
    path = tmp_path / ("pg18_resources_" + run_id + ".json")
    path.write_text(json.dumps(state))
    monkeypatch.setattr(gate, "__file__", str(tmp_path / "isolated_pg18_gate.py"))
    env = {"DFM_TEST_RUN_ID": str(uid), "DFM_TEST_STAND_REGISTRY": str(path), "DFM_DB_HOST": "127.0.0.1",
           "DFM_DB_PORT": "55432", "DFM_TEST_APPROVED_CLIENT_PORT": "55432", "DFM_DB_NAME": state["database"],
           "DFM_DB_USER": state["test_role"], "DFM_TEST_EXPECTED_SERVER_ADDRESS": state["server_address"]}
    info = {"Id": "container-id", "Name": "/" + name, "Config": {"Labels": {"dfm.test.run": run_id}},
            "Image": "image-id", "State": {"Running": True},
            "Mounts": [{"Name": state["volume"], "Destination": "/var/lib/postgresql"}],
            "NetworkSettings": {"Ports": {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "55432"}]},
                                "Networks": {state["network"]: {"IPAddress": "172.20.0.2"}}}}
    return env, state, path, info


def test_checks_container_and_loopback_identity(tmp_path, monkeypatch):
    env, state, path, info = snapshot(tmp_path, monkeypatch)
    net = lambda _: {"Labels": {"dfm.test.run": state["run_id"]}, "Containers": {"container-id": {}}}
    server = lambda: state["admin_role"] + "|180006|/var/lib/postgresql/18/docker|terse"
    gate.verify_stand(env, lambda _: info, net, server)
    for change in (lambda: info.update(Image="other"),
                   lambda: info["NetworkSettings"]["Ports"]["5432/tcp"][0].update(HostIp="0.0.0.0"),
                   lambda: env.update(DFM_DB_PORT="5432"),
                   lambda: state.update(host_port=5432)):
        env, state, path, info = snapshot(tmp_path, monkeypatch)
        change()
        path.write_text(json.dumps(state))
        with pytest.raises(RuntimeError, match="TASK005_STAND_IDENTITY_REJECTED"):
            gate.verify_stand(env, lambda _: info, net, server)
    env, state, path, info = snapshot(tmp_path, monkeypatch)
    with pytest.raises(RuntimeError, match="TASK005_STAND_IDENTITY_REJECTED"):
        gate.verify_stand(env, lambda _: info, net,
                          lambda: state["admin_role"] + "|180006|/var/lib/postgresql/18/docker|default")
