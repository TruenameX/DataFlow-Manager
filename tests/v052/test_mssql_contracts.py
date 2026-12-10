"""SQL Server adapter regressions; no external DB as a substitute for live suite."""
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock,call
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from datetime import timedelta,timezone
from dataflow_manager.connectors.mssql import SQLServerConnector,quote_identifier,projection,_strict_host
from dataflow_manager.connectors.mssql_types import map_mssql_type
from dataflow_manager.connectors.datasets import TypeKind as K
from dataflow_manager.connectors.sdk import ConnectorError


@pytest.mark.parametrize('native,kind,bits', [('tinyint',K.UINT,8),('smallint',K.INT,16),('int',K.INT,32),('bigint',K.INT,64),('bit',K.BOOLEAN,None),('real',K.FLOAT,32),('float',K.FLOAT,64),('rowversion',K.BINARY,None),('timestamp',K.BINARY,None),('uniqueidentifier',K.UUID,None),('geography',K.UNSUPPORTED,None)])
def test_native_types_are_explicit(native,kind,bits):
    t=map_mssql_type(native);assert t.kind is kind and t.bits==bits
    if native in ('rowversion','timestamp'):assert t.length==8


def test_native_decimal_unicode_temporal_parameters_preserved():
    t=map_mssql_type('decimal',nullable=False,precision=38,scale=12);assert (t.precision,t.scale,t.nullable)==(38,12,False)
    assert map_mssql_type('money').scale==4
    assert map_mssql_type('nvarchar(128)').length==128
    assert map_mssql_type('datetime2',scale=7).precision==7
    assert map_mssql_type('datetimeoffset(6)').timezone=='offset'


def test_quoting_does_not_make_name_into_sql():
    assert quote_identifier('a]b')=='[a]]b]'
    assert projection('db','schema','t',['x]; DROP TABLE y; --'])=='SELECT [x]]; DROP TABLE y; --] FROM [db].[schema].[t]'
    for bad in ('', 'a\x00b', 'x'*129):
        with pytest.raises(ConnectorError):quote_identifier(bad)


def test_strict_tls_san_rejects_matching_cn_with_wrong_san():
    from OpenSSL.crypto import X509
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048);now=datetime.now(timezone.utc)
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'good.test')])
    cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
        .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName('wrong.test')]),False).sign(key,hashes.SHA256()))
    assert not _strict_host(X509.from_cryptography(cert),b'good.test')
    assert _strict_host(X509.from_cryptography(cert),b'wrong.test')


def bare():
    c=SQLServerConnector.__new__(SQLServerConnector);c._writing=True;c._committing=False;c.connection=Mock();return c


def test_commit_failure_stays_unknown_and_cannot_claim_rollback():
    c=bare();c.connection.commit.side_effect=OSError('arbitrarysecret')
    with pytest.raises(ConnectorError) as error:c.commit()
    assert error.value.code=='unknown_write_result' and str(error.value)=='unknown_write_result'
    assert c.rollback() is False
    c.connection.rollback.assert_not_called()


def test_rollback_acknowledgement_is_required():
    c=bare();assert c.rollback() is True
    c.connection.rollback.side_effect=OSError();assert c.rollback() is False


def test_values_reject_loss_unsigned_precision_legacy_nonunicode():
    c=bare()
    def col(native,**kw):return {'nullable':False,'native_type':native,'universal_type':map_mssql_type(native,False,**kw)}
    assert c._value(255,col('tinyint'))==255
    assert c._value('Я',col('nvarchar',length=1))=='Я'
    assert c._value(Decimal('123.120000'),col('decimal',precision=18,scale=6))==Decimal('123.120000')
    for value,column in [(256,col('tinyint')),('Я',col('varchar',length=5)),('😀',col('nvarchar',length=1)),(Decimal('1.0000001'),col('decimal',precision=18,scale=6)),(1.1,col('decimal',precision=18,scale=6)),(1/3,col('real')),(2**53+1,col('float'))]:
        with pytest.raises(ConnectorError):c._value(value,column)


