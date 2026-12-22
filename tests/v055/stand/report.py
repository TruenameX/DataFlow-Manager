"""Export only synthetic outcomes; omit local socket metadata, member records and private paths."""
from pathlib import Path
import json
import hashlib

HERE=Path(__file__).resolve().parent
def read(file):
    return json.loads(file.read_bytes())

def collect():
    sessions={}
    for folder in sorted(HERE.glob('operation-*'),key=lambda f:f.stat().st_ctime_ns):
        if not (folder/'cleanup').exists():continue
        row={k:read(folder/k) for k in ('cleanup','workspace_removed','hdfs_removed','relay_closed',
            'denied_legacy','legacy','denied_publish','publish','independent_hdfs','compare',
            'added','added_target','modified','modified_target','combined','combined_target',
            'added_plan','modified_plan','combined_plan','explicit_catalog','bad_schema','drift_after_ready','drift','negative_targets_unchanged') if (folder/k).exists()}
        if (folder/'pins').exists():
            hashes=read(folder/'pins')
            row['sources']=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()
            row['changed_after_start']=[k for k,h in hashes.items() if hashlib.sha256((HERE.parents[2]/k).read_bytes()).hexdigest()!=h]
        row['pg_network_removed']=(folder/'removed').exists()
        row["suite"] = "COMPLETE" if row.get('negative_targets_unchanged') and row.get('relay_closed') else "INCOMPLETE"
        intent=read(folder/'intent')
        row['images']={k:intent[k] for k in ('hdfs','gateway','image')}
        row['remaining_wall_seconds_at_cleanup']=int(intent['wall']-(folder/'cleanup').stat().st_mtime)
        assert row['workspace_removed'] and row['hdfs_removed'] and row['pg_network_removed']
        assert row['cleanup']['remaining']==0
        if row["suite"]=="COMPLETE":
            assert row['relay_closed'] and row['drift_after_ready']
            assert row['denied_legacy'] and row['denied_publish']
            assert row['independent_hdfs']==dict(manifest='published',rows=[[1,'one'],[2,'two']])
            assert row['compare']==dict(ADDED=1,MODIFIED=2,UNCHANGED=1)
            for name in ('legacy','publish','added','modified','combined','bad_schema','drift'):
                run=row[name]
                denied=name in ('bad_schema','drift')
                target='NOT_STARTED' if denied else 'PUBLISHED' if name=='publish' else 'COMMITTED'
                assert run['cleanup'] and run['targets']==[target]
                assert run['state']==('FAILED' if denied else 'SUCCEEDED')
            paths=['src/year=2026/month=0'+str(n)+'/data.parquet' for n in (1,2,3)]
            modified=[paths[1],'src/year=2026/month=02/extra.parquet']
            assert sorted(row['legacy']['reads'])==paths[:2]
            assert row['added']['reads']==paths[2:]
            assert sorted(row['modified']['reads'])==modified
            assert sorted(row['combined']['reads'])==modified+paths[2:]
            assert row['drift']['reads']==[]
            for name,ids in [('added',[1,2,3]),('modified',[1,2,2,3,4]),('combined',[1,2,2,2,3,3,4,4])]:
                # One copy of month 03 was appended in each of two runs.
                assert row[name+'_target']==[[i,'row'+str(i)] for i in ids]
        row['extended_suite']='NOT VERIFIED'
        if 'explicit_catalog' in row:
            assert row['explicit_catalog']==dict(groups=2,selected=1,opens=0)
            for name,count,groups in [('added',1,1),('modified',2,1),('combined',3,2)]:
                plan=row[name+'_plan']
                assert (plan['files'],plan['partitions'],plan['bytes'])==(count,groups,count*696)
                assert plan['parent_snapshot_id']==row['combined_plan']['parent_snapshot_id']
                assert plan['snapshot_id']!=plan['parent_snapshot_id']
            if row['suite']=='COMPLETE' and not row['changed_after_start']:
                row['extended_suite']='PASS'
        sessions[folder.name]=row
    (HERE.parent/'live-results.json').write_text(json.dumps(sessions,indent=2)+'\n')
    print(len(sessions),'cleaned sessions')
if __name__=='__main__':collect()
