"""Native StarRocks SQL TLS and HTTPS stream load, managed one-server profile."""
import asyncio
import json
from pathlib import Path
import shutil
import sys
import traceback
from live import Harness,Stand,HERE,EXPECTED,remote_info,simple
from minio_live import minio,operation
from scenarios import append_target,attr,binary,column,edge,source
from dataflow_manager.pipelines.validation import validate_definition
from dataflow_manager.connectors.metadata import relational_object

sys.path.append(str(HERE.parent/'v053'))
import starrocks_stand as sr
sr.ROOT=HERE/'.private'/'sr'
sr.REF=HERE/'star-reference.json'
sr.PURPOSE='v054_starrocks_isolated'
gateway=sr.ROOT/'tests/v053/gateway.py'
gateway.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
if not sr.REF.exists():shutil.copyfile(HERE.parent/'v053/gateway.py',gateway)
docker=sr.docker
sr.docker=lambda *args:docker(*(v.replace('dfm_v053_starrocks_','dfm_v054_starrocks_') for v in args))


def join(left,right,target):
    graph=dict(format_version=1,nodes=[source('left',left),source('right',right),
        dict(id='joined',type='Join',config=dict(join_type='inner',condition=binary('=',
            attr('left:'+column(left,'id'),input='left'),attr('right:'+column(right,'id'),input='right'))))],
        edges=[edge('left','joined','left'),edge('right','joined','right')])
    fields={c['name']:attr(c['id']) for c in validate_definition(graph)['schemas']['joined']}
    return append_target(graph,'joined',target,{'id':fields['left.id'],'name':fields['right.name']})


async def run(uid):
    h=Harness(Stand(uid))
    state,_=sr.load()
    h.report.update(server=state['server_version'],starrocks=state['run_id'],runs={})
    remote=remote_info(json.loads((HERE/'remote-hdfs.json').read_text())['id'])
    with minio() as s3:
        try:
            h.seed()
            h.ca.write_bytes(h.ca.read_bytes()+b'\n'.join(Path(v).read_bytes() for v in (state['ca_file'],s3.ca_file,remote['ca_file'])))
            await h.start()
            h.ports.append(state['load_port'])
            sid=h.register('starrocks',dict(host='127.0.0.1',port=state['port'],load_host='127.0.0.1',
                load_port=state['load_port'],database='synthetic'),json.loads((Path(state['private_dir'])/'auth.json').read_text()),'password')
            h.register('hdfs',remote['config'],remote['auth'],'password')
            h.register('s3',s3.config.model_dump(mode='json'),{k:v.get_secret_value() for k,v in s3.auth if v},'session_token')
            s3.connector.put_new('runs/people.orc',h.root/'people.orc',operation('orc'))
            obj=h.file('s3','runs/people.orc','orc')
            key=h.uid+'.parquet'
            with h.client('hdfs') as store:store.put(key,h.root/'people.parquet',cancel=lambda:None)
            left=h.file('hdfs',key,'parquet')
            for num in (14,15):
                name='s054_'+h.uid+'_'+str(num)
                with sr.connect(state,role='admin') as db,db.cursor() as cur:
                    cur.execute(f'CREATE TABLE {name} (id BIGINT NOT NULL,name VARCHAR(100) NULL) DUPLICATE KEY(id) DISTRIBUTED BY HASH(id) BUCKETS 1 PROPERTIES("replication_num"="1")')
                with h.client('starrocks') as storage:
                    target=h.bind('starrocks',relational_object(sid,storage.metadata(dict(name=name))))
                result=await h.flow(num,simple(obj,target) if num==14 else join(left,obj,target))
                with sr.connect(state) as db,db.cursor() as cur:
                    cur.execute(f'SELECT id,name FROM {name} ORDER BY id')
                    assert list(cur.fetchall())==EXPECTED
                h.report['runs'][num]=result['id']
                h.passed(str(num),destination='StarRocks independent SELECT ORDER BY id',rows=3,exact=True)
        finally:
            (HERE/'star-results.json').write_text(json.dumps(h.report,indent=2)+'\n')
            if h.controller:await h.controller.shutdown()
            h.engine.dispose()


if __name__=='__main__':
    try:
        sr.prepare()
        if sys.argv[1]!='prepare':
            try:
                sr.start()
                asyncio.run(run(sys.argv[1]))
            finally:sr.stop()
    except Exception as exc:
        print(type(exc).__name__,getattr(exc,'code',''),[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)])
        sys.exit(1)
