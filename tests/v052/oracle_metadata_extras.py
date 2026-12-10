"""Real Oracle materialized-view identity/discovery/metadata; UUID-owned only."""
import json
from pathlib import Path
from uuid import uuid4
from oracle_stand import ROOT,load,sql
from oracle_live import client
from dataflow_manager.connectors.configuration import OracleConfig,PasswordAuth
from dataflow_manager.connectors.oracle import OracleConnector


def main():
    state,_=load();suffix=uuid4().hex[:16].upper();owner='DFM_MV_'+suffix;name='MV_'+suffix;created=False
    result={'connector':'oracle','synthetic_only':True,'protected_resources_touched':False,'fixture_name':name}
    try:
        password='A'+uuid4().hex+'z9'
        sql(state,f'alter session set container=FREEPDB1;\ncreate user "{owner}" identified by "{password}";')
        created=True
        sql(state,f'alter session set container=FREEPDB1;\ngrant create session,create table,create materialized view to "{owner}";\nalter user "{owner}" quota 20M on users;\ncreate table "{owner}"."BASE" ("ID" NUMBER(9,0),"VALUE" NUMBER(18,6));\ninsert into "{owner}"."BASE" values(1,12.340001);\ninsert into "{owner}"."BASE" values(2,NULL);\ncommit;\ncreate materialized view "{owner}"."{name}" build immediate refresh complete on demand as select "ID","VALUE" from "{owner}"."BASE";')
        with client() as template:
            config=OracleConfig(host=template.config.host,port=template.config.port,service_name=template.config.service_name,schema_name=owner)
        from ipaddress import ip_network
        from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget
        policy=NetworkPolicy((NetworkTarget(config.host,frozenset({config.port}),(ip_network('127.0.0.1/32'),)),))
        with OracleConnector(config,PasswordAuth(username=owner,password=password),policy=policy,ca_file=state['ca_file']) as c:
            found=c.discover(prefix=name,limit=10)['items']
            result['discovered_kinds']=[row['kind'] for row in found]
            assert len(found)==1 and found[0]['kind']=='materialized_view','MV_DISCOVERY_MUST_BE_UNIQUE_NATIVE_KIND'
            page=c.discover(prefix=name,limit=1)
            assert len(page['items'])==1 and page['items'][0]['kind']=='materialized_view' and page['cursor'] is None
            metadata=c.metadata({'schema':owner,'name':name})
            assert metadata['kind']=='materialized_view'
            assert [column['name'] for column in metadata['columns']]==['ID','VALUE']
            assert metadata['native_metadata']['definition_metadata']
            actual=[row for batch in c.read_batches({'schema':owner,'name':name},('ID','VALUE')) for row in batch]
            from decimal import Decimal
            expected=[(Decimal(1),Decimal('12.340001')),(Decimal(2),None)]
            assert sorted(actual)==sorted(expected)
            result.update(status='PASS',metadata_native_kind='materialized_view',bounded_definition_available=True,exact_materialized_data_matches_base=True)
    finally:
        if created:sql(state,f'alter session set container=FREEPDB1;\ndrop user "{owner}" cascade;')
        result['owned_fixture_cleanup']='PASS'
        (ROOT/'tests/v052/oracle-metadata-extras-results.json').write_text(json.dumps(result,indent=2)+'\n')
    print('PASS Oracle actual materialized-view discovery/metadata/identity/read/owned cleanup')


if __name__=='__main__':
    try:main()
    except Exception as error:
        import traceback
        state,_=load();(Path(state['private_dir'])/'metadata-extras-error.txt').write_text(traceback.format_exc())
        print('ORACLE_METADATA_EXTRAS_FAILED '+type(error).__name__);raise SystemExit(1)
