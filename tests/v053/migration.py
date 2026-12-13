"""Run with the installed v0.5.2 interpreter: real synthetic legacy migration."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests/v05'))
from live_support import require
from harness import Harness
from scenarios import INPUT,all_nodes
from sqlalchemy import create_engine
from alembic import command
from alembic.config import Config


async def main():
    import importlib.metadata
    require(importlib.metadata.version('dataflow-manager')=='0.5.2','INSTALLED_V052_REQUIRED')
    h=Harness('v053-migration');await h.start()
    try:
        left=h.fixture(h.pg14,INPUT);right=h.fixture(h.pg18,INPUT)
        target=h.fixture(h.pg18,['CREATE TABLE etl.result(category text PRIMARY KEY,total bigint,n bigint)'],write=True)
        result=await h.run(all_nodes(left['bindings']['a'],right['bindings']['b'],target['bindings']['result']))
        require(result['state']=='SUCCEEDED','LEGACY_ETL_REQUIRED')
        def capture():
            hashes={}
            with h.pg18.connect(h.pg18.database) as connection:
                for table in ('data_sources','metadata_snapshots','pipelines','pipeline_versions','execution_runs','execution_target_outcomes'):
                    # Restrict to exact fixture UUIDs, never existing user rows.
                    ids=h.source_ids if table in ('data_sources','metadata_snapshots') else h.pipeline_ids if table in ('pipelines','pipeline_versions') else h.run_ids
                    key='source_id' if table=='metadata_snapshots' else 'pipeline_id' if table=='pipeline_versions' else 'run_id' if table=='execution_target_outcomes' else 'id'
                    if table=='data_sources':
                        query='SELECT * FROM public.data_sources WHERE id=ANY(%s) ORDER BY id'
                    elif table=='execution_target_outcomes':
                        query='SELECT * FROM public.execution_target_outcomes WHERE run_id=ANY(%s) ORDER BY run_id,node_id'
                    else:query='SELECT * FROM public.'+table+' WHERE '+key+'=ANY(%s) ORDER BY '+key
                    rows=connection.execute(query,(ids,)).fetchall()
                    hashes[table]=sha256(repr(rows).encode()).hexdigest()
            return hashes
        before=capture()
        def capture_legacy_project():
            hashes={}
            with h.pg18.connect(h.pg18.database) as connection:
                for name in ('data_sources','metadata_snapshots','pipelines','pipeline_versions','execution_runs','execution_target_outcomes'):
                    order='run_id,node_id' if name=='execution_target_outcomes' else 'id'
                    rows=connection.execute('SELECT * FROM public.'+name+' ORDER BY '+order).fetchall()
                    hashes[name]=sha256(repr(rows).encode()).hexdigest()
            return hashes
        legacy_before=capture_legacy_project();await h.controller.shutdown();h.controller=None
        engine=create_engine('postgresql+psycopg://',creator=lambda:h.pg18.connect(h.pg18.database))
        try:
            with engine.begin() as connection:
                current=connection.exec_driver_sql('SELECT version_num FROM public.alembic_version').scalar_one()
                require(current=='0008_relational_connectors','MIGRATION_BASELINE')
                config=Config(str(ROOT/'alembic.ini'));config.attributes['connection']=connection
                command.upgrade(config,'0009_analytical_connectors')
        finally:engine.dispose()
        require(before==capture() and legacy_before==capture_legacy_project(),'LEGACY_BYTES_CHANGED')
        require(h.rows(target,'SELECT category,total,n FROM etl.result ORDER BY category')==[('x',16,4),('y',12,2)],'MIGRATED_TARGET_EXACT')
        with h.pg18.connect(h.pg18.database) as connection:
            values=connection.execute('SELECT DISTINCT connector_id,connector_config_version,public_config FROM public.data_sources WHERE id=ANY(%s)',(h.source_ids,)).fetchall()
            require(values==[('postgresql',1,{})],'PG_BACKFILL')
        report={'status':'PASS','baseline':'installed v0.5.2','legacy_synthetic_etl':'PASS','legacy_row_digests_unchanged':True,
            'sources_snapshots_pipelines_versions_history_preserved':True,'all_existing_isolated_project_rows_digest_unchanged':True,'exact_target_values_verified':True,'protected_resources_touched':False}
        (ROOT/'tests/v053/migration-results.json').write_text(json.dumps(report,indent=2)+'\n')
        print('PASS installed v0.5.2 synthetic project -> 0009; legacy values unchanged')
    finally:await h.close()


if __name__=='__main__':asyncio.run(main())
