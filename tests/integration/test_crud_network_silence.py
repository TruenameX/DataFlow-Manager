"""Opt-in live CRUD against PG18 with an observed local source listener."""
import importlib.util
from pathlib import Path
import select
import socket
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from dataflow_manager.security.ready_supervisor import ReadyCheckSupervisor


_spec = importlib.util.spec_from_file_location('_crud_live_ledger', Path(__file__).with_name('test_sources_api_live.py'))
_ledger = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ledger)


def test_crud_never_admits_check_or_connects_to_saved_target(task005_real_integration, monkeypatch, tmp_path):
    config, _, _ = task005_real_integration
    from dataflow_manager.main import app

    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen(5)
        port = listener.getsockname()[1]
        # Positive control establishes the listener observes a real connection.
        with socket.socket() as control:
            control.connect(('127.0.0.1', port))
            peer, _ = listener.accept()
            peer.close()
        listener.setblocking(False)
        policy = tmp_path / 'policy.toml'
        policy.write_text(f'version=1\n[[targets]]\nhost="127.0.0.1"\nports=[{port}]\ncidrs=["127.0.0.1/32"]\n')
        ca = Path(__file__).resolve().parents[1] / 'spike003_86d346a49a7e493a8e200143e77f401d/ca.pem'
        assert ca.is_file()
        monkeypatch.setenv('DATAFLOW_FERNET_KEY', Fernet.generate_key().decode())
        monkeypatch.delenv('DATAFLOW_FERNET_KEY_FILE', raising=False)
        monkeypatch.setenv('DATAFLOW_NETWORK_POLICY', str(policy))
        monkeypatch.setenv('DATAFLOW_SOURCE_CA', str(ca))
        admissions = []
        original_admit = ReadyCheckSupervisor.admit

        def observed_admit(self):
            admissions.append(True)
            return original_admit(self)

        monkeypatch.setattr(ReadyCheckSupervisor, 'admit', observed_admit)
        identifier = None
        name = 'crud_' + uuid4().hex
        with TestClient(app, base_url="http://127.0.0.1") as client:
            _ledger._record(config, 'create_intended', name=name)
            created = client.post('/api/v1/sources', json={'name': name, 'host': '127.0.0.1', 'port': port,
                'database': 'synthetic', 'username': 'synthetic', 'password': 'synthetic-network-silence'})
            assert created.status_code == 201
            identifier = created.json()['id']
            _ledger._record(config, 'created', name=name, identifier=identifier)
            try:
                path = '/api/v1/sources/' + identifier
                assert client.get(path).status_code == 200
                assert client.get('/api/v1/sources').status_code == 200
                assert client.patch(path, json={'database': 'synthetic_changed'}).status_code == 200
                assert client.delete(path).status_code == 204
                _ledger._record(config, 'deleted', identifier=identifier)
                identifier = None
                assert not admissions
                assert not select.select([listener], [], [], .3)[0], 'CRUD connected to the source listener'
            finally:
                if identifier is not None:
                    response = client.delete('/api/v1/sources/' + identifier)
                    if response.status_code == 204:
                        _ledger._record(config, 'deleted', identifier=identifier)