def test_tds_route_is_rejected_before_new_socket_without_global_patch(monkeypatch,tmp_path):
    import pytds
    from dataflow_manager.connectors.configuration import PasswordAuth
    from dataflow_manager.connectors.mssql import _connect
    class RedirectSocket:
        def __init__(self,*args,**kwargs):
            from contextlib import nullcontext
            self._main_session=SimpleNamespace(process_prelogin=None,querying_context=lambda _:nullcontext())
        def login(self):return {'server':'169.254.169.254','port':80}
    monkeypatch.setattr(pytds,'_TdsSocket',RedirectSocket)
    network=Mock(side_effect=AssertionError('unexpected internal socket'))
    monkeypatch.setattr(pytds.socket,'create_connection',network)
    original_connect=pytds._connect;original_validate=pytds.tls.validate_host
    from cryptography.hazmat.primitives import serialization
    ca=tmp_path/'ca.pem';key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    now=datetime.now(timezone.utc);name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'synthetic')])
    cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(2)
        .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=1)).sign(key,hashes.SHA256()))
    ca.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    with pytest.raises(ConnectorError) as error:
        _connect(pytds,host='mssql.test',port=1433,database='synthetic',auth=PasswordAuth(username='synthetic',password='synthetic'),ca_file=ca,transport=Mock())
    assert error.value.code=='network_policy_denied'
    network.assert_not_called()
    assert pytds._connect is original_connect and pytds.tls.validate_host is original_validate


def test_cancel_sends_attention_without_second_reader():
    import threading,pytds
    c=bare();c._transport=Mock();c.driver=pytds
    c.connection=SimpleNamespace(_dfm_wire_lock=threading.Lock())
    session=SimpleNamespace(state=pytds.tds_base.TDS_PENDING,in_cancel=False,put_cancel=Mock(),process_cancel=Mock())
    c.cursor=SimpleNamespace(_session=session)
    c.cancel_safe(timeout=.01)
    session.put_cancel.assert_called_once();session.process_cancel.assert_not_called()
    assert c._cancelled


def test_cancel_during_rpc_encoding_uses_socket_shutdown_not_packet_interleave():
    import threading
    c=bare();c._transport=Mock();lock=threading.Lock();lock.acquire()
    c.connection=SimpleNamespace(_dfm_wire_lock=lock);c.cursor=Mock()
    try:c.cancel_safe(timeout=.01)
    finally:lock.release()
    c._transport.shutdown.assert_called_once()
    c.cursor._session.put_cancel.assert_not_called()


def test_catalog_budget_fetches_one_row_and_stops_before_accumulation():
    c=bare();c._cancelled=False
    class Cursor:
        description=[('definition',)]
        def __init__(self):self.fetches=[];self.closed=False
        def execute(self,*_):pass
        def fetchmany(self,size):self.fetches.append(size);return [('x'*65536,)]
        def close(self):self.closed=True
    cursor=Cursor();c.connection=SimpleNamespace(cursor=lambda:cursor)
    with pytest.raises(ConnectorError,match='resource_limit'):c._rows('synthetic catalog')
    assert cursor.fetches==[1]*65 and cursor.closed


def test_catalog_row_limit_stops_stream_with_one_bounded_lookahead():
    c=bare();c._cancelled=False
    cursor=Mock();cursor.description=[('name',)];cursor.fetchmany.return_value=[('synthetic',)]
    c.connection=SimpleNamespace(cursor=lambda:cursor)
    with pytest.raises(ConnectorError,match='resource_limit'):c._rows('synthetic catalog',limit=2)
    assert cursor.fetchmany.call_args_list==[call(1)]*3
    cursor.close.assert_called_once()


def test_catalog_definitions_have_sql_side_size_and_explicit_limit_flag():
    from dataflow_manager.connectors.mssql import _catalog_text
    sql=_catalog_text('dc.definition','default_definition')
    assert 'DATALENGTH(dc.definition)<=65536' in sql
    assert 'THEN dc.definition ELSE NULL' in sql
    assert '[default_definition_limited]' in sql
    assert 'SUBSTRING' not in sql and 'LEFT(' not in sql
