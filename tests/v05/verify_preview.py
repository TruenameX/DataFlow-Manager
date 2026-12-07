"""Read only the marked synthetic preview TargetDB; never arbitrary user data."""
import json
from pathlib import Path
import re
from live_support import Stand,ROOT,require


def main():
    reference=json.loads((ROOT/'tests/v05/preview-reference.json').read_text());stand=Stand(18)
    path=ROOT/reference['registry']
    require(path.is_relative_to(stand.private) and not path.is_symlink(),'PREVIEW_REGISTRY')
    preview=json.loads(path.read_text())
    require(reference['stand_run']==stand.state['run_id']==preview['stand_run'] and preview['purpose']=='v05_synthetic_preview' and preview['active'] is True,'PREVIEW_NOT_RUNNING')
    database=preview['database'];require(re.fullmatch(r'e05_db_[a-f0-9]{16}',database),'PREVIEW_DATABASE_IDENTITY')
    require(re.fullmatch(r'DFM v05 synthetic preview [a-f0-9]{32}',preview['marker']),'PREVIEW_MARKER')
    with stand.connect(stand.database) as admin:
        row=admin.execute("SELECT shobj_description(oid,'pg_database'),pg_get_userbyid(datdba) FROM pg_database WHERE datname=%s",(database,)).fetchone()
        require(row==(preview['marker'],stand.admin),'SYNTHETIC_DATABASE_ATTESTATION')
    with stand.connect(database) as conn:
        conn.execute('BEGIN READ ONLY');rows=conn.execute('SELECT category,total,n FROM etl.result ORDER BY category LIMIT 3').fetchall();conn.execute('ROLLBACK')
    if not rows:print('Target is empty. Grant the destination, prepare the saved version and explicitly start ETL.');return
    require(rows==[('x',16,4),('y',12,2)],'SYNTHETIC_RESULT_MISMATCH')
    print('PASS actual synthetic TargetDB rows: (x,16,4), (y,12,2)')


if __name__=='__main__':
    try:main()
    except Exception as error:print('PREVIEW_VERIFY_FAILED '+(str(error) if isinstance(error,RuntimeError) else type(error).__name__));raise SystemExit(1)
