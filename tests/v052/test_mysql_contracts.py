"""Pure native semantics guards; real server coverage lives in mysql_live.py."""
from datetime import datetime,timezone
from decimal import Decimal
import pytest
from dataflow_manager.connectors.datasets import TypeKind as K,conversion,Conversion
from dataflow_manager.connectors.mysql import MySQLConnector,quote_identifier,projection,mapped_error
from dataflow_manager.connectors.mysql_types import map_mysql_type
from dataflow_manager.connectors.sdk import ConnectorError


@pytest.mark.parametrize('native,kind,bits',[
    ('tinyint(1)',K.INT,8),('smallint unsigned',K.UINT,16),('mediumint unsigned',K.UINT,32),
    ('bigint unsigned',K.UINT,64),('year',K.INT,16),('decimal(38,12)',K.DECIMAL,None),
    ('varchar(32)',K.STRING,None),('enum(\'a\',\'b\')',K.STRING,None),
    ('varbinary(12)',K.BINARY,None),('bit(5)',K.BINARY,None),('json',K.JSON,None),
    ('time(6)',K.UNSUPPORTED,None),('set(\'a\',\'b\')',K.UNSUPPORTED,None),
    ('geometry',K.UNSUPPORTED,None),('uuid',K.UNSUPPORTED,None)])
def test_native_mapping_does_not_infer_equivalence_from_names(native,kind,bits):
    value=map_mysql_type(native,False)
    assert value.kind is kind and value.bits==bits and value.native==native and not value.nullable


def test_precision_temporal_timezone_and_loss_classification():
    d=map_mysql_type('decimal(38,12)');assert (d.precision,d.scale)==(38,12)
    timestamp=map_mysql_type('timestamp(6)');naive=map_mysql_type('datetime(6)')
    assert timestamp.kind is K.TIMESTAMPTZ and timestamp.timezone=='UTC' and timestamp.precision==6
    assert naive.kind is K.TIMESTAMP and naive.timezone is None
    assert conversion(timestamp,naive) is Conversion.UNSUPPORTED
    assert conversion(map_mysql_type('bigint unsigned'),map_mysql_type('bigint')) is Conversion.VALIDATE
    assert conversion(d,map_mysql_type('decimal(18,6)')) is Conversion.LOSSY


def column(native,nullable=True):
    return {'native_type':native,'nullable':nullable,'universal_type':map_mysql_type(native,nullable)}


@pytest.mark.parametrize('native,value',[
    ('mediumint',8388608),('mediumint unsigned',2**24),('bigint unsigned',-1),('bigint unsigned',2**64),
    ('year',99),('float',1/3),('decimal(18,6)',Decimal('0.0000001')),('decimal(18,6)',0.1),
    ('binary(4)',b'x'),('bit(5)',b'\xff'),('varchar(2)','abc'),('char(2)','a '),
    ('datetime(6)',datetime(2026,1,1,tzinfo=timezone.utc)),('timestamp(6)',datetime(2026,1,1)),
    ('timestamp(3)',datetime(2026,1,1,microsecond=1,tzinfo=timezone.utc)),('json','invalid'),
    ('time(6)',datetime(2026,1,1)),('int',True)])
def test_write_rejects_silent_loss_or_native_semantic_change(native,value):
    c=MySQLConnector.__new__(MySQLConnector)
    with pytest.raises(ConnectorError):c._write_value(value,column(native))


def test_exact_values_and_timezone_normalization():
    c=MySQLConnector.__new__(MySQLConnector)
    assert c._write_value(Decimal(2**64-1),column('bigint unsigned'))==2**64-1
    assert c._write_value(Decimal('-0.000001'),column('decimal(18,6)'))==Decimal('-0.000001')
    assert c._write_value('世界',column('varchar(2)'))=='世界'
    assert c._write_value(b'\x00\xff',column('varbinary(2)'))==b'\x00\xff'
    assert c._write_value(datetime(2026,1,1,tzinfo=timezone.utc),column('timestamp(6)'))==datetime(2026,1,1)
    with pytest.raises(ConnectorError):c._write_value(None,column('int',False))


def test_quoting_is_not_a_sql_escape_hatch():
    assert quote_identifier('a`b')=='`a``b`'
    assert projection('db','a%b',('column',))=='SELECT `column` FROM `db`.`a%b`'
    for bad in ('','a\x00b','a\nb'):
        with pytest.raises(ConnectorError):quote_identifier(bad)


def test_driver_messages_and_secrets_never_escape_error_mapper():
    for code,expected in [(1045,'authentication_error'),(1062,'constraint_error'),(1213,'deadlock'),(1317,'cancelled'),(9999,'connection_error')]:
        mapped=mapped_error(Exception(code,'private-secret-record-content'))
        assert mapped.code==expected and 'private-secret' not in repr(mapped)
