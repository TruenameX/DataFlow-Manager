"""Relational SDK extension contracts, independent of external test servers."""
from dataclasses import replace
from uuid import uuid4
import pytest
from pydantic import ValidationError
from dataflow_manager.connectors.configuration import OracleConfig,SQLServerConfig,MySQLConfig,MariaDBConfig
from dataflow_manager.connectors.registry import registry
from dataflow_manager.connectors.sdk import Capability as C,Operation,ConnectorError
from dataflow_manager.connectors.datasets import TypeKind as K,conversion,Conversion
from dataflow_manager.connectors.type_mapping import postgres_type,clickhouse_type,arrow_data_type
from dataflow_manager.connectors.oracle_types import map_oracle_type
from dataflow_manager.connectors.mssql_types import map_mssql_type
from dataflow_manager.connectors.mysql_types import map_mysql_type
from dataflow_manager.connectors.metadata import relational_object,runtime_type
from dataflow_manager.connectors.dialects import projection


def test_exactly_seven_trusted_adapters_no_db2():
    assert {d.connector_id for d in registry.list()}=={'postgresql','clickhouse','s3','oracle','mssql','mysql','mariadb'}
    with pytest.raises(ConnectorError):registry.get('db2')
    with pytest.raises(ConnectorError):registry.get('arbitrary.plugin')


@pytest.mark.parametrize('cls,values',[(OracleConfig,{'service_name':'FREEPDB1'}),(SQLServerConfig,{'database':'synthetic'}),(MySQLConfig,{'database':'synthetic'}),(MariaDBConfig,{'database':'synthetic'})])
@pytest.mark.parametrize('bad',[{'tls':False},{'driver_options':{'host':'169.254.169.254'}},{'host':'user:password@localhost'},{'connection_string':'SERVER=evil'},{'failover':'evil'}])
def test_strict_configs_block_transport_escape(cls,values,bad):
    with pytest.raises(ValidationError):cls.model_validate({'host':'localhost',**values,**bad})


def test_oracle_no_arbitrary_tns_or_sid():
    for value in ['(DESCRIPTION=(ADDRESS=(HOST=evil)))','user/pass@service','a;b','a/b']:
        with pytest.raises(ValidationError):OracleConfig(host='localhost',service_name=value)
    with pytest.raises(ValidationError):OracleConfig(host='localhost',service_name='FREE',sid='ORCL')


@pytest.mark.parametrize('ident',['oracle','mssql','mysql','mariadb'])
def test_contextual_target_capabilities(ident):
    d=registry.get(ident)
    assert not d.capability(C.APPEND,Operation()).supported
    op=Operation(dataset_kind='table',engine='InnoDB',mode='append',write_granted=True,confirmed=True,privileges=frozenset({'insert'}))
    assert d.capability(C.APPEND,op).supported
    assert d.capability(C.TRANSACTIONAL_WRITE,op).supported
    assert not d.capability(C.UPSERT,replace(op,mode='upsert')).supported
    assert d.capability(C.UPSERT,replace(op,mode='upsert',privileges=frozenset({'insert','validated_unique_key'}))).supported
    assert not d.capability(C.APPEND,replace(op,dataset_kind='view')).supported
    assert not d.capability(C.JOIN_PUSHDOWN,op).supported
    if ident in {'mysql','mariadb'}:assert not d.capability(C.APPEND,replace(op,engine='MyISAM')).supported


def test_dataset_hierarchies_and_key_ids_are_native():
    source=uuid4();t=map_mysql_type('int',nullable=False)
    metadata={'server_version':'test','database':'d','schema':'s','name':'quoted.table','kind':'table','engine':'InnoDB',
        'columns':[{'name':'key','position':1,'native_type':'int','universal_type':t,'nullable':False}],
        'unique_keys':[{'name':'pk','columns':['key'],'validated':True,'deferrable':False}]}
    for ident,kinds in [('oracle',['schema','table']),('mssql',['database','schema','table']),('mysql',['database','table']),('mariadb',['database','table'])]:
        obj=relational_object(source,{**metadata,'connector_id':ident})
        assert [p[0] for p in obj['path']]==kinds
        assert obj['unique_keys'][0]['columns']==[obj['columns'][0]['id']]
        assert obj['dataset_id']==relational_object(source,{**metadata,'connector_id':ident})['dataset_id']


def decimal_types():
    pa=pytest.importorskip('pyarrow')
    return [postgres_type('numeric(18,6)'),clickhouse_type('Nullable(Decimal(18,6))'),arrow_data_type(pa.decimal128(18,6)),
        map_oracle_type('NUMBER',precision=18,scale=6),map_mssql_type('decimal',precision=18,scale=6),
        map_mysql_type('decimal(18,6)'),map_mysql_type('decimal(18,6)')]


