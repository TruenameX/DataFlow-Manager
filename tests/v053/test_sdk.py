"""Backwards-compatible analytical contract tests; these do not replace native servers."""
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4
import pytest
from dataflow_manager.connectors.configuration import GreenplumConfig,TeradataConfig,VerticaConfig,StarRocksConfig
from dataflow_manager.connectors.sdk import Capability as C,Operation,NativeLoadRecord
from dataflow_manager.connectors.registry import registry
from dataflow_manager.connectors.datasets import DataType as T,TypeKind as K
from dataflow_manager.connectors.metadata import relational_object


def test_exactly_fourteen_trusted_connector_ids_no_excluded_products():
    assert {x.connector_id for x in registry.list()}=={'postgresql','clickhouse','s3','hdfs','local_fs','sftp','oracle','mssql','mysql','mariadb','greenplum','teradata','vertica','starrocks'}


@pytest.mark.parametrize('cls,extra',[(GreenplumConfig,{}),(VerticaConfig,{}),(TeradataConfig,{}),(StarRocksConfig,{'load_host':'127.0.0.1'})])
@pytest.mark.parametrize('bad',[{'tls':False},{'driver_options':{'host':'169.254.169.254'}},{'connection_string':'bad'},{'host':'user:password@localhost'}])
def test_analytical_configuration_is_closed_and_tls_mandatory(cls,extra,bad):
    with pytest.raises(ValueError):cls(host='127.0.0.1',database='synthetic',**extra).model_copy(update={}).__class__.model_validate({'host':'127.0.0.1','database':'synthetic',**extra,**bad})


def test_new_flags_do_not_fall_into_postgres_legacy_catch_all():
    pg=registry.get('postgresql');op=Operation(dataset_kind='table',mode='append',write_granted=True,confirmed=True,privileges=frozenset({'insert'}))
    for c in (C.ASYNCHRONOUS_LOAD,C.LOAD_STATUS,C.BULK_READ,C.DISTRIBUTION_METADATA,C.PARTITION_METADATA):assert not pg.capability(c,op).supported
    assert pg.capability(C.BULK_WRITE,op).supported
    assert not pg.capability(C.BULK_WRITE,replace(op,confirmed=False)).supported


def test_unverified_teradata_cannot_obtain_capability_even_driver_installed():
    d=registry.get('teradata');assert d.status=='not_verified'
    assert not d.capability(C.CONNECTION_CHECK,Operation()).supported
    assert not d.capability(C.WRITE,Operation(dataset_kind='table',mode='append',write_granted=True,confirmed=True)).supported


def test_mpp_catalog_estimates_do_not_create_structural_drift():
    source=uuid4();m={'connector_id':'greenplum','database':'synthetic','schema':'etl','name':'data','kind':'table',
        'columns':[{'name':'id','position':1,'native_type':'int4','nullable':False,'universal_type':T(K.INT,'int4',nullable=False,bits=32)}],
        'native_metadata':{'estimated_rows':{'value':1,'kind':'catalog_estimate'},'distribution':{'kind':'hash','keys':['id']}}}
    old=relational_object(source,m);m['native_metadata']['estimated_rows']['value']=20000;new=relational_object(source,m)
    assert old['dataset_id']==new['dataset_id'] and old['structure_digest']==new['structure_digest']
    m['native_metadata']['distribution']['keys']=[];assert relational_object(source,m)['structure_digest']!=old['structure_digest']


@pytest.mark.parametrize('values',[{'label':'password@url'},{'operation_id':'http://evil'},{'accepted_rows':True},{'rejected_rows':-1},{'publication_status':'HTTP200'},{'load_status':'arbitrary error message'}])
def test_load_history_projection_is_closed_and_record_free(values):
    base={'label':'dfm_123_1','operation_id':'123','submitted_rows':2,'accepted_rows':2,'rejected_rows':0,'load_status':'FINISHED','publication_status':'PUBLISHED'}
    with pytest.raises(ValueError):NativeLoadRecord(**(base|values))


def test_native_metadata_can_retain_vertica_precision1024_without_runtime_claim():
    from dataflow_manager.connectors.metadata import runtime_type
    t=T(K.DECIMAL,'numeric(1024,15)',precision=1024,scale=15)
    assert runtime_type(t)=='unsupported'


