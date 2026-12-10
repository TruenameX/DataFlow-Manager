"""Independent pure adapter guards; these tests never open a database."""
from types import SimpleNamespace

import pytest

from dataflow_manager.connectors.mysql import MySQLConnector, MariaDBConnector
from dataflow_manager.connectors.mysql_types import map_mysql_type
from dataflow_manager.connectors.oracle import OracleConnector
from dataflow_manager.connectors.oracle_types import map_oracle_type
from dataflow_manager.connectors.sdk import ConnectorError


@pytest.mark.parametrize('adapter', [MySQLConnector, MariaDBConnector])
@pytest.mark.parametrize('native,value', [('bit(16)', b'\x01'), ('bit(5)', b'')])
def test_bit_requires_native_fixed_width_to_preserve_binary_value(adapter, native, value):
    connector = adapter.__new__(adapter)
    column = {'native_type': native, 'nullable': True,
              'universal_type': map_mysql_type(native)}
    with pytest.raises(ConnectorError) as error:
        connector._write_value(value, column)
    assert error.value.code == 'conversion_error'


@pytest.mark.parametrize('adapter', [MySQLConnector, MariaDBConnector])
@pytest.mark.parametrize('native,value', [('bit(16)', b'\x00\x01'), ('bit(5)', b'\x1f')])
def test_bit_accepts_canonical_native_width(adapter, native, value):
    connector = adapter.__new__(adapter)
    column = {'native_type': native, 'nullable': True,
              'universal_type': map_mysql_type(native)}
    assert connector._write_value(value, column) == value


@pytest.mark.parametrize('value', [1.1, float('inf'), float('nan'), '1.0', True])
def test_oracle_binary_float_rejects_loss_before_driver(value):
    connector = OracleConnector.__new__(OracleConnector)
    connector._cancelled = False
    column = {'native_type': 'BINARY_FLOAT', 'nullable': True,
              'universal_type': map_oracle_type('BINARY_FLOAT')}
    connector._write = {'fields': ('v',), 'columns': {'v': column},
                        'keys': (), 'seen': set(), 'mode': 'append', 'sql': 'unused'}
    calls = []
    connector._cursor = SimpleNamespace(executemany=lambda *a, **k: calls.append(a), rowcount=1)
    with pytest.raises(ConnectorError) as error:
        connector.write_batch([(value,)])
    assert error.value.code == 'conversion_error'
    assert calls == []


def test_mysql_expression_default_is_not_a_generated_column():
    connector = MySQLConnector.__new__(MySQLConnector)
    connector._tx = False
    connector.client = SimpleNamespace(rollback=lambda: None)
    connector.config = SimpleNamespace(database='db')
    connector.server_version = '8.4.0'

    def query(sql, parameters=None):
        if 'FROM information_schema.TABLES' in sql:
            return [{'object_type': 'BASE TABLE', 'engine': 'InnoDB',
                     'collation': 'utf8mb4_bin', 'comment': ''}]
        if 'FROM information_schema.COLUMNS' in sql:
            return [{'name': 'created', 'native_type': 'timestamp',
                     'is_nullable': 'NO', 'extra': 'DEFAULT_GENERATED',
                     'default_value': 'CURRENT_TIMESTAMP',
                     'generation_expression': '', 'numeric_precision': None,
                     'numeric_scale': None, 'character_length': None,
                     'datetime_precision': 0}]
        return []

    connector._query = query
    column = connector.metadata({'name': 'events'})['columns'][0]
    assert column['has_default'] is True
    assert column['generated'] == ''


def test_mssql_wide_fixed_rows_are_bounded_before_native_fetch():
    from dataflow_manager.connectors.mssql import SQLServerConnector
    from dataflow_manager.connectors.mssql_types import map_mssql_type
    from unittest.mock import Mock
    connector = SQLServerConnector.__new__(SQLServerConnector)
    connector._cancelled = False
    connector.server_version = '16.0.4335.5'
    names = tuple('c' + str(i) for i in range(128))
    connector.metadata = lambda _: {'kind': 'table', 'engine': 'rowstore',
        'privileges': ['select'], 'columns': [{'name': n, 'native_type': 'decimal',
        'universal_type': map_mssql_type('decimal(38,6)')} for n in names]}
    connector._dataset = lambda _: ('db', 'dbo', 'wide')
    cursor = Mock()
    cursor.fetchmany.return_value = []
    connector.connection = SimpleNamespace(cursor=lambda: cursor)
    assert list(connector.read_batches({'name': 'wide'}, names, batch_rows=10000)) == []
    assert cursor.fetchmany.call_args.args[0] <= (8 * 1024**2) // (256 * len(names))


def test_oracle_rejects_wide_lob_row_before_cursor_prefetch():
    from unittest.mock import Mock
    connector = OracleConnector.__new__(OracleConnector)
    connector.server_version = '23.26.0.0.0'
    connector._cancelled = False
    names = tuple('c' + str(i) for i in range(9))
    connector.metadata = lambda _: {'schema': 's', 'name': 'wide',
        'kind': 'table', 'privileges': ['select'],
        'columns': [{'name': n, 'native_type': 'BLOB',
                    'universal_type': map_oracle_type('BLOB')} for n in names]}
    connector.connection = Mock()
    with pytest.raises(ConnectorError) as error:
        list(connector.read_batches({'name': 'wide'}, names))
    assert error.value.code == 'resource_limit'
    connector.connection.cursor.assert_not_called()
