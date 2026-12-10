"""Connector contract unit suite; live systems have separate evidence."""
from dataclasses import replace
from decimal import Decimal
from uuid import uuid4
import json
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
from dataflow_manager.connectors.configuration import S3Config,ClickHouseConfig
from dataflow_manager.connectors.datasets import DataType as T,TypeKind as K,conversion,Conversion,DatasetIdentity,attribute_id,arrow_type
from dataflow_manager.connectors.registry import registry
from dataflow_manager.connectors.sdk import Capability as C,Operation,ConnectorError
from dataflow_manager.connectors.type_mapping import clickhouse_type,postgres_type
from dataflow_manager.main import app


def test_contextual_capabilities_enforced():
    pg=registry.get('postgresql');ch=registry.get('clickhouse');s3=registry.get('s3')
    assert not pg.capability(C.APPEND,Operation()).supported
    granted=Operation(write_granted=True,confirmed=True,privileges=frozenset({'insert'}),dataset_kind='table',engine='MergeTree',mode='append')
    assert ch.capability(C.APPEND,granted).supported
    for engine in ('Distributed','ReplacingMergeTree','Log','Memory'):
        with pytest.raises(ConnectorError):ch.capability(C.APPEND,replace(granted,engine=engine)).require()
    assert not ch.capability(C.ROLLBACK,granted).supported
    assert not ch.capability(C.UPSERT,granted).supported
    assert not s3.capability(C.SQL_PREVIEW,Operation()).supported
    op=Operation(write_granted=True,confirmed=True,privileges=frozenset({'put_object'}),mode='create',format='parquet')
    assert not s3.capability(C.OBJECT_PUBLICATION,op).supported
    assert s3.capability(C.OBJECT_PUBLICATION,replace(op,conditional_create_verified=True)).supported


@pytest.mark.parametrize('bad',[{'tls':False},{'driver_options':{'host':'169.254.169.254'}},{'host':'https://user:password@localhost'},{'host':'a,b'}])
def test_configuration_does_not_accept_driver_escape_hatches(bad):
    with pytest.raises(ValidationError):ClickHouseConfig.model_validate({'host':'localhost',**bad})


def test_prefix_boundary_and_no_fake_schema():
    c=S3Config(host='127.0.0.1',bucket='synthetic',prefixes=('safe/',))
    assert c.allows('safe/a.parquet')
    for key in ('safe-other/a','safe/../other','/safe/a','safe/./a','safe/a\x00'):
        assert not c.allows(key)
    identity=DatasetIdentity(uuid4(),'s3',(('bucket','synthetic'),('prefix','safe/'),('object','a.parquet')),'object')
    assert identity.id==replace(identity).id
    assert attribute_id(identity,'a')!=attribute_id(identity,'b')
    assert all(kind!='schema' for kind,_ in identity.path)


def test_exactness_unsigned_decimal_timezone_and_native_preservation():
    unsigned=clickhouse_type('Nullable(LowCardinality(UInt64))')
    assert unsigned.kind is K.UINT and unsigned.bits==64 and unsigned.nullable
    signed=T(K.INT,'bigint',bits=64)
    assert conversion(unsigned,signed) is Conversion.VALIDATE
    assert conversion(signed,T(K.FLOAT,'double',bits=64)) is Conversion.LOSSY
    assert conversion(T(K.DECIMAL,'a',precision=38,scale=12),T(K.DECIMAL,'b',precision=18,scale=6)) is Conversion.LOSSY
    assert conversion(T(K.TIMESTAMP,'timestamp',unit='us'),T(K.TIMESTAMPTZ,'timestamptz',unit='us',timezone='UTC')) is Conversion.UNSUPPORTED
    assert clickhouse_type("DateTime64(9, 'UTC')").unit=='ns'
    assert clickhouse_type('FixedString(12)').kind is K.BINARY
    array=clickhouse_type('Array(Tuple(id UInt32, total Decimal(18, 6)))')
    assert array.children[0][1].children[1][1].precision==18
    assert postgres_type('numeric(18,6)').scale==6
    unknown=clickhouse_type('Map(String,String)')
    assert conversion(unknown,unknown) is Conversion.UNSUPPORTED