@pytest.mark.parametrize('left',range(7))
@pytest.mark.parametrize('right',range(7))
def test_seven_connector_exact_decimal_matrix(left,right):
    types=decimal_types()
    assert conversion(types[left],types[right]) is Conversion.EXACT


def test_relational_native_semantics_are_not_name_equivalence():
    assert map_oracle_type('DATE').kind is K.TIMESTAMP
    assert map_oracle_type('DATE').precision==0
    assert map_oracle_type('NUMBER').kind is K.UNSUPPORTED
    assert map_mssql_type('ROWVERSION').kind is K.BINARY
    assert map_mysql_type('BIGINT UNSIGNED').kind is K.UINT
    assert map_mysql_type('TIME').kind is K.UNSUPPORTED
    assert map_mysql_type('TINYINT(1)').kind is K.INT
    assert runtime_type(map_mssql_type('DATETIME2(7)'))=='unsupported'
    assert conversion(map_mysql_type('bigint unsigned'),postgres_type('bigint')) is Conversion.VALIDATE
    assert conversion(map_mysql_type('decimal(38,12)'),postgres_type('double precision')) is Conversion.LOSSY


@pytest.mark.parametrize('ident,quotechar',[('oracle','"'),('mssql','['),('mysql','`'),('mariadb','`')])
def test_dialects_quote_identifiers_no_user_sql(ident,quotechar):
    b={'connector_id':ident,'path':[['database','d'],['schema','s']],'name':'x; DELETE FROM t','columns':[]}
    sql=projection(b,['name]"`'])
    assert sql.startswith('SELECT '+quotechar)
    assert quotechar+'x; DELETE FROM t' in sql
    with pytest.raises(ConnectorError):projection(b,['x\n'])


def test_metadata_comparison_preserves_canonical_parameters_not_native_aliases():
    from dataclasses import asdict
    from dataflow_manager.connectors.metadata import compare_datasets
    def obj(native,length):
        t=map_mysql_type(native,length=length)
        return {'name':'d','kind':'table','columns':[{'name':'value','data_type':'text','nullable':True,'native_type':native,'universal_type':asdict(t)}]}
    assert compare_datasets(obj('varchar(10)',10),obj('varchar(20)',20))['status']=='modified'
    assert compare_datasets(obj('varchar(10)',10),obj('text',10))['status']=='unchanged'


def test_string_native_representation_needs_runtime_validation():
    assert conversion(map_mssql_type('nvarchar(10)'),map_mssql_type('varchar(10)')) is Conversion.VALIDATE
    assert conversion(map_mysql_type('varchar(10)'),map_oracle_type('VARCHAR2',length=10)) is Conversion.VALIDATE


def test_partial_universal_metadata_is_unknown_not_removed_or_modified():
    from dataclasses import asdict
    from dataflow_manager.connectors.metadata import compare_datasets
    left={'name':'d','kind':'table','columns':[{'name':'value','data_type':'text','nullable':True}]}
    right={'name':'d','kind':'table','columns':[{**left['columns'][0],'universal_type':asdict(map_mysql_type('varchar(10)'))}]}
    result=compare_datasets(left,right)
    assert result['status']=='unknown'
    assert result['unknown_properties']==['columns.value.universal_type']


@pytest.mark.parametrize('ident',['oracle','mssql','mysql','mariadb'])
def test_untested_native_versions_cannot_execute(ident):
    op=Operation(system_version='999.0.unknown',dataset_kind='table',engine='InnoDB')
    assert not registry.get(ident).capability(C.BATCH_READ,op).supported


def test_mapping_rejects_unsupported_native_timezone_and_lossy_numeric_before_dml():
    from dataclasses import asdict
    from dataflow_manager.connectors.metadata import check_mapping_conversion
    from dataflow_manager.execution.domain import ExecutionError
    def column(t,runtime):return {'data_type':runtime,'nullable':t.nullable,'universal_type':asdict(t)}
    source=column(map_mssql_type('datetimeoffset(6)'),'timestamp(6) with time zone')
    target={'data_type':'timestamp(6) with time zone','nullable':True}
    with pytest.raises(ExecutionError,match='unsupported_profile'):check_mapping_conversion(source,target)
    with pytest.raises(ExecutionError,match='unsupported_profile'):
        check_mapping_conversion(column(map_mysql_type('decimal(38,12)'),'numeric(38,12)'),column(map_oracle_type('NUMBER',precision=18,scale=6),'numeric(18,6)'))
    check_mapping_conversion(column(map_mysql_type('bigint unsigned'),'numeric(20,0)'),{'data_type':'numeric(20,0)','nullable':True})
