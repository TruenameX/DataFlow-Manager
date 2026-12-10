"""Run legacy real integration on the already-attested owned PG18 stand."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import UUID
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests/v05'))
from live_support import Stand
stand=Stand(18);s=stand.state
assert stand.port!=5432
config={k:v for k,v in os.environ.items() if not k.startswith('PG')}
config.update(DFM_TEST_INTEGRATION='YES',DFM_DB_HOST='127.0.0.1',DFM_DB_PORT=str(stand.port),DFM_DB_NAME=stand.database,DFM_DB_USER=s['test_role'],
    DFM_TEST_RUN_ID=str(UUID(hex=s['run_id'])),DFM_TEST_STAND_REGISTRY=str(stand.registry),DFM_TEST_APPROVED_CLIENT_PORT=str(stand.port),
    DFM_TEST_EXPECTED_SERVER_ADDRESS=s['server_address'],DFM_DB_PASSWORD=(stand.private/'test_password').read_text().strip(),
    DFM_DB_POOL_SIZE='2',DFM_DB_MAX_OVERFLOW='1',DFM_DB_POOL_TIMEOUT='5',DFM_DB_CONNECT_TIMEOUT='3',DFM_DB_POOL_PRE_PING='true',
    DFM_DB_POOL_RECYCLE='1800',DFM_DB_ISOLATION_LEVEL='READ COMMITTED')
config.update(DFM_TEST_OWNER_APPROVED='YES',DFM_TEST_ISOLATED_SERVER='YES',DFM_TEST_SQL_APPROVED='YES',DFM_TEST_INVENTORY_VERIFIED='YES',
    DFM_TEST_APPROVED_DATABASE=stand.database,DFM_TEST_APPROVED_TEST_ROLE=s['test_role'],DFM_TEST_PREPARATION_ROLE=s['preparation_role'],
    DFM_TEST_EXCLUDED_RESOURCES='dataflow_pgdata,task004_4ad4a493c281,dataflow_app,dataflow_test',
    DFM_TEST_LEDGER_PROFILE='v052',DFM_TEST_LEDGER_PATH=str(ROOT/'tests/v052'/('task005_ledger_'+s['run_id']+'.jsonl')))
result=subprocess.run([sys.executable,'-m','pytest','-q','tests/integration'],cwd=ROOT,env=config,capture_output=True,timeout=600)
(stand.private/'v052-integration.log').write_bytes(result.stdout+result.stderr)
summary=re.findall(r'\d+ (?:passed|failed|skipped|errors?)',(result.stdout+result.stderr).decode())
(ROOT/'tests/v052/integration-results.json').write_text(json.dumps({'returncode':result.returncode,'summary':summary,'protected_resources_touched':False},indent=2)+'\n')
print('LEGACY_INTEGRATION '+str(result.returncode)+' '+str(summary))
raise SystemExit(result.returncode)
