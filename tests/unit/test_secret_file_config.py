import os

import pytest
from cryptography.fernet import Fernet
from dataflow_manager.db.config import ConfigError, load_database_config
from dataflow_manager.security.crypto import CryptoError, CryptoService, load_fernet_key


def db_environment():
    return {"DFM_DB_HOST":"127.0.0.1", "DFM_DB_PORT":"5432", "DFM_DB_NAME":"db", "DFM_DB_USER":"user", "DFM_DB_POOL_SIZE":"2", "DFM_DB_MAX_OVERFLOW":"1", "DFM_DB_POOL_TIMEOUT":"5", "DFM_DB_CONNECT_TIMEOUT":"3", "DFM_DB_POOL_PRE_PING":"true", "DFM_DB_POOL_RECYCLE":"1800", "DFM_DB_ISOLATION_LEVEL":"READ COMMITTED"}


def test_secret_files_supply_password_and_fernet_key(tmp_path):
    password = tmp_path / "pw"
    password.write_text("synthetic password with spaces ")
    password.chmod(0o600)
    key = Fernet.generate_key().decode()
    keyfile = tmp_path / "key"
    keyfile.write_text(key)
    keyfile.chmod(0o600)
    assert load_database_config(db_environment() | {"DFM_DB_PASSWORD_FILE": str(password)}).password == "synthetic password with spaces "
    env = {"DATAFLOW_FERNET_KEY_FILE": str(keyfile)}
    assert load_fernet_key(env) == key
    service = CryptoService.from_environment(env)
    assert service.decrypt(service.encrypt("synthetic")) == "synthetic"


def test_dual_configuration_is_rejected(tmp_path):
    path = tmp_path / "secret"
    path.write_text("synthetic")
    path.chmod(0o600)
    with pytest.raises(ConfigError):
        load_database_config(db_environment() | {"DFM_DB_PASSWORD":"synthetic", "DFM_DB_PASSWORD_FILE": str(path)})
    with pytest.raises(CryptoError):
        load_fernet_key({"DATAFLOW_FERNET_KEY":"synthetic", "DATAFLOW_FERNET_KEY_FILE":str(path)})


@pytest.mark.parametrize("kind", ["symlink", "permissions", "relative", "directory", "empty", "hardlink"])
def test_unsafe_secret_files_are_rejected(tmp_path, kind):
    path = tmp_path / "secret"
    path.write_text("synthetic")
    path.chmod(0o600)
    if kind == "symlink":
        link = tmp_path / "link"
        link.symlink_to(path)
        path = link
    elif kind == "permissions": path.chmod(0o644)
    elif kind == "relative": path = "relative-secret"
    elif kind == "directory": path = tmp_path
    elif kind == "empty": path.write_text("")
    elif kind == "hardlink": os.link(path, tmp_path / "hardlink")
    with pytest.raises(ConfigError):
        load_database_config(db_environment() | {"DFM_DB_PASSWORD_FILE": str(path)})
    with pytest.raises(CryptoError):
        load_fernet_key({"DATAFLOW_FERNET_KEY_FILE": str(path)})


def test_lifespan_uses_same_file_key_for_crypto_and_supervisor(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import dataflow_manager.main as main

    key = Fernet.generate_key().decode()
    path = tmp_path / "key"
    path.write_text(key)
    path.chmod(0o600)
    monkeypatch.delenv("DATAFLOW_FERNET_KEY", raising=False)
    monkeypatch.setenv("DATAFLOW_FERNET_KEY_FILE", str(path))
    monkeypatch.setenv("DATAFLOW_SOURCE_CA", "/synthetic-ca")
    monkeypatch.setattr(main, "_initialize_database", lambda: None)
    monkeypatch.setattr(main, "_initialize_check_policy", lambda _: object())

    class Supervisor:
        async def start(self): pass
        async def shutdown(self): pass

    monkeypatch.setattr(main, "ReadyCheckSupervisor", Supervisor)
    with TestClient(main.app):
        assert main.app.state._dfm_check_key == key
        assert main.app.state._dfm_crypto.decrypt(main.app.state._dfm_crypto.encrypt("synthetic")) == "synthetic"
        assert main.app.state._dfm_check_supervisor is not None
