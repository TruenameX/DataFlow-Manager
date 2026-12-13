"""Pure Vertica contract guards; real server evidence is separate."""
from datetime import datetime,timezone
from decimal import Decimal
from types import SimpleNamespace
import pytest
from dataflow_manager.connectors.datasets import TypeKind as K
from dataflow_manager.connectors.sdk import ConnectorError
from dataflow_manager.connectors.vertica import VerticaConnector,quote_identifier,projection,_connection_class
from dataflow_manager.connectors.vertica_types import map_vertica_type

@pytest.mark.parametrize('name',['tinyint','smallint','integer','int','bigint'])
def test_integer_aliases_are_native_64bit(name):
 t=map_vertica_type(name);assert t.kind is K.INT and t.bits==64
@pytest.mark.parametrize('native,kind,properties',[
 ('numeric(38,12)',K.DECIMAL,{'precision':38,'scale':12}),('numeric(1024,100)',K.DECIMAL,{'precision':1024,'scale':100}),
 ('long varchar(65000)',K.STRING,{'length':65000}),('varbinary(30)',K.BINARY,{'length':30}),
 ('timestamp(3) with time zone',K.TIMESTAMPTZ,{'precision':3,'timezone':'UTC','unit':'ms'}),
 ('uuid',K.UUID,{}),('double precision',K.FLOAT,{'bits':64}),('boolean',K.BOOLEAN,{})])
def test_native_parameters(native,kind,properties):
 t=map_vertica_type(native,False);assert t.kind is kind and not t.nullable
 for k,v in properties.items():assert getattr(t,k)==v
@pytest.mark.parametrize('native',['interval day to second','array[int]','row(id int)','geometry','time with time zone','numeric(1025,0)'])
def test_unknown_semantics_fail_closed(native):assert map_vertica_type(native).kind is K.UNSUPPORTED

def test_quoted_identifier_no_sql_passthrough():
 assert quote_identifier('a"b')=='"a""b"';assert projection('s','t',('x',))=='SELECT "x" FROM "s"."t"'
 for name in ('','x\x00',True,'x'*129):
  with pytest.raises(ConnectorError):quote_identifier(name)

def test_native_exact_value_guards():
 c=VerticaConnector.__new__(VerticaConnector)
 fields=('i','n','s','t');columns={n:{'nullable':False,'universal_type':map_vertica_type(native,False)} for n,native in zip(fields,('int','numeric(18,6)','varchar(8)','timestamp(6)'))}
 c._validate((2**63-1,Decimal('1.234567'),'世界',datetime(2026,1,1)),fields,columns)
 for row in [(2**63,Decimal('1'),'x',datetime(2026,1,1)),(1,Decimal('1.2345678'),'x',datetime(2026,1,1)),(1,Decimal('1'),'世界世界',datetime(2026,1,1)),(1,Decimal('1'),'x',datetime(2026,1,1,tzinfo=timezone.utc))]:
  with pytest.raises(ConnectorError):c._validate(row,fields,columns)

def test_wire_message_budget_rejects_before_read():
 cls=_connection_class();c=cls.__new__(cls);calls=[];c.close_socket=lambda:calls.append('closed')
 with pytest.raises(ConnectorError,match='resource_limit'):c.read_bytes(8388609)
 assert calls==['closed']

def test_failover_and_gss_are_forbidden():
 cls=_connection_class();c=cls.__new__(cls)
 for callback,args,code in [(c.balance_load,(None,),'network_policy_denied'),(c.make_GSS_authentication,(),'authentication_error'),(c.reset_connection,(),'unsupported_operation')]:
  with pytest.raises(ConnectorError,match=code):callback(*args)
 assert 'redacted' in str(c)
