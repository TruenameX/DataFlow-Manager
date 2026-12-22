"""Publish only the allowlisted synthetic assertions from this suite's private journals."""
import hashlib
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]


def read(path):
    return json.loads(path.read_bytes())


def changed(pins):
    return [k for k,h in pins.items() if not (ROOT/k).is_file() or hashlib.sha256((ROOT/k).read_bytes()).hexdigest()!=h]


def publish():
    result={}
    for folder in sorted(HERE.glob('operation-*')):
        row={key:read(folder/key) for key in ('cleanup','workspace_removed','relay_closed','catalog',
            'evolution','browser','denied_current','denied_publish','current','current_target',
            'historical','historical_target','repeat','repeat_target','middle','middle_target',
            'publish','file_target','deletes_denied','drift_after_ready','drift','missing',
            'negative_targets_unchanged') if (folder/key).exists()}
        row['removed']=(folder/'removed').exists()
        row['changed_inputs']=changed(read(folder/'pins'))
        assert row['removed'] and row['workspace_removed'] and row['cleanup']['remaining']==0
        row['status']='INCOMPLETE'
        if row.get('negative_targets_unchanged'):
            row['status']='EARLIER PASS'
            assert row['relay_closed'] and row['denied_current'] and row['denied_publish']
            assert row['deletes_denied'] and row['drift_after_ready']
            for name in ('current','historical','repeat','middle','publish','drift','missing'):
                run=row[name]
                negative=name in ('drift','missing')
                assert run['state']==('FAILED' if negative else 'SUCCEEDED')
                assert run['targets']==['NOT_STARTED' if negative else 'PUBLISHED' if name=='publish' else 'COMMITTED']
                assert run['cleanup']
                if negative: assert run['reads']==[]
            if row['middle'].get('filter') and not row['changed_inputs']:
                assert row['historical']['pipeline']==row['repeat']['pipeline']
                assert row['historical']['version']==row['repeat']['version']==1
                assert len(row['browser'])==6 and all(not b['overlaps'] and b['keyboard']==b['preview']=='PASS' for b in row['browser'])
                assert row['middle_target']==[[i,{1:'one',2:'two',3:'three',4:'four'}[i]] for i in [1,1,2,2,2,3,4]]
                assert row['file_target']==[dict(id=1,name='one'),dict(id=2,name='two')]
                assert row['historical']['reads']==row['repeat']['reads']==row['publish']['reads']
                assert sorted(row['middle']['reads']) in row['catalog']['expected'].values()
                assert row['catalog']['metadata_opens']==0
                row['status']='PASS'
        result[folder.name]=row
    assert any(v['status']=='PASS' for v in result.values())
    (HERE/'live-results.json').write_text(json.dumps(result,indent=2)+'\n')
    for folder in (HERE/'integration').iterdir():
        record=read(folder/'result.json')
        assert record['remaining']==0 and record['cleanup']=='PASS'
        pins=read(folder/'inputs')
        if not changed(pins):
            record.update(inputs=pins,revision='0010_storage',profile='PostgreSQL 18.6')
            (HERE/'integration-results.json').write_text(json.dumps(record,indent=2)+'\n')


if __name__=='__main__':publish()
