"""Greenplum safety contracts; real server evidence lives in greenplum_live.py."""
from datetime import datetime,timezone
from decimal import Decimal
from types import SimpleNamespace
import pytest
from dataflow_manager.connectors.greenplum import GreenplumConnector,quote_identifier,_size,MAX_CELL
from dataflow_manager.connectors.greenplum_types import map_greenplum_type
from dataflow_manager.connectors.datasets import TypeKind as K
from dataflow_manager.connectors.sdk import ConnectorError,Operation


def connector():
    c=GreenplumConnector.__new__(GreenplumConnector);c._write=None;c._cancelled=False;c._commit_started=False;c.connection=None
    return c


def column(native,nullable=True):return {'name':'x','native_type':native,'nullable':nullable,'universal_type':map_greenplum_type(native,nullable)}


@pytest.mark.parametrize('bad',['','x\x00y','x\ny','я'*32,7])
def test_quoted_identifier_rejects_invalid_input(bad):
    with pytest.raises(ConnectorError,match='invalid_configuration'):quote_identifier(bad)


def test_quoted_identifier_escapes_native_quotes():assert quote_identifier('a"я')=='"a""я"'


@pytest.mark.parametrize('native,kind',[('integer',K.INT),('numeric(38,12)',K.DECIMAL),('timestamp(6) with time zone',K.TIMESTAMPTZ),('bytea',K.BINARY),('integer[]',K.ARRAY),('geometry',K.UNSUPPORTED),('numeric',K.UNSUPPORTED)])
def test_native_types_preserve_identity_without_unknown_string_fallback(native,kind):
    t=map_greenplum_type(native);assert t.kind is kind and t.native==native


def test_numeric_scale_never_rounds():
    c=connector();col=column('numeric(18,6)')
    assert c._value(Decimal('12.340001'),col)==Decimal('12.340001')
    for value in (Decimal('1.0000001'),Decimal('1000000000000'),12.3,Decimal('NaN')):
        with pytest.raises(ConnectorError,match='conversion_error'):c._value(value,col)


def test_temporal_precision_and_timezone_never_silently_discarded():
    c=connector();v=datetime(2026,1,1,1,2,3,456789,tzinfo=timezone.utc)
    assert c._value(v,column('timestamp(6) with time zone'))==v
    with pytest.raises(ConnectorError,match='conversion_error'):c._value(v,column('timestamp(3) with time zone'))
    with pytest.raises(ConnectorError,match='conversion_error'):c._value(v,column('timestamp(6) without time zone'))


def test_variable_value_budget_and_recursive_catalog_size():
    c=connector()
    with pytest.raises(ConnectorError,match='resource_limit'):c._value('я'*(MAX_CELL//2+1),column('text'))
    assert _size({'x':['я'*100,bytes(300)]})==501


def test_fixed_character_does_not_hide_padding_conversion():
    with pytest.raises(ConnectorError,match='conversion_error'):connector()._value('a',column('character(3)'))
    assert connector()._value('abc',column('character(3)'))=='abc'


def test_duplicate_keys_across_batches_fail_before_second_write():
    c=connector();c._write={'fields':('x',),'columns':{'x':column('integer',False)},'mode':'upsert','keys':('x',),'seen':{(1,)}}
    with pytest.raises(ConnectorError,match='duplicate_target_keys'):c.write_batch([(1,)])


def test_write_forbidden_before_any_native_metadata_or_network():
    with pytest.raises(ConnectorError,match='write_forbidden'):connector().begin_write({'name':'t'},('x',),Operation(mode='append'))


def test_unknown_commit_cannot_claim_rollback_or_retry():
    c=connector();events=[]
    def commit():events.append('committed_then_ack_lost');raise OSError()
    c.connection=SimpleNamespace(commit=commit,rollback=lambda:events.append('rollback'));c._write={}
    with pytest.raises(ConnectorError,match='unknown_write_result'):c.commit()
    assert c.rollback() is False and events==['committed_then_ack_lost']
