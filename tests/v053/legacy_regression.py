"""Re-run previous real contracts with new evidence paths; accepted evidence untouched."""
import argparse,asyncio,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('script',choices=['scenarios','mysql_live','oracle_live','mssql_live','mssql_types_live','pg_regression','storage_live','storage_cross']);args,extra=p.parse_known_args()
profile='v05' if args.script=='scenarios' else 'v051' if args.script.startswith('storage_') else 'v052'
name={'storage_live':'live_adapters','storage_cross':'cross_platform'}.get(args.script,args.script)
path=ROOT/'tests'/profile/(name+'.py')
sys.path[:0]=[str(ROOT/'tests'/profile),str(ROOT/'tests/v05')]
# v053 fixture history remains separate even for reused engine scenarios.
import importlib.util
spec=importlib.util.spec_from_file_location('v053_harness',ROOT/'tests/v053/harness.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
sys.modules['harness']=module
source=path.read_text().replace("ROOT/'tests/v052/","ROOT/'tests/v053/").replace("ROOT/'tests/v051/","ROOT/'tests/v053/")
source=source.replace('from live_support import Harness,require','from harness import Harness\nfrom live_support import require').replace('tests/v053/cross-platform-results.json','tests/v053/legacy-storage-cross-results.json')
sys.argv=[str(path),*extra]
namespace={'__file__':str(path),'__name__':'__main__'}
if args.script=='oracle_live':
    import oracle_stand, time
    from uuid import uuid4
    state,_=oracle_stand.load()
    assert state['run_id']=='9ac5887241804ae2b15bd54f82c87553'
    for attempt in range(60):
        try:
            oracle_stand.sql(state,"alter system set local_listener='(ADDRESS=(PROTOCOL=IPC)(KEY=EXTPROC1))' scope=memory;\nalter system register;")
            break
        except RuntimeError:time.sleep(2)
    else:raise RuntimeError('listener unavailable')
    table='Quoted '+uuid4().hex[:16]
    owner=state['username']
    ddl=next(line for line in source.splitlines() if line.startswith('create table') and 'Quoted Data' in line)
    ddl=ddl.format(username=owner).replace('Quoted Data',table).replace('PK Quoted','PK '+table).replace('Nonnegative','Check '+table)
    prefix='alter session set container=FREEPDB1;\n'
    oracle_stand.sql(state,prefix+ddl)
    try:
        source=source.replace("dataset={'name':'Quoted Data'}", "dataset={'name':"+repr(table)+"}")
        exec(compile(source,str(path),'exec'),namespace)
    finally:
        oracle_stand.sql(state,prefix+f'drop table "{owner}"."{table}" purge;')
else:
    exec(compile(source,str(path),'exec'),namespace)
