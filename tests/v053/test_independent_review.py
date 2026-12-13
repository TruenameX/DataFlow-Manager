"""Independent review regressions; deterministic contracts, not server evidence."""
from dataclasses import replace
from types import SimpleNamespace
import threading

import pytest

from dataflow_manager.connectors.datasets import DataType, TypeKind
from dataflow_manager.connectors.registry import registry
from dataflow_manager.connectors.sdk import Capability, ConnectorError, Operation
from dataflow_manager.connectors.starrocks import StarRocksConnector


def test_starrocks_reader_enforces_actual_verified_version_before_read(monkeypatch):
    descriptor = replace(registry.get('starrocks'), status='available', supported_versions=('4.0.18-bebaa45',))
    monkeypatch.setattr(registry, 'get', lambda _: descriptor)
    connector = StarRocksConnector.__new__(StarRocksConnector)
    connector.config = SimpleNamespace(database='synthetic')
    connector.server_version = '4.0.180-unverified'
    connector._cancelled = threading.Event()
    connector._dataset = lambda _: ('synthetic', 'data')
    connector.metadata = lambda _: {
        'name': 'data', 'kind': 'table', 'engine': 'OLAP',
        'native_metadata': {'table_model': 'DUP_KEYS'},
        'columns': [{'name': 'id', 'universal_type': DataType(TypeKind.INT, 'INT', bits=32)}],
    }
    class NoReadConnection:
        def cursor(self, *_):
            pytest.fail('unverified server reached user-record query')
    connector.client = NoReadConnection()
    with pytest.raises(ConnectorError) as error:
        next(connector.read_batches({'name': 'data'}, ('id',)))
    assert error.value.code == 'unsupported_operation'


@pytest.mark.parametrize('connector_id', ['greenplum', 'teradata', 'vertica', 'starrocks'])
def test_unverified_native_descriptor_denies_all_capabilities(connector_id):
    descriptor = replace(registry.get(connector_id), status='not_verified', supported_versions=())
    operation = Operation(system_version='untested', dataset_kind='table', engine='heap', mode='append',
                          privileges=frozenset({'insert'}), write_granted=True, confirmed=True)
    assert all(not descriptor.capability(capability, operation).supported for capability in Capability)


@pytest.mark.parametrize('connector_id', ['greenplum', 'vertica', 'starrocks'])
def test_native_capabilities_reject_unverified_exact_version(connector_id):
    descriptor = replace(registry.get(connector_id), status='available', supported_versions=('tested-version',))
    operation = Operation(system_version='other-version', dataset_kind='table', engine='heap', mode='append',
                          privileges=frozenset({'insert'}), write_granted=True, confirmed=True)
    assert all(not descriptor.capability(capability, operation).supported for capability in Capability)


def test_stream_load_requires_durable_label_checkpoint_before_http(monkeypatch):
    from tests.v053.test_starrocks_contracts import connector, operation
    native, calls = connector(monkeypatch, {'Status': 'Success', 'TxnId': 7,
        'NumberLoadedRows': 1, 'NumberFilteredRows': 0, 'NumberTotalRows': 1})
    records = []
    def checkpoint(record, submitted, acknowledged):
        records.append(record)
        if record.load_status == 'SUBMITTED':
            assert calls == [] and not native.effect_started
            assert record.publication_status == 'UNKNOWN' and acknowledged == 0
        else:
            assert len(calls) == 1 and native.effect_started
    effect = native.write_batches({'name': 'data'}, ('id', 'label', 'amount'),
                                  [[(1, 'synthetic', None)]], operation(), on_load=checkpoint)
    assert len(records) == 2 and records[0].label == records[1].label
    assert effect.loads == (records[1],) and effect.acknowledged_rows == 1


def test_failed_label_checkpoint_never_submits_user_data(monkeypatch):
    from tests.v053.test_starrocks_contracts import connector, operation
    native, calls = connector(monkeypatch, {})
    def denied(*_):
        raise ConnectorError('cancelled')
    with pytest.raises(ConnectorError):
        native.write_batches({'name': 'data'}, ('id', 'label', 'amount'),
                             [[(1, 'synthetic', None)]], operation(), on_load=denied)
    assert calls == [] and not native.effect_started


@pytest.mark.parametrize('bad', ['false', 0, {}, None])
def test_unknown_nullability_flag_has_strict_boolean_contract(bad):
    from dataflow_manager.pipelines.definition import _binding, DefinitionError
    binding = {'format_version': 2, 'connector_id': 'vertica', 'dataset_id': 'ds_' + '0' * 64,
               'structure_digest': '0' * 64, 'path': [['table', 'data']],
               'columns': [{'nullability_known': bad}]}
    with pytest.raises(DefinitionError):
        _binding(binding)


def test_native_csv_preserves_quotes_backslashes_unicode_and_empty_string():
    import csv
    import io
    from dataflow_manager.connectors.starrocks_types import map_starrocks_type
    names = ('text', 'empty', 'null')
    columns = {n: {'universal_type': map_starrocks_type('VARCHAR(80)')} for n in names}
    value = '世界 "quoted" C:\\fixture\\file'
    body = StarRocksConnector._encode([(value, '', None)], names, columns)
    assert next(csv.reader(io.StringIO(body.decode()), delimiter='\t')) == [value, '', r'\N']
    assert body.endswith(b'\t""\t\\N\n')
    with pytest.raises(ConnectorError):
        StarRocksConnector._encode([(r'\N', '', None)], names, columns)


def test_visible_publish_timeout_never_invents_accepted_row_count(monkeypatch):
    from tests.v053.test_starrocks_contracts import connector, operation
    native, calls = connector(monkeypatch, {'Status': 'Publish Timeout', 'TxnId': 7,
        'NumberLoadedRows': 1, 'NumberFilteredRows': 0, 'NumberTotalRows': 1})
    native.load_status = lambda _: 'VISIBLE'
    effect = native.write_batches({'name': 'data'}, ('id', 'label', 'amount'),
                                  [[(1, 'synthetic', None)]], operation())
    assert len(calls) == 1 and effect.unknown and effect.acknowledged_rows == 0
    assert effect.loads[0].publication_status == 'PUBLISHED'
    assert effect.loads[0].accepted_rows is None and effect.loads[0].rejected_rows is None
