"""Real SQL Server sequence metadata under the existing restricted user."""
import json
from pathlib import Path
from uuid import uuid4
from mssql_stand import ROOT,load
from mssql_live import clients,execute


def main():
    state,_=load();suffix=uuid4().hex[:16];table='metadata_'+suffix;sequence='sequence_'+suffix;created=[]
    result={'connector':'mssql','synthetic_only':True,'protected_resources_touched':False,'fixture_objects':[table,sequence]}
    try:
        with clients(admin=True,database=state['database']) as owner:
            execute(owner,f'CREATE TABLE etl.[{table}] ([id] int NOT NULL)');created.append(('TABLE',table))
            execute(owner,f'CREATE SEQUENCE etl.[{sequence}] AS bigint START WITH 17 INCREMENT BY 5');created.append(('SEQUENCE',sequence))
            owner.connection.commit()
        with clients() as c:
            meta=c.metadata({'database':state['database'],'schema':'etl','name':table})
            selected=[item for item in meta['native_metadata']['sequences'] if item['name']==sequence]
            assert selected==[{'schema':'etl','name':sequence,'native_type':'bigint','start_value':'17','increment':'5'}]
            result.update(status='PASS',restricted_user_sequence_catalog_visible=True,native_parameters_exact=True,server_version=c.server_version)
    finally:
        with clients(admin=True,database=state['database']) as owner:
            for kind,name in reversed(created):execute(owner,f'DROP {kind} etl.[{name}]')
            owner.connection.commit()
        result['owned_fixture_cleanup']='PASS'
        (ROOT/'tests/v052/mssql-metadata-extras-results.json').write_text(json.dumps(result,indent=2)+'\n')
    print('PASS SQL Server actual sequence metadata / restricted user / owned cleanup')


if __name__=='__main__':
    try:main()
    except Exception as error:
        import traceback
        state,_=load();(Path(state['private_dir'])/'metadata-extras-error.txt').write_text(traceback.format_exc())
        print('MSSQL_METADATA_EXTRAS_FAILED '+type(error).__name__);raise SystemExit(1)
