"""Oracle-specific type, quoting, TLS and redirect controls (no fake DB tests)."""
from datetime import datetime
from ipaddress import ip_network
import socket
import ssl
from types import SimpleNamespace
import pytest
from dataflow_manager.connectors.oracle import endpoint_guard,strict_context,quote_identifier,OracleConnector,classify
from dataflow_manager.connectors.oracle_types import map_oracle_type
from dataflow_manager.connectors.datasets import TypeKind as K
from dataflow_manager.connectors.sdk import ConnectorError


def test_native_exactness_and_oracle_special_semantics():
    number=map_oracle_type('NUMBER',data_precision=38,data_scale=12)
    assert number.kind is K.DECIMAL and number.precision==38 and number.scale==12
    assert map_oracle_type('NUMBER').kind is K.UNSUPPORTED
    assert map_oracle_type('FLOAT',precision=126).kind is K.UNSUPPORTED
    assert map_oracle_type('BINARY_FLOAT').bits==32
    assert map_oracle_type('DATE').kind is K.TIMESTAMP
    assert map_oracle_type('DATE').precision==0
    assert map_oracle_type('TIMESTAMP(9) WITH TIME ZONE').precision==9
    assert map_oracle_type('TIMESTAMP(6) WITH LOCAL TIME ZONE').timezone=='UTC'
    assert map_oracle_type('INTERVAL DAY(2) TO SECOND(6)').kind is K.UNSUPPORTED
    assert map_oracle_type('RAW',data_length=16).length==16
    assert map_oracle_type('NVARCHAR2',char_length=42,data_length=84).length==42


def test_quoting_does_not_split_qualified_or_injected_names():
    assert quote_identifier('a"b;drop table x')=='"a""b;drop table x"'
    assert quote_identifier('schema.table')=='"schema.table"'
    for bad in ('',None,'a\x00b','a'*129):
        with pytest.raises(ConnectorError):quote_identifier(bad)


def test_guard_pins_dns_and_blocks_redirects_and_restores(monkeypatch):
    calls=[];before=socket.create_connection
    monkeypatch.setattr(socket,'getaddrinfo',lambda host,port,*a,**kw:calls.append(('resolve',host,port)) or [(socket.AF_INET,socket.SOCK_STREAM,6,'',(host,port))])
    monkeypatch.setattr(socket,'create_connection',lambda address,*a,**kw:calls.append(('connect',*address)) or 'socket')
    resolve,create=socket.getaddrinfo,socket.create_connection
    dest=SimpleNamespace(host='oracle.test',hostaddr='127.0.0.1',port=2484)
    with endpoint_guard(dest):
        assert socket.create_connection(('oracle.test',2484))=='socket'
        assert socket.getaddrinfo('oracle.test',2484)[0][4]==('127.0.0.1',2484)
        for addr in [('169.254.169.254',80),('oracle.test',1521),('another.test',2484)]:
            with pytest.raises(ConnectorError):socket.create_connection(addr)
        with pytest.raises(ConnectorError):
            with endpoint_guard(dest):pass
    assert socket.create_connection is create and socket.getaddrinfo is resolve
    assert calls==[('connect','127.0.0.1',2484),('resolve','127.0.0.1',2484)]


def test_context_reasserts_verification_even_after_driver_disables_it(tmp_path,monkeypatch):
    import importlib.util
    from pathlib import Path
    spec=importlib.util.spec_from_file_location('oracle_test_tls',Path(__file__).parents[1]/'v05/tls.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    ca,_,_=module.write_tls(tmp_path/'tls');context=strict_context(ca,'oracle.test')
    original=ssl.SSLContext.wrap_socket;captured={}
    def wrap(ctx,*a,**kw):captured.update(check_hostname=ctx.check_hostname,verify_mode=ctx.verify_mode,hostname=kw['server_hostname']);return 'verified'
    monkeypatch.setattr(ssl.SSLContext,'wrap_socket',wrap)
    context.check_hostname=False
    assert context.wrap_socket(None,server_hostname=None)=='verified'
    assert captured=={'check_hostname':True,'verify_mode':ssl.CERT_REQUIRED,'hostname':'oracle.test'}


def test_unknown_commit_cannot_be_settled_by_rollback():
    connector=OracleConnector.__new__(OracleConnector)
    connector._commit_attempted=True
    connector.connection=SimpleNamespace(rollback=lambda:pytest.fail('must not claim rollback'))
    assert connector.rollback() is False


def test_cancel_consumed_by_rollback_requires_subsequent_ack_without_dml_retry():
    connector=OracleConnector.__new__(OracleConnector);connector._commit_attempted=False;connector._cancelled=True
    connector._cursor=None;connector._write={'pending':True};calls=[]
    def rollback():
        calls.append('rollback')
        if len(calls)==1:raise Exception(SimpleNamespace(code=1013))
    connector.connection=SimpleNamespace(rollback=rollback)
    assert connector.rollback() is True and calls==['rollback','rollback'] and connector._write is None
    calls.clear()
    connector.connection=SimpleNamespace(rollback=lambda:(_ for _ in ()).throw(Exception(SimpleNamespace(code=3113))))
    assert connector.rollback() is False


def test_control_watcher_cancel_signature_accepts_timeout():
    connector=OracleConnector.__new__(OracleConnector);calls=[];connector.connection=SimpleNamespace(cancel=lambda:calls.append('cancel'))
    connector.cancel_safe(timeout=1)
    assert connector._cancelled and calls==['cancel']


@pytest.mark.parametrize('native,value,extra',[
    ('VARCHAR2','',{'char_length':10,'char_used':'C','data_length':40}),
    ('CHAR','x',{'char_length':2,'char_used':'C','data_length':8}),
    ('DATE',datetime(2026,1,1,1,2,3,4),{}),
    ('NUMBER',__import__('decimal').Decimal('1.0000001'),{'data_precision':18,'data_scale':6}),
    ('NUMBER',__import__('decimal').Decimal('1000000000000'),{'data_precision':18,'data_scale':6}),
    ('NUMBER',1.25,{'data_precision':18,'data_scale':6}),
    ('BINARY_FLOAT',1.1,{}),
    ('BINARY_DOUBLE',float('inf'),{}),
])
def test_target_no_implicit_narrowing_before_driver(native,value,extra):
    connector=OracleConnector.__new__(OracleConnector);connector._cancelled=False
    column={'native_type':native,'nullable':True,**extra}
    column['universal_type']=map_oracle_type(native,**extra)
    connector._write={'fields':('value',),'columns':{'value':column},'keys':(),'seen':set(),'mode':'append','sql':'unreachable'}
    connector._cursor=SimpleNamespace(executemany=lambda *_:pytest.fail('must reject before SQL'))
    with pytest.raises(ConnectorError) as raised:connector.write_batch([(value,)])
    assert raised.value.code=='conversion_error'
