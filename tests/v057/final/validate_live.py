"""Reconcile only this iteration's synthetic SQL, file and HDFS results."""
from pathlib import Path
import hashlib
import json

here = Path(__file__).resolve().parent
tests = here.parents[1]
for version in ('v056','v055'):
    dest = here/(version+'.json')
    result = json.loads(dest.read_bytes())
    folder = tests/version
    ice = version=='v056'
    if not ice:
        folder = folder/'stand'
    key = result['operation']
    assert len(key)==32 and bytes.fromhex(key).hex()==key
    journal = folder/('operation-'+key)
    row = result['evidence']
    assert result['code']==0 and row['workspace_removed'] and row['cleanup']['remaining']==0
    assert (journal/'removed').is_file() and row['negative_targets_unchanged']
    pins = json.loads((journal/'pins').read_bytes())
    assert all(hashlib.sha256((tests.parent/k).read_bytes()).hexdigest()==v for k,v in pins.items())
    runs = 'current historical repeat middle publish drift missing' if ice else 'legacy publish added modified combined bad_schema drift'
    fields = 'relay_closed denied_publish current_target historical_target repeat_target middle_target' if ice else 'relay_closed denied_publish hdfs_removed denied_legacy added_target modified_target combined_target added_plan modified_plan combined_plan'
    for name in (runs+' '+fields).split():
        row[name] = json.loads((journal/name).read_bytes())
    assert row['relay_closed'] and row['denied_publish'] and row['drift_after_ready']
    for name in runs.split():
        failed = name in ('drift','missing','bad_schema')
        run = row[name]
        assert run['state']==('FAILED' if failed else 'SUCCEEDED')
        assert run['targets']==['NOT_STARTED' if failed else 'PUBLISHED' if name=='publish' else 'COMMITTED']
        assert run['cleanup']
    assert not row['drift']['reads']
    if ice:
        assert row['deletes_denied'] and row['denied_current']
        assert row['historical']['reads']==row['repeat']['reads']==row['publish']['reads']
        assert row['historical']['pipeline']==row['repeat']['pipeline']
        assert len(row['browser'])==6 and all(not b['overlaps'] and b['keyboard']==b['preview']=='PASS' for b in row['browser'])
        assert row['middle_target']==[[i,['','one','two','three','four'][i]] for i in [1,1,2,2,2,3,4]]
        assert row['file_target']==[dict(id=1,name='one'),dict(id=2,name='two')]
    else:
        assert row['hdfs_removed'] and row['denied_legacy']
        assert row['independent_hdfs']==dict(manifest='published',rows=[[1,'one'],[2,'two']])
        assert row['compare']==dict(ADDED=1,MODIFIED=2,UNCHANGED=1)
        assert row['explicit_catalog']==dict(groups=2,selected=1,opens=0)
        for name,ids in [('added',[1,2,3]),('modified',[1,2,2,3,4]),('combined',[1,2,2,2,3,3,4,4])]:
            assert row[name+'_target']==[[i,'row'+str(i)] for i in ids]
        assert sorted(row['combined']['reads'])==sorted(row['modified']['reads']+row['added']['reads'])
    result.update(validated=True,pins_verified=len(pins))
    dest.write_text(json.dumps(result,indent=2)+'\n')
    print(version,'verified')
