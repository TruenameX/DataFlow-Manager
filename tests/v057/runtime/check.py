"""Read-only reconciliation of recorded operation IDs against the private Docker endpoint."""
import hashlib
import json
from stand import Stand, here, root, docker, check, jar, jarhash
from proof import verify

def summary():
    check(hashlib.sha256(jar.read_bytes()).hexdigest()==jarhash,'jar')
    runs=[]
    for path in sorted(here.glob('????????????????????????????????.json')):
        record=json.loads(path.read_bytes())
        stand=Stand(path.stem)
        check(record['operation']==stand.key and record['cleanup'] is True,'pending')
        for cmd in [('ps','-aq'),('network','ls','-q'),('volume','ls','-q')]:
            check(not docker(*cmd,'--filter','label='+stand.label),'remaining')
        check(not (here/('tmp-'+stand.key)).exists() and not (here/('tmp-'+stand.key+'.dmg')).exists(),'workspace')
        row=dict(operation=stand.key,resources_remaining=0)
        if record.get('disk_sample'):
            sample=record['disk_sample']
            capacity,used=map(sum,zip(*sample['kib'].values()))
            check(capacity==sample['capacity_kib']==980*1024 and used==sample['used_kib']<=capacity,'aggregate')
            check(sample['registry_bytes']>0 and record['local_enospc'],'registry')
            row.update(disk_kib=used)
        if record.get('no_publication'):
            check(not record['actual'] and not record['remote'].get('claimed'),'publication')
            if record.get('interrupt_at_shuffle'):
                check(record['before_stop']=='RECOVERY_REQUIRED' and record['stopped']
                      and int(record['shuffle_event'].split()[6])>0 and record['after_stop']['state']=='CANCELLED'
                      and record['after_stop']['application_id']==record['active_app']
                      and record['after_stop']['cleanup']=='CONFIRMED','unverified cancellation')
                if record['scenario']=='ui-cancel':check(record['browser']==['cancel-requested'],'UI')
                if record['scenario']=='timeout':
                    check(record['reason']=='timeout' and 'disconnected' not in record,'online timeout')
                if record['scenario']=='offline':
                    check(record['disconnected']<record['execute_until'] and record['reason']=='timeout','timeout')
                if record['scenario']=='crash':
                    check(record['controller_exit']==-9 and record['recovered_id']==record['active_app'],'restart')
            if record.get('lost_at'):check(record['stale_denied'],'fencing')
            row.update(negative=record['scenario'],rows_checked=0)
        if record.get('legacy_compatible'):
            expected=[[i,16 if i<7 else 9] for i in range(8)]
            check(record['auto']==expected and record['postgres']==sorted(expected*2) and 'gw' not in record,'compat')
            row.update(local=True)
        if record.get('controller_target') or record.get('no_replay'):
            expected=[[8,0],[16,8]] if record['route']=='file' else [[i,16 if i<7 else 9] for i in range(8)]
            if record.get('scenario')=='empty':expected=[]
            if record.get('scenario')=='unicode':expected=[list(item) for item in enumerate(['Ё雪🌍','é','é',None]*8)]
            if record.get('spill_test'):expected=[[-2147483648,2304]]+[[i,1] for i in range(48,56)]
            check(record['actual']==expected,'SQL')
            remote=record['remote']
            check(remote['export_authorized'] and remote['operation']==record['run'] and
                  remote['fingerprint']==record['fp'] and remote['verified']==remote['claimed'],'export')
            check(remote['application_id']==record['stats']['application_id'],'same application')
            if record.get('no_replay'):
                check(record['controller_state']==record['after_restart']=='IN_DOUBT' and
                      record['reconciled']=='SUCCEEDED','reconciliation')
            if record.get('duckdb'):
                check(record['after_local']==sorted(expected*2),'local parity')
            row.update(controller=record['controller_state'],rows_checked=len(expected),remote_cleanup=remote['cleanup'])
        if record.get('drift_verified') or record.get('denial_verified'):
            check(record['actual']==[] and record['controller_state'] in ('FAILED','CANCELLED'),'early effects')
            row.update(denied=record.get('before_permission','drift'),rows_checked=0)
        if record.get('before_permission')=='browser':
            check(record['browser']==['export-refused','cancelled'] and record['denial_verified'],'browser denial')
        if record.get('fault')=='active' and record.get('no_target_effect'):
            observed=record['after_gateway_restart']
            check(record['previous_gateway']!=record['gw']['id'] and
                  observed['application_id']==record['before_fault']['application_id'] and
                  observed['state']=='UNKNOWN' and record['after_fault']['state']=='CANCELLED','active recovery')
            row.update(replacement=True)
        if record.get('delivery_preserved'):
            check(record['previous_gateway']!=record['gw']['id'] and record['target_after_replacement']
                  and record['reclaim_after_replacement']==409,'replacement')
            row.update(replacement=True)
        if 'browser-complete' in record.get('browser',[]):
            check(record['browser']==['history '+theme+' '+scale for theme in ('light','dark')
                  for scale in ('100','125','150')]+['browser-complete'],'history')
            row.update(browser_history=6)
        if 'stats' in record:
            row.update(verify(record))
        if record.get('independent_target'):
            check(record['actual']==[[i,16 if i<7 else 9] for i in range(8)],'target')
            check(record['VERIFIED']==record['DELIVERY_CLAIMED'],'claim')
            if 'pg_scans' in record:
                if record['route']=='parquet':
                    check(record['pg_scans']==0 and len(record['parquet_opened'])>=2 and record['dropped_ack_recovered'],'files')
                else:check(record['pg_input_rows']==62 and record['pg_scans']==2,'source')
                check(record['claim_http']==409 and record['second_claim_rejected'],'replay')
            row.update(target=record['writer'],route=record['route'],rows_checked=8)
        if record.get('fault'):
            check(record['no_target_effect'] and record['actual']==[] and record['stopped'],'fault')
            check(record['before_fault']['application_id']==record['after_fault']['application_id'],'application')
            row.update(fault=record['fault'],rows_checked=0)
        runs.append(row)
    inputs={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
        for p in list(here.glob('*.py'))+list(here.glob('*.mjs'))+[here.parent/'test_isolation.py',here.parent/'test_final.py',here.parent/'cycle/linux.py']}
    return dict(operations=runs,jar=jarhash,inputs=inputs)

if __name__=='__main__':
    data=summary()
    (here.parent/'closure'/'verification.json').write_text(json.dumps(data,indent=2))
    print(len(data['operations']),'operations checked')
