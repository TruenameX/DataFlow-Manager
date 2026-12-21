import json, hashlib, subprocess, time, sys
from pathlib import Path
from http.client import HTTPConnection
from uuid import UUID,uuid4
D=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_bytes())
def save(key,data):
    with (D/(key+'.json')).open('x') as out: json.dump(data,out,indent=2,ensure_ascii=False)
session=read(D/'admission')
assert session=='931a6512dbb248349b040d6037b2165b'
journal=D.parent/'completion'/('operation-'+session)
base='http://127.0.0.1:57258'
assert read(journal/'ready')['url']==base and not (journal/'workspace_removed').exists()
def call(path,body=None,method=None):
    con=HTTPConnection('127.0.0.1',57258,timeout=15)
    try:
        con.request(method or ('GET' if body is None else 'POST'),path,
            None if body is None else json.dumps(body),{'Origin':base,'Content-Type':'application/json'})
        r=con.getresponse()
        data=r.read()
        if not 200<=r.status<300:
            print(path,r.status,json.loads(data).get('error',{}).get('code'))
            raise RuntimeError('API')
        if path.startswith('/assets/') or path=='/':return data
        return json.loads(data) if data else None
    finally:con.close()
def ex(path,*args):return call('/api/v1/execution/'+path,*args)
def pipes(path='',*args):return call('/api/v1/pipelines'+path,*args)
def sql():return json.loads(subprocess.check_output([D/'uat','sql']))
orders=read(journal/'fixtures')['pipelines'][1]
p=pipes('/'+orders)
assert p['name']=='ST06 Orders' and p['latest_version']==1
assets=read(D/'assets.json')
assert assets==read(journal/'assets')
for k,h in assets.items():
    assert hashlib.sha256(call('/' if k=='index.html' else '/'+k)).hexdigest()==h
caps=ex('capabilities')
assert call('/health')=={'status':'ok'} and caps['enabled'] and not caps['admission_blocked']
if sys.argv[1]=='prepare':
    assert len(pipes())==2 and sql()['status']=='EMPTY'
    if not (D/'http.json').exists(): save('http',dict(session=session,url=base,assets=len(assets),health='ok',ready=True,execution=True))
    fig=p['definition']
    layout=p['layout']
    for node in fig['nodes']:
        pos=layout['nodes'][node['id']]
        pos.update(x=round(pos['x']/285)*460,y=470 if node['id']=='right' else 40)
        if node['type']=='Constant':
            node['config']['fields'].extend(dict(id='more'+str(i),name='value_'+str(i),data_type='text',value='ok') for i in range(5))
        if node['type']=='Union':
            node['config']['fields'][2]['name']='very_long_attribute_name_for_join_and_union_layout_retest'
            for i in range(5):
                node['config']['fields'].append(dict(id='more'+str(i),name='value_'+str(i),left='constant:more'+str(i),right='constant:more'+str(i)))
    layout['viewport']=dict(x=20,y=20,zoom=.75)
    data=pipes('/'+orders+'/validate',{'definition':fig})
    print(data['state'],[(i['node_id'],i['code']) for i in data['issues']])
    assert not any(i['severity']=='ERROR' for i in data['issues'])
    demo=pipes('',dict(name='UAT-001 Join + Union',definition=fig,layout=layout))
    save('example',dict(id=demo['id'],edges=demo['definition']['edges'],revision=demo['revision']))
    print(demo['id'])
if sys.argv[1]=='join':
    assert not ex('runs') and not ex('permissions') and sql()['status']=='EMPTY'
    nodes={n['id']:n for n in pipes('/'+orders+'/versions/1')['definition']['nodes']}
    assert nodes['join']['type']=='Join' and nodes['target']['config']['mode']=='append'
    b=nodes['target']['config']['binding']
    assert b['schema']=='etl' and b['name']=='result'
    assert any(x['source_id']==b['source_id'] and x['name']=='ST06 Output' for x in call('/api/v1/connections'))
    save('join-intent',dict(pipeline=orders,version=1,session=session))
    grant=ex('permissions',dict(**{k:b[k] for k in ('source_id','snapshot_id','object_index')},modes=['append'],confirm_destination=True))
    try:
        assert grant['modes']==['append'] and grant['name']=='result'
        prep=ex('preparations',dict(pipeline_id=orders,version=1,limits=dict(deadline_seconds=120,disk_mb=256)))
        run='runs/'+str(UUID(prep['id']))
        save('prepared',dict(run=run))
        def wait(state):
            end=time.monotonic()+130
            while time.monotonic()<end:
                x=ex(run)
                assert x['pipeline_id']==orders and x['version_number']==1
                if x['state']==state:return x
                if x['state'] in ('FAILED','CANCELLED','IN_DOUBT','PARTIAL','SUCCEEDED'):
                    print(x['state'],x['error_code'])
                    raise RuntimeError('terminal state')
                time.sleep(.4)
            raise TimeoutError
        wait('READY')
        ex(run+'/start',dict(idempotency_key=str(uuid4()),confirmed_targets=['target'],acknowledge_effects=True))
        x=wait('SUCCEEDED')
        target,=ex(run+'/targets')
        join,=[n for n in ex(run+'/nodes') if n['node_id']=='join']
        results=dict(id=x['id'],state=x['state'],cleanup=x['cleanup_confirmed'],join=join['state'],target=target['state'],rows=target['rows_committed'],independent=sql())
        save('join',results)
        print(results)
        assert results['cleanup'] and target['state']=='COMMITTED' and results['rows']==2 and results['independent']['status']=='PASS'
    finally:
        ex('permissions/'+str(UUID(grant['id'])),None,'DELETE')
        assert not ex('permissions')
        save('revoked',dict(grants=0))
if sys.argv[1]=='layout':
    report=[]
    for pid in read(journal/'fixtures')['pipelines']:
        path='/'+pid
        v=pipes(path+'/versions/1')
        draft=pipes(path)
        assert draft['revision']==2 and draft['definition']==v['definition'] and draft['layout']==v['layout']
        layout=draft['layout']
        old=layout['nodes']
        if pid==orders:
            layout['nodes']={i:dict(x=round(pos['x']/285)*460,y=470 if i=='right' else 40) for i,pos in old.items()}
        else:
            assert not old
            layout['nodes']={n['id']:dict(x=i*460,y=40) for i,n in enumerate(draft['definition']['nodes'])}
            layout['viewport']=dict(x=20,y=20,zoom=.75)
        updated=pipes(path,dict(name=draft['name'],description=draft['description'],definition=v['definition'],layout=layout,expected_revision=2),'PATCH')
        assert updated['definition']==v['definition'] and updated['layout']==layout and pipes(path+'/versions/1')==v
        report.append(dict(id=pid,revision=updated['revision'],version1_unchanged=True,definition_unchanged=True))
    save('layouts',report)
