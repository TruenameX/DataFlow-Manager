"""Read only the new synthetic run ids on the attested ST05 service DB."""
if not __debug__:
    raise RuntimeError('Assertions required for ST05')
import sys, json, os, traceback, hashlib, re
from pathlib import Path
from uuid import UUID

dest=Path(__file__).resolve().parent
manifest=json.loads((dest/'CANDIDATE_MANIFEST.json').read_text())
b=Path('/private/tmp/dfm-st05-fa11ceb01bc8')
assert __debug__ and json.loads((b/'.owner').read_text())==[os.getuid(),b.stat().st_dev,b.stat().st_ino,manifest['initial']['candidate'][:12]]
h=b/'tests/v054'
sys.path.insert(0,str(h))
from postgres import Stand,docker
from dataflow_manager.execution.repository import grant_identity

def load(path):
    return json.loads(path.read_bytes())

def main():
    stand=Stand('4d678680371f')
    cid=stand.state['container']
    reg=load(b/'registry.json')['items'][cid]
    assert reg['role']=='pg-main' and reg['uid']=='4d678680371f' and not reg['removed']
    assert reg['port']==stand.port==51808 and docker('inspect','--format','{{index .Config.Labels "dfm.st05"}}',cid)=='fa11ceb01bc8'
    report=dict(candidate=manifest['candidate'],command='.venv/bin/python -IB tests/v054/st05/history.py',
                service=reg['uid'],protocols={},runs={},initial_attempts={})
    names={l.split('|')[1].strip():l.split('|')[2].strip() for l in (dest.parent/'REPORT.md').read_text().splitlines() if l.startswith('| ') and '→' in l}
    for stem in ['live-sftp-hdfs-s3','gp-storage-results','oracle-storage-results','vertica-storage-results','star-results','sql-storage-results','mssql-storage-results']:
        name=stem+'.json'
        data=load(h/name)
        report['protocols'][name]=data
        db=data.get('service_db','dfm054')
        if 'results' not in data:
            log='mssql_storage.log' if stem.startswith('mssql') else 'sql_storage.log'
            db=(b/log).read_text().splitlines()[0].split()[1]
        assert re.fullmatch('dfm054|(?:st05|preview)_[0-9a-f]{16}',db)
        with stand.connect(db) as conn:
            conn.execute('SET default_transaction_read_only=on')
            assert conn.execute('SELECT version_num FROM alembic_version').fetchone()==('0010_storage',)
            for n,check in data.get('results',data).items():
                assert check['exact'] and check['status']=='PASS'
                rid=UUID(check.get('execution_id') or data['executions'][n]['id'])
                state,err,clean,version,definition,started,finished,events=conn.execute("""
                SELECT r.state,r.error_code,r.cleanup_confirmed,v.number,v.definition,
                 r.started_at IS NOT NULL,r.finished_at IS NOT NULL,
                 (SELECT count(*) FROM execution_events WHERE run_id=r.id)
                FROM execution_runs r JOIN pipeline_versions v ON v.id=r.pipeline_version_id AND r.version_number=v.number
                JOIN pipelines p ON p.id=v.pipeline_id AND p.id=r.pipeline_id
                WHERE r.id=%s AND r.worker_pid IS NULL""",(rid,)).fetchone()
                snapshots=grants=0
                for node in definition['nodes']:
                    if node['type'] not in ('Source','Target'):continue
                    binding=node['config']['binding']
                    assert conn.execute('SELECT count(*) FROM metadata_snapshots WHERE id=%s AND source_id=%s',(binding['snapshot_id'],binding['source_id'])).fetchone()==(1,)
                    snapshots+=1
                    if node['type']=='Target':
                        modes,=conn.execute('SELECT modes FROM execution_target_grants WHERE source_id=%s AND schema_name=%s AND object_name=%s',(binding['source_id'],*grant_identity(binding))).fetchone()
                        assert node['config']['mode'] in modes
                        grants+=1
                outcome=conn.execute('SELECT state,rows_transferred,rows_committed,error_code FROM execution_target_outcomes WHERE run_id=%s',(rid,)).fetchall()
                # Execution domain counts native ClickHouse ACK separately from SQL commit.
                expected='ACKNOWLEDGED' if n=='5' else 'COMMITTED' if n in ('1','3','7','9','12') else 'PUBLISHED'
                good=state=='SUCCEEDED' and err is None and clean and started and finished and events and snapshots>=2 and grants==len(outcome)==1 and outcome[0][0]==expected and outcome[0][1]==check['rows'] and outcome[0][3] is None
                assert n not in report['runs']
                report['runs'][n]=dict(scenario=names[n],protocol=name,id=str(rid),version=version,snapshots=snapshots,grants=grants,history_events=events,state=state,code=err,cleanup=clean,started=started,finished=finished,target=outcome,status='PASS' if good else 'FAIL')
                print(n,state,err,clean,outcome[0][:3])
    assert set(report['runs'])=={str(i) for i in range(1,19)}
    report['initial_attempts']={'candidate':manifest['initial']['candidate'],'flow7':'FAILED cleanup_failed before publication. Separate new fixture succeeded. Direct causal link to ps race not proven.', 'completed_before_fix':{p.name:load(p) for p in (b/'before').glob('*.json') if p.name in report['protocols']}}
    report['scope']='Original independent destination checks, synthetic values and format-specific type handling. No exhaustive audit of external systems beyond owned targets.'
    (dest/'ETL_RESULTS.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')

try:main()
except Exception as e:
    print(type(e).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(e.__traceback__)])
    sys.exit(1)
