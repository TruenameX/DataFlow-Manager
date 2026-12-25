"""Cross-check trusted listener output, input receipts and worker workdirs."""
from collections import Counter
import json
from pathlib import Path

def verify(data):
    lines=[line.split() for line in data['events'].splitlines()]
    app=lines[0][1]
    stats=data['stats']
    if app!=stats['application_id'] or int(stats['executors'])!=2:raise ValueError('application')
    tasks={tuple(line[1:5]) for line in lines if line[0]=='TASK'}
    if len(tasks)!=int(stats['tasks']):raise ValueError('tasks')
    counts=Counter()
    amounts=Counter()
    blocks=set()
    for line in data['reads'].splitlines():
        stage,attempt,tid,eid,source,num,rows,size,sha=line.split()
        if (stage,attempt,tid,eid) not in tasks or (source,num) in blocks:raise ValueError('block')
        blocks.add((source,num))
        counts[stage,attempt,eid]+=int(rows)
        amounts[eid]+=int(size)
    if 'input_rows' in stats:
        if sum(counts.values())!=int(stats['input_rows']) or sum(amounts.values())!=int(stats['input_bytes']):
            raise ValueError('totals')
        ids={data[role]['executor'] for role in ['w1','w2']}
        if ids!={app+'/'+eid for eid in amounts}:raise ValueError('workers')
    both=[(a,b) for a,b,_ in counts if all(counts[a,b,e]>0 for e in amounts)]
    if not both or len(amounts)!=2:raise ValueError('distribution')
    return {'app':app,'rows':{'/'.join(k):v for k,v in sorted(counts.items())},'bytes':dict(amounts)}
if __name__=='__main__':
    for file in Path(__file__).parent.glob('????????????????????????????????.json'):
        data=json.loads(file.read_text())
        if 'stats' in data:print(file.stem,verify(data))