def test_unknown_native_view_nullability_is_not_reported_as_missing_or_changed():
    from dataflow_manager.connectors.metadata import compare_datasets
    column={'name':'id','data_type':'integer','nullable':True,'universal_type':{'kind':'signed_integer','native':'int','nullable':True,'bits':32},'nullability_known':False}
    left={'name':'v','kind':'view','columns':[column]};right=deepcopy(left)
    right['columns'][0].pop('nullability_known');right['columns'][0]['nullable']=False;right['columns'][0]['universal_type']['nullable']=False
    result=compare_datasets(left,right)
    assert result['status']=='unknown' and result['changed_fields']==[] and 'columns.id.nullable' in result['unknown_properties']


def eleven_decimal_types():
    from dataflow_manager.connectors.type_mapping import postgres_type,clickhouse_type,arrow_data_type
    from dataflow_manager.connectors.oracle_types import map_oracle_type
    from dataflow_manager.connectors.mssql_types import map_mssql_type
    from dataflow_manager.connectors.mysql_types import map_mysql_type
    from dataflow_manager.connectors.greenplum_types import map_greenplum_type
    from dataflow_manager.connectors.teradata_types import map_teradata_type
    from dataflow_manager.connectors.vertica_types import map_vertica_type
    from dataflow_manager.connectors.starrocks_types import map_starrocks_type
    pa=pytest.importorskip('pyarrow')
    return [postgres_type('numeric(18,6)'),clickhouse_type('Nullable(Decimal(18,6))'),arrow_data_type(pa.decimal128(18,6)),
        map_oracle_type('NUMBER',precision=18,scale=6),map_mssql_type('decimal',precision=18,scale=6),
        map_mysql_type('decimal(18,6)'),map_mysql_type('decimal(18,6)'),map_greenplum_type('numeric(18,6)'),
        map_teradata_type('DECIMAL(18,6)'),map_vertica_type('numeric(18,6)'),map_starrocks_type('decimal(18,6)')]


@pytest.mark.parametrize('left',range(11))
@pytest.mark.parametrize('right',range(11))
def test_eleven_connector_decimal_structural_compatibility(left,right):
    # Structural SDK proof, explicitly not native Teradata execution evidence.
    from dataflow_manager.connectors.datasets import conversion,Conversion
    values=eleven_decimal_types()
    assert conversion(values[left],values[right]) is Conversion.EXACT


def test_unverified_worker_rejects_before_configuration_and_decryption():
    from dataflow_manager.connectors.session import open_connector
    from dataflow_manager.connectors.sdk import ConnectorError
    with pytest.raises(ConnectorError) as error:
        open_connector({'connector_id': 'teradata'}, {})
    assert error.value.code == 'unsupported_operation'


@pytest.mark.parametrize('roles', [('Source',), ('Mapping', 'Target')])
def test_imported_teradata_plan_denied_even_with_driver(roles, monkeypatch):
    from tests.v05.test_planner import graph
    from dataflow_manager.execution.planner import physical_plan, ExecutionError
    definition = graph()
    monkeypatch.setattr(type(registry.get('teradata')), 'driver_available', property(lambda _: True))
    for node in definition['nodes']:
        if node['type'] in roles:
            binding = node['config']['binding']
            del binding['schema']
            binding.update(format_version=2, connector_id='teradata', dataset_id='ds_'+'a'*64,
                           structure_digest='a'*64, path=[['table', 'Table']])
    with pytest.raises(ExecutionError) as error:
        physical_plan(definition)
    assert error.value.code == 'unsupported_profile'


def test_vertica_diagnostics_never_export_inline_key_or_persist_errors(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from tests.v053 import vertica_stand
    monkeypatch.setattr(vertica_stand, 'PRIVATE', tmp_path)
    for rc in (0, 1):
        result = SimpleNamespace(returncode=rc, stdout=b'PRIVATE KEY synthetic', stderr=b'synthetic')
        monkeypatch.setattr(vertica_stand.subprocess, 'run', lambda *a, **kw: result)
        with pytest.raises(RuntimeError) as error:
            vertica_stand.docker('exec')
        assert 'synthetic' not in str(error.value)
        assert not list(tmp_path.iterdir())
