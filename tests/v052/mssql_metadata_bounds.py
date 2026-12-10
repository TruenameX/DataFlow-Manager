"""Real server-side metadata definition bounds; own synthetic UUID objects."""
import json
from pathlib import Path
from uuid import uuid4
from mssql_live import clients,execute
from mssql_stand import ROOT,load
from dataflow_manager.connectors.metadata import relational_object

def main():
    state,_=load();suffix=uuid4().hex[:12];table='bounds_'+suffix;view='bounds_view_'+suffix
    # Explicit synthetic object definitions, never a user-record sample.
    body='x'*40000
    with clients(admin=True,database=state['database']) as owner:
        execute(owner,'CREATE TABLE etl.['+table+'](id int PRIMARY KEY,payload nvarchar(max) DEFAULT(N\''+body+'\'),'+
            'derived AS (CONVERT(nvarchar(max),N\''+body+'\')),'+
            'CONSTRAINT [check_'+suffix+'] CHECK(N\''+body+'\'<>N\'\'))')
        execute(owner,'CREATE VIEW etl.['+view+'] AS SELECT id FROM etl.['+table+'] /*'+body+'*/')
        owner.connection.commit()
    try:
        with clients(admin=True,database=state['database']) as owner:
            raw_sizes=owner._rows('''SELECT DATALENGTH(OBJECT_DEFINITION(OBJECT_ID(%s))) AS view_bytes,
                (SELECT MAX(DATALENGTH(definition)) FROM sys.default_constraints WHERE parent_object_id=OBJECT_ID(%s)) AS default_bytes,
                (SELECT MAX(DATALENGTH(definition)) FROM sys.computed_columns WHERE object_id=OBJECT_ID(%s)) AS computed_bytes,
                (SELECT MAX(DATALENGTH(definition)) FROM sys.check_constraints WHERE parent_object_id=OBJECT_ID(%s)) AS check_bytes''',
                ('etl.'+view,'etl.'+table,'etl.'+table,'etl.'+table))[0]
            assert all(value>65536 for value in raw_sizes.values())
        with clients() as c:
            table_metadata=c.metadata({'schema':'etl','name':table});view_metadata=c.metadata({'schema':'etl','name':view})
            assert view_metadata['native_metadata']['definition'] is None
            assert view_metadata['native_metadata']['definition_limited'] is True
            columns={column['name']:column for column in table_metadata['columns']}
            assert columns['payload']['has_default'] is True
            assert columns['payload']['default_definition'] is None and columns['payload']['default_definition_limited'] is True
            assert columns['derived']['generated']=='stored'
            assert columns['derived']['computed_definition'] is None and columns['derived']['computed_definition_limited'] is True
            assert table_metadata['checks'][0]['definition'] is None and table_metadata['checks'][0]['definition_limited'] is True
            saved=relational_object(uuid4(),table_metadata)
            details={column['name']:column for column in saved['native_metadata']['column_details']}
            assert details['payload']['default_definition_limited'] is True and details['derived']['computed_definition_limited'] is True
        result={'status':'PASS','server_version':state['server_version'],'definition_cap_bytes':65536,
            'metadata_payload_cap_bytes':4*1024**2,'fetch_rows':1,'actual_definition_sizes':raw_sizes,
            'object_definition_limited':True,'default_presence_preserved':True,'computed_presence_preserved':True,
            'check_presence_preserved':True,'explicit_limit_flags_survive_normalization':True,
            'synthetic_only':True,'protected_resources_touched':False,'cleanup':'exact owned view/table dropped'}
    finally:
        with clients(admin=True,database=state['database']) as owner:
            execute(owner,'DROP VIEW etl.['+view+']');execute(owner,'DROP TABLE etl.['+table+']');owner.connection.commit()
    (ROOT/'tests/v052/mssql-metadata-bounds-results.json').write_text(json.dumps(result,indent=2)+'\n')
    print('PASS SQLServer actual oversized metadata omitted with explicit flags; bounded stream; exact cleanup')

if __name__=='__main__':
    try:main()
    except Exception as error:
        import traceback
        state,_=load();(Path(state['private_dir'])/'metadata-bounds-error.txt').write_text(traceback.format_exc())
        print('MSSQL_METADATA_BOUNDS_FAILED '+type(error).__name__);raise SystemExit(1)
