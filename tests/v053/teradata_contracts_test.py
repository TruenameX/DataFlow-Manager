"""Pure candidate contract tests, NOT a Teradata native integration substitute."""
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
import socket
import threading
import pytest
from pydantic import SecretStr
from dataflow_manager.connectors.datasets import TypeKind as K
from dataflow_manager.connectors.sdk import ConnectorError,Operation
from dataflow_manager.connectors.teradata import TeradataConnector,_PinnedBroker,driver_parameters,projection,quote_identifier
from dataflow_manager.connectors.teradata_types import map_teradata_type


@pytest.mark.parametrize('native,bits',[('I1',8),('SMALLINT',16),('I',32),('BIGINT',64)])
def test_integer_width(native,bits):
    value=map_teradata_type(native,False);assert value.kind is K.INT and value.bits==bits and not value.nullable


def test_decimal_number_never_float_and_unknown_failsclosed():
    assert map_teradata_type('NUMBER').kind is K.UNSUPPORTED
    assert map_teradata_type('DECIMAL',precision=38,scale=12).precision==38
    for p,s in [(39,0),(0,0),(12,-1),(12,13)]:assert map_teradata_type('DECIMAL',precision=p,scale=s).kind is K.UNSUPPORTED
    assert map_teradata_type('INTERVAL DAY TO SECOND').kind is K.UNSUPPORTED
    assert map_teradata_type('PERIOD(DATE)').kind is K.UNSUPPORTED


def test_native_structural_properties_preserved():
    assert map_teradata_type('SZ',datetime_precision=6).kind is K.TIMESTAMPTZ
    assert map_teradata_type('SZ',datetime_precision=6).timezone=='UTC'
    assert map_teradata_type('TZ',datetime_precision=3).kind is K.TIME
    assert map_teradata_type('TS',datetime_precision=7).kind is K.UNSUPPORTED
    assert map_teradata_type('VARCHAR',length=80).length==80
    assert map_teradata_type('BO').kind is K.BINARY
    assert map_teradata_type('JN').kind is K.JSON


def test_projection_identifiers_quote_only_no_arbitrary_sql():
    assert projection('db','a";DROP TABLE x--',('x',))=='SELECT "x" FROM "db"."a"";DROP TABLE x--"'
    with pytest.raises(ConnectorError):quote_identifier('a\n')
    with pytest.raises(ConnectorError):projection('d','t',('x','x'))


def test_ansi_no_discovery_retry_or_ambient_proxy_and_secret_not_repr(tmp_path):
    ca=tmp_path/'ca.pem';ca.write_text('fixture public CA')
    config=SimpleNamespace(host='127.0.0.1',port=443,database='synthetic')
    auth=SimpleNamespace(username=SecretStr('synthetic'),password=SecretStr('not-a-real-password'))
    options=driver_parameters(config,auth,ca,SimpleNamespace(url='http://127.0.0.1:12345'))
    assert options['sslmode']=='VERIFY-FULL' and options['sslca']==str(ca)
    assert options['cop']=='false' and options['redrive']=='0' and options['https_retry']=='0'
    assert options['tmode']=='ANSI' and options['runstartup']=='false' and options['log']=='0'
    assert options['use_system_proxy']=='false' and options['https_proxy']==options['http_proxy']
    assert options['proxy_bypass_hosts']=='__dfm_never_bypass.invalid'
    assert not {'reconnect_count','reconnect_interval','sessions','logdata'}&options.keys()
    auth.password=SecretStr('ENCRYPTED_PASSWORD(file:secret,file:other)')
    with pytest.raises(ConnectorError,match='invalid_configuration'):driver_parameters(config,auth,ca,SimpleNamespace(url='http://127.0.0.1:12345'))


def connector():
    c=TeradataConnector.__new__(TeradataConnector);c._cancelled=False;c._committing=False;c._writing=False;c._seen=set()
    return c


def test_values_failclosed_decimal_overflow_timezone_and_latin_unicode():
    c=connector();column=lambda t,**extra:{'universal_type':t,**extra}
    decimal=column(map_teradata_type('DECIMAL(18,6)'))
    assert c._value(Decimal('12.340001'),decimal)==Decimal('12.340001')
    for value in [12.340001,Decimal('1234567890123'),Decimal('1.0000001'),Decimal('NaN')]:
        with pytest.raises(ConnectorError):c._value(value,decimal)
    ts=column(map_teradata_type('TIMESTAMP(6) WITH TIME ZONE'))
    assert c._value(datetime(2026,1,1,tzinfo=timezone.utc),ts).tzinfo is timezone.utc
    with pytest.raises(ConnectorError):c._value(datetime(2026,1,1),ts)
    with pytest.raises(ConnectorError):c._value('Я',column(map_teradata_type('VARCHAR(2)'),character_set_code=1))
    assert c._value('Я',column(map_teradata_type('VARCHAR(2)'),character_set_code=2))=='Я'


def test_unknown_commit_no_false_rollback():
    c=connector();c._writing=True
    class Connection:
        def commit(self):raise ConnectionResetError('native details should not escape')
        def rollback(self):raise AssertionError('must not rollback uncertain commit')
    c.connection=Connection()
    with pytest.raises(ConnectorError,match='unknown_write_result'):c.commit()
    assert c.rollback() is False


def test_write_grant_required_before_metadata_or_driver():
    c=connector();c.metadata=lambda _:pytest.fail('metadata before permission')
    with pytest.raises(ConnectorError,match='write_forbidden'):
        c.begin_write({'name':'t'},('x',),Operation(mode='append'))


def test_closed_error_mapper_does_not_expose_sql_or_credentials():
    c=connector()
    assert c.classify(RuntimeError('[Error 8017] credential=secret')).code=='authentication_error'
    assert c.classify(RuntimeError('[Error 2631] unsafe SQL')).code=='deadlock'
    assert str(c.classify(RuntimeError('password=secret SELECT value')))=='connection_error'


def test_broker_pins_one_destination_rejects_redirect_and_cleans_owned_sockets():
    server=socket.socket();server.bind(('127.0.0.1',0));server.listen(1);server.settimeout(2)
    port=server.getsockname()[1];received=[]
    def echo():
        try:
            stream,_=server.accept()
            with stream:
                value=stream.recv(1024);received.append(value);stream.sendall(value)
        finally:server.close()
    thread=threading.Thread(target=echo);thread.start()
    destination=SimpleNamespace(host='registered.test',hostaddr='127.0.0.1',port=port)
    broker=_PinnedBroker(destination)
    try:
        with socket.create_connection(('127.0.0.1',broker.port),timeout=2) as client:
            client.sendall(b'CONNECT 169.254.169.254:80 HTTP/1.1\r\n\r\n');assert client.recv(1024).startswith(b'HTTP/1.1 403')
        with socket.create_connection(('127.0.0.1',broker.port),timeout=2) as client:
            client.sendall(('CONNECT registered.test:'+str(port)+' HTTP/1.1\r\n\r\n').encode());assert client.recv(1024).startswith(b'HTTP/1.1 200')
            client.sendall(b'synthetic');assert client.recv(1024)==b'synthetic'
    finally:broker.close();thread.join(3)
    assert received==[b'synthetic'] and broker.accepted==1 and broker.denied==1
    assert not broker._thread.is_alive() and not any(t.is_alive() for t in broker._threads)
