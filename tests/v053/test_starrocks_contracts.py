"""Deterministic StarRocks value/result contracts; native integration is separate."""
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
import threading
import pytest
from dataflow_manager.connectors.starrocks import StarRocksConnector
from dataflow_manager.connectors.starrocks_types import map_starrocks_type
from dataflow_manager.connectors.sdk import ConnectorError,Operation,CapabilityDecision
from dataflow_manager.connectors.datasets import TypeKind as K


def connector(monkeypatch,response):
    from dataflow_manager.connectors.registry import registry
    monkeypatch.setattr(registry,'get',lambda _:SimpleNamespace(capability=lambda *_:CapabilityDecision(True,'unit_fixture_only')))
    c=StarRocksConnector.__new__(StarRocksConnector);c.config=SimpleNamespace(database='synthetic');c.server_version='4.0.18';c.effect_started=False;c._cancelled=threading.Event()
    columns=[{'name':n,'universal_type':map_starrocks_type(t,nullable=nullable),'generated':'','identity':''} for n,t,nullable in [('id','INT',False),('label','VARCHAR(80)',True),('amount','DECIMAL(18,6)',True)]]
    c.metadata=lambda _:{'name':'data','kind':'table','engine':'OLAP','columns':columns,'native_metadata':{'table_model':'DUP_KEYS','key_columns':['id']}}
    calls=[]
    def http(method,path,**kwargs):calls.append((method,path,kwargs));return response
    c._http=http;return c,calls


def operation():return Operation(mode='append',write_granted=True,confirmed=True,privileges=frozenset({'insert'}))


def test_http200_failed_or_malformed_result_never_claims_publication(monkeypatch):
    for response in ({},{'Status':'Success'}, {'Status':'Label Already Exists','TxnId':7}):
        c,calls=connector(monkeypatch,response);effect=c.write_batches({'name':'data'},('id','label','amount'),[[(1,'Привет 世界',Decimal('12.340001'))]],operation())
        assert len(calls)==1 and effect.unknown and effect.acknowledged_rows==0
        assert effect.loads[0].publication_status=='UNKNOWN'


def test_native_success_validates_exact_counts_and_keeps_closed_metadata(monkeypatch):
    c,calls=connector(monkeypatch,{'Status':'Success','TxnId':7,'NumberLoadedRows':1,'NumberFilteredRows':0,'NumberTotalRows':1,'Message':'must not enter history'})
    effect=c.write_batches({'name':'data'},('id','label','amount'),[[(1,'Привет 世界',Decimal('12.340001'))]],operation())
    assert effect.acknowledged_rows==1 and not effect.unknown and not effect.partial
    assert effect.loads[0].operation_id=='7' and effect.loads[0].publication_status=='PUBLISHED'
    assert 'must not enter history' not in repr(effect)
    assert b'12.340001' in calls[0][2]['body']


def test_publish_timeout_reconciles_status_without_resubmitting_data(monkeypatch):
    c,calls=connector(monkeypatch,{'Status':'Publish Timeout','TxnId':7,'NumberLoadedRows':1,'NumberFilteredRows':0,'NumberTotalRows':1})
    c.load_status=lambda _: 'COMMITTED'
    effect=c.write_batches({'name':'data'},('id','label','amount'),[[(1,'a',Decimal('1.000001'))]],operation())
    assert effect.unknown and effect.loads[0].publication_status=='PENDING' and len(calls)==1


def test_second_load_unknown_preserves_first_confirmed_effect_without_retry(monkeypatch):
    c,calls=connector(monkeypatch,{'Status':'Success','TxnId':7,'NumberLoadedRows':1,'NumberFilteredRows':0,'NumberTotalRows':1})
    original=c._http
    def lose_response(*args,**kwargs):
        if calls:raise ConnectorError('connection_error')
        return original(*args,**kwargs)
    c._http=lose_response
    effect=c.write_batches({'name':'data'},('id','label','amount'),[[(1,'a',None)],[(2,'b',None)]],operation())
    assert effect.partial and effect.unknown and effect.acknowledged_rows==1 and len(effect.loads)==2


@pytest.mark.parametrize('native,value',[('TINYINT',128),('LARGEINT',2**127),('DECIMAL(18,6)',Decimal('1.0000001')),('DATETIME(0)',datetime(2026,1,1,microsecond=1)),('BOOLEAN',1.0),('VARCHAR(2)','世界')])
def test_lossy_values_rejected_before_stream_load(native,value):
    with pytest.raises(ConnectorError):StarRocksConnector._value(value,{'universal_type':map_starrocks_type(native)})


def test_nested_and_special_native_types_remain_explicit():
    assert map_starrocks_type('ARRAY<INT>').children[0][1].kind is K.INT
    assert map_starrocks_type('STRUCT<id:BIGINT,label:VARCHAR(80)>').kind is K.STRUCT
    for n in ('BITMAP','HLL','PERCENTILE','MAP<INT,STRING>'):assert map_starrocks_type(n).kind is K.UNSUPPORTED



def test_publish_timeout_visibility_does_not_invent_success_row_counters(monkeypatch):
    c,calls=connector(monkeypatch,{'Status':'Publish Timeout','TxnId':7,'NumberLoadedRows':1,'NumberFilteredRows':0,'NumberTotalRows':1})
    c.load_status=lambda _: 'VISIBLE'
    effect=c.write_batches({'name':'data'},('id','label','amount'),[[(1,'a',None)]],operation())
    assert effect.unknown and effect.acknowledged_rows==0 and len(calls)==1
    assert effect.loads[0].publication_status=='PUBLISHED' and effect.loads[0].accepted_rows is None