def test_arrow_exact_batch_bridge():
    pa=pytest.importorskip('pyarrow')
    t=T(K.DECIMAL,'Decimal(38,12)',precision=38,scale=12)
    values=[Decimal('12345678901234567890123456.123456789012'),None]
    assert pa.array(values,type=arrow_type(t)).to_pylist()==values
    assert pa.array([2**64-1],type=arrow_type(T(K.UINT,'UInt64',bits=64))).to_pylist()==[2**64-1]
    with pytest.raises(ValueError):arrow_type(T(K.UINT,'UInt128',bits=128))


def test_catalog_available_without_service_database():
    c=TestClient(app,base_url='http://127.0.0.1')
    result=c.get('/api/v1/connectors')
    assert result.status_code==200
    rows=result.json();assert {r['connector_id'] for r in rows}>={'postgresql','clickhouse','s3'}
    assert all('configuration_schema' in r and 'capabilities' in r for r in rows)
    assert c.get('/api/v1/connectors/arbitrary.plugin').status_code==404
    assert all(r['status']=='available' for r in rows if r['connector_id'] in {'postgresql','clickhouse','s3'})


@pytest.mark.parametrize('format',['parquet','csv','jsonl'])
def test_files_roundtrip_all_values(tmp_path,format):
    pa=pytest.importorskip('pyarrow')
    from dataflow_manager.connectors.formats import read_batches,write_batch,infer_schema
    from datetime import datetime,timezone
    schema=pa.schema([pa.field('id',pa.uint64()),pa.field('total',pa.decimal128(18,6)),
        pa.field('name',pa.string()),pa.field('at',pa.timestamp('us',tz='UTC'))])
    rows=[{'id':2**64-1,'total':Decimal('123456789012.123456'),'name':'', 'at':datetime(2026,1,1,1,2,3,456789,tzinfo=timezone.utc)},
          {'id':None,'total':None,'name':r'\N','at':None},
          {'id':3,'total':Decimal('-0.000001'),'name':'Кириллица, "quoted"\nline','at':None}]
    path=tmp_path/('data.'+format);batch=pa.RecordBatch.from_pylist(rows,schema=schema)
    write_batch(path,batch,format)
    actual=[row for batch in read_batches(path,format,schema,batch_rows=2) for row in batch.to_pylist()]
    assert actual==rows
    with pytest.raises(ConnectorError):write_batch(path,batch,format)
    if format!='parquet':
        with pytest.raises(ConnectorError):infer_schema(path,format)


def test_no_implicit_type_string_fallback():
    with pytest.raises(ValueError):arrow_type(T(K.UNSUPPORTED,'custom'))


def test_explicit_sampling_and_discovery_request_contracts():
    from dataflow_manager.connectors.api import MetadataRequest,DiscoveryRequest,DeclaredField
    assert MetadataRequest(name='x.csv',format='csv').sample_data_read is False
    assert MetadataRequest(name='x.csv',format='csv',sample_data_read=True).sample_data_read is True
    with pytest.raises(ValidationError):DeclaredField(name='x',data_type='integer',native_type='int8')
    with pytest.raises(ValidationError):DiscoveryRequest(limit=501)


def test_native_unsupported_comparison_stays_unknown():
    from dataflow_manager.connectors.metadata import compare_datasets
    a={'name':'data','kind':'object','columns':[{'name':'value','data_type':'unsupported','native_type':'binary','nullable':True}]}
    b={'name':'data','kind':'object','columns':[{'name':'value','data_type':'unsupported','native_type':'struct<child:int64>','nullable':True}]}
    result=compare_datasets(a,b)
    assert result['status']=='unknown' and result['unknown_properties']==['columns.value.type']


def test_native_arrow_nested_types_preserve_parameters():
    pa=pytest.importorskip('pyarrow')
    from dataflow_manager.connectors.type_mapping import arrow_data_type
    nested=pa.struct([pa.field('events',pa.list_(pa.field('item',pa.timestamp('ns',tz='UTC'),nullable=False))),pa.field('total',pa.decimal256(50,12))])
    value=arrow_data_type(nested)
    assert value.kind is K.STRUCT
    assert value.children[0][1].children[0][1].precision==9
    assert value.children[0][1].children[0][1].nullable is False
    assert value.children[1][1].precision==50 and value.children[1][1].scale==12
