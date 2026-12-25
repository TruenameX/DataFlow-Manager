"""Engineering ETL through real DFM runtime and mTLS. No production admission."""
from isolated import *
import tempfile,traceback
import psycopg
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from dataflow_manager.security.crypto import CryptoService
from dataflow_manager.execution import runtime
from dataflow_manager.execution.distributed import policy
from dataflow_manager.execution.spark import SparkBackend,ContractTransport
from dataflow_manager.execution.exchange import Exchange
from dataflow_manager.execution.domain import digest
from dataflow_manager.execution.backends import distributed_plan
from dataflow_manager.execution.planner import physical_plan
from dataflow_manager.pipelines.validation import validate_definition
from dataflow_manager.pipelines.planning import logical_plan
helpers=runpy.run_path(str(here.parent/'test_spark.py'))
edge=helpers['edge']
host='127.0.0.1'
def specification(engine,file_binding=None):
    g=helpers['graph']()
    a,m,t=g['nodes']
    for n in g['nodes']:
        b=n['config']['binding']
        b.update(schema='public',name='src' if n==a else 'dst',unique_keys=[],
                 constraints_fingerprint=digest(dict(constraints=[],indexes=[])))
        if n!=a:
            b['object_index']=1
            b['columns'][1]['data_type']='bigint'
    import copy
    b=copy.deepcopy(a)
    b['id']='r'
    b['config']['columns']=['c1']
    column='c1'
    if file_binding:
        column=file_binding['columns'][0]['id']
        for node in (a,b):
            node['config']=dict(binding=copy.deepcopy(file_binding),columns=[column])
    join=dict(id='j',type='Join',config=dict(join_type='inner',condition=dict(kind='binary',op='=',
        left=dict(kind='attribute',input='left',id='s:'+column),right=dict(kind='attribute',input='right',id='r:'+column))))
    g['nodes']=[a,b,join,m,t]
    g['edges']=[edge('s','j','left'),edge('r','j','right'),edge('j','m'),edge('m','t')]
    attr=validate_definition(g)['schemas']['j'][0]['id']
    g['nodes'].insert(3,dict(id='a',type='Aggregate',config=dict(group_by=[attr],aggregates=[dict(id='n',name='total',function='count')])))
    g['edges'][2:3]=[edge('j','a'),edge('a','m')]
    for field,name in zip(m['config']['fields'],[attr,'a:n']):field['expression']['id']=name
    version=str(uuid.uuid4())
    logical=logical_plan(g,validate_definition(g))
    limits=dict(batch_rows=2,disk_mb=16,deadline_seconds=180)
    spec=dict(pipeline_version_id=version,definition=g,logical_plan=logical,
        physical_plan=physical_plan(g,logical,strategy='local',limits=limits),
        distributed=distributed_plan(dict(id=version,definition=g,logical_plan=logical),engine,limits))
    return spec

def stop_compute(s,cid):
    check(s.own('gw')==cid,'gateway identity')
    s.wait(cid,'test -f /tmp/stop-request')
    for role in ('driver','w1','w2','master'):
        ident=s.own(role)
        check(ident==s.log[role]['id'],'member')
        if docker('inspect','--format','{{.State.Running}}',ident)=='true':
            docker('kill',ident)
        check(docker('inspect','--format','{{.State.Pid}}',ident)=='0','still alive')
    s.save(stopped=True)
    docker('exec',cid,'touch','/tmp/fenced')
    s.wait(cid,'test -f /tmp/finished')


def monitor(s,cid,client):
    # Failure detection uses only registered container IDs, independent of fault injection.
    from dataflow_manager.execution.domain import ExecutionError
    members={r:s.log[r]['id'] for r in ('driver','w1','w2','master')}
    while True:
        s.deadline()
        if s.log.get('run') and docker('exec',cid,'bash','-ec','test ! -f /tmp/stop-request || echo stop'):
            stop_compute(s,cid)
            return False
        status=docker('inspect','--format','{{.Id}} {{.State.Running}}',*members.values())
        states=dict(line.split() for line in status.splitlines())
        check(set(states)==set(members.values()),'membership')
        lost=[name for name,ident in members.items() if states[ident]!='true']
        if not lost and 'executor_pid' in s.log:
            pid=str(s.log['executor_pid'])
            if docker('exec',members['w1'],'bash','-ec','test -d /proc/'+pid+' || echo gone')=='gone':
                lost=['executor JVM']
                s.save(worker_survived=True)
        if not lost:
            result=docker('exec',members['driver'],'bash','-ec','if test -f /tmp/exit; then cat /tmp/exit; fi')
            if result=='0':return
            if not result:
                time.sleep(.5)
                continue
            lost=['driver JVM']
        s.save(detected_loss=lost)
        for role,ident in members.items():
            check(s.own(role)==ident,'owner')
            docker('stop','-t','2',ident)
            check(docker('inspect','--format','{{.State.Pid}}',ident)=='0','still alive')
        docker('exec',cid,'touch','/tmp/failed-stopped')
        s.wait(cid,'test -f /tmp/finished')
        snap=client.status(s.log.get('run',s.key))
        check(snap['state']=='FAILED','remote failure')
        s.save(stopped=True,after_fault=snap)
        raise ExecutionError('execution_failed')


def compute(s,cid,client):
    s.wait(cid,'test -f /tmp/staged')
    if s.log['route']=='parquet':
        docker('exec',cid,'test','-f','/tmp/dropped')
        check(client.status(s.log.get('run',s.key))['state']=='ACCEPTED','lost ack')
        s.save(dropped_ack_recovered=True)
    s.cluster()
    s.save(launch_intent=True)
    driver=s.start('driver')
    s.save(driver_started=True)
    if s.log.get('interrupt_at_shuffle'):
        s.wait(driver,"grep -q '^TASK ' /run/dfm-job/events")
        # Freeze scheduling once the listener has recorded a shuffle write.
        event=docker('exec',driver,'bash','-ec','''
            set -- $(for path in /proc/[0-9]*; do
                if test "$(cat "$path/comm" 2>/dev/null)" = java; then basename "$path"; fi
            done)
            test "$#" = 1
            kill -STOP "$1"
            test ! -f /run/dfm-job/receipts
            grep '^TASK ' /run/dfm-job/events | head -1''')
        check(int(event.split()[6])>0,'shuffle')
        s.save(shuffle_event=event,active_app=client.status(s.key)['application_id'])
        return
    if s.log.get('run'):
        s.wait(driver,"grep -q '^JOB ' /run/dfm-job/events")
        for role in ('master','driver','w1','w2','gw','pg'):
            check(not docker('port',s.own(role)),'published port')
        docker('exec',s.own('w2'),'bash','-ec','''
            timeout 2 bash -c 'exec 3<>/dev/tcp/master/7077'
            for address in master/6066 driver/4040; do
                if timeout 2 bash -c "exec 3<>/dev/tcp/$address" 2>/dev/null; then exit 1; fi
            done''')
        s.save(no_ports_published=True,rest_ui_rejected=True)
        from durable import sample
        sample(s)
    if s.log.get('fault'):
        from dataflow_manager.execution.domain import ExecutionError
        s.wait(driver,"grep -q '^JOB ' /run/dfm-job/events")
        snap=client.status(s.log.get('run',s.key))
        check(snap['state']=='RUNNING' and snap['application_id'],'not running')
        s.save(before_fault=snap)
        fault=s.log['fault']
        if fault in ('driver','executor'):
            victim=s.own('driver' if fault=='driver' else 'w1')
            if fault=='executor':
                s.wait(victim,"test -d /tmp/work/app-*/*")
                task=docker('exec',victim,'bash','-ec','cd /tmp/work; printf "%s" app-*/*')
                check(re.fullmatch('app-[0-9-]+/[0-9]+',task),'executor')
                s.save(victim=task)
            docker('kill',victim)
            check(docker('inspect','--format','{{.State.Pid}}',victim)=='0','victim')
            s.save(killed=victim)
        elif fault=='jvm':
            worker=s.own('w1')
            app=snap['application_id']
            check(re.fullmatch('app-[0-9-]+',app),'application')
            # Only the single executor JVM in this operation's Worker namespace.
            pid=docker('exec',worker,'bash','-ec',"""
set -- /tmp/work/"$1"/*
test "$#" = 1 && test -d "$1" || exit 1
dir=$1
for d in /proc/[0-9]*; do
    test "$(readlink "$d/cwd" || true)" = "$dir" || continue
    test "$(cat "$d/comm")" = java || continue
    grep -aqF 'org.apache.spark.executor.CoarseGrainedExecutorBackend' "$d/cmdline" || continue
    kill -KILL "${d##*/}"
    echo "${d##*/}"
    exit 0
done
exit 1""",'fault',app)
            s.save(executor_pid=int(pid))
        elif fault=='timeout':
            docker('exec',cid,'touch','/tmp/restart')
            s.wait(cid,'test -f /tmp/reopened')
            observed=client.recover(s.key,s.log['fp'])
            check(observed['state']=='UNKNOWN' and observed['application_id']==snap['application_id'],'restart')
            s.save(after_gateway_restart=observed)
            # Deliberately short engineering watchdog, no change to product limits.
            deadline=time.monotonic()+.2
            wall=time.time()+.2
            while time.monotonic()<deadline and time.time()<wall:time.sleep(.02)
            s.save(watchdog_expired=True)
        if fault=='active':
            cid=s.replace_active(snap['application_id'])
            observed=client.recover(s.key,s.log['fp'])
            check(observed['state']=='UNKNOWN' and observed['application_id']==snap['application_id'],'identity')
            s.save(after_gateway_restart=observed)
        if fault in ('timeout','cancel','active'):
            check(client.cancel(s.key)['state']=='CANCEL_REQUESTED','cancel ack')
            for role in ('driver','w1','w2','master'):
                ident=s.own(role)
                docker('stop','-t','2',ident)
                check(docker('inspect','--format','{{.State.Pid}}',ident)=='0','still alive')
            docker('exec',cid,'touch','/tmp/fenced')
            s.wait(cid,'test -f /tmp/finished')
            snap=client.status(s.log.get('run',s.key))
            check(snap['state']=='CANCELLED','ack')
            s.save(stopped=True,after_fault=snap)
            raise ExecutionError('cancelled')
    if monitor(s,cid,client) is False:return
    events=docker('exec',driver,'cat','/run/dfm-job/events')
    proof=docker('exec',driver,'bash','-ec','cat /run/dfm-job/attempts/read-*')
    check(all(re.fullmatch(r'(?:[0-9]+ ){8}[a-f0-9]{64}',l) for l in proof.splitlines()),'read proofs')
    check(all(re.fullmatch(r'(?:APP|TASK|JOB) [0-9app -]+',l) for l in events.splitlines()),'events')
    s.save(events=events,reads=proof)
    for role in ['driver','w1','w2','master']:
        ident=s.own(role)
        if role.startswith('w'):
            path=docker('exec',ident,'bash','-c','cd /tmp/work; printf "%s" app-*/*')
            check(re.fullmatch('app-[0-9-]+/[0-9]+',path),'executor')
            s.log[role]['executor']=path
        if s.log.get('scenario') in ('unicode','empty','commit'):
            classes=docker('exec',ident,'bash','-ec',r'''for f in /tmp/classes-*.log; do
                grep -Eo 'org.apache.spark.network.crypto.[A-Za-z0-9_$]+' "$f" | sort -u
                echo END
            done''')
            s.log[role]['crypto_classes']=classes.splitlines()
        s.log[role]['peak']=int(docker('exec',ident,'cat','/sys/fs/cgroup/memory.peak'))
        docker('stop','-t','3',ident)
        check(docker('inspect','--format','{{.State.Pid}}',ident)=='0','pid')
    s.save(stopped=True)
    if s.log.get('scenario')=='bad-result':
        docker('exec',cid,'bash','-ec','''cd /run/dfm-job/attempts
            set -- [0-9]*-[0-9]*-[0-9]*
            test -f "$1"
            printf x >> "$1"''')
        s.save(damaged_result=True)
    docker('exec',cid,'touch','/tmp/fenced')
    s.wait(cid,'test -f /tmp/finished')
    stats=client.status(s.log.get('run',s.key))
    s.save(stats=stats)
    from proof import verify
    s.save(distribution=verify(s.log))
    check(stats['state']==('FAILED' if s.log.get('damaged_result') else 'SUCCEEDED'),'finalization')

def live(s,work):
    cert=helpers['certificate']
    ca=cert(work,'ca')
    cert(work,'server',ca)
    client,_=cert(work,'client',ca)
    pin=client.fingerprint(hashes.SHA256()).hex()
    settings=work/'profiles'
    settings.write_text(f'''[clusters.demo]
host="127.0.0.1"
port=8443
revision=1
artifact="{jarhash}"
ca="{work}/ca.pem"
certificate="{work}/client.pem"
key="{work}/client.key"
''')
    os.environ['DATAFLOW_SPARK_PROFILES']=str(settings)
    entries=[dict(host=host,ports=[8443,55432],cidrs=['127.0.0.1/32'])]
    backend=SparkBackend('demo',policy(entries))
    file_binding=None
    if sys.argv[1:]==['parquet']:
        from input_file import synthetic
        file_source,file_binding=synthetic(work)
    if len(sys.argv)>1 and sys.argv[1] in ('cancel','driver','executor','jvm','timeout','active'):
        s.save(fault=sys.argv[1])
    s.save(route='parquet' if file_binding else 'postgres')
    spec=specification(backend.identity(),file_binding)
    remote=spec['distributed']
    fp=remote['fingerprint']
    s.save(fp=fp)
    config=dict(key=s.key,fp=fp,engine=backend.identity(),pin=pin,partitions=4,drop_ack=bool(file_binding))
    files={n:(work/n).read_bytes() for n in ['server.pem','server.key','ca.pem']}
    gateway={n.name:n.read_bytes() for n in (root/'gateway').glob('*.py')}
    if sys.argv[1:] in (['recreate'],['active']):
        s.save(persistent=True)
        config['persistent']=True
    gw=service(s,'gw',{**files,**gateway,'config':json.dumps(config).encode(),'agent.py':(here/'agent.py').read_bytes(),'dfm.jar':jar.read_bytes()})
    admin=secrets.token_hex(24)
    password=secrets.token_hex(24)
    pgca=cert(work,'pgca')
    cert(work,'pgserver',pgca)
    db=service(s,'pg',{'server.pem':(work/'pgserver.pem').read_bytes(),
        'server.key':(work/'pgserver.key').read_bytes(),'admin':admin.encode()})
    def connect():
        return psycopg.connect(host=host,port=55432,user='postgres',dbname='postgres',password=admin,sslmode='verify-full',
            sslrootcert=str(work/'pgca.pem'),sslcertmode='disable',require_auth='scram-sha-256',connect_timeout=6)
    lost_commit=sys.argv[1:]==['commit']
    drop=threading.Event() if lost_commit else None
    def replace_active(app):
        nonlocal gw
        check(s.own('gw')==gw,'identity')
        docker('kill',gw)
        check(docker('inspect','--format','{{.State.Pid}}',gw)=='0','pid')
        docker('rm',gw)
        s.save(previous_gateway=gw)
        config.update(restore=True,active_app=app)
        gw=service(s,'gw',{**files,**gateway,'config':json.dumps(config).encode(),'agent.py':(here/'agent.py').read_bytes(),'dfm.jar':jar.read_bytes()})
        check(gw!=s.log['previous_gateway'],'replacement')
        return gw
    s.replace_active=replace_active
    with relay(db,55432,drop),relay(lambda:gw,8443):
        check(backend.capabilities()['submission'] is False,'blocked')
        s.save(mtls=True)
        with connect() as c:
            c.execute('CREATE TABLE src(id integer NOT NULL,title text)')
            c.execute('CREATE TABLE dst(id integer NOT NULL,title bigint)')
            c.execute("INSERT INTO src SELECT i%8,'synthetic' FROM generate_series(0,30) i")
            c.execute("CREATE ROLE demo LOGIN PASSWORD '"+password+"'")
            c.execute('GRANT SELECT ON src,dst TO demo')
            c.execute('GRANT INSERT ON dst TO demo')
        key=Fernet.generate_key().decode()
        source=dict(host=host,port=55432,database='postgres',username='demo',token=CryptoService(key).encrypt(password))
        payload=dict(run_id=s.key,specification=spec,policy=entries,ca_file=str(work/'pgca.pem'),fernet_key=key,
            service_guard=dict(host=host,port=55432,database='dfm_service'),sources={spec['physical_plan']['targets'][0]['binding']['source_id']:source})
        if file_binding:
            payload['sources'][file_source['id']]=dict(file_source,token=CryptoService(key).encrypt('{}'))
        grant=digest(spec['physical_plan']['targets'])
        class Control:
            cancelled=threading.Event()
            directory=work
            def check(self):s.deadline()
            def register(self,connection):self.check()
            def send(self,event):
                if event['type']=='target':s.save(writer=event['state'])
            def permission(self,kind,node):
                self.check()
                check(node=='t' and digest(spec['physical_plan']['targets'])==grant,'target')
                if kind=='commit_intent':
                    check(s.log.get('phase')=='DELIVERY_CLAIMED' and not s.log.get('commit_intent'),'duplicate')
                    s.save(commit_intent=True)
                    if lost_commit:drop.set()
        control=Control()
        payload['readiness']=runtime.probe(payload,control)
        s.save(prepared=True,export=dict(cluster='demo',sources=remote['sources'],fingerprint=fp,operation=s.key))
        def allow(k,f):
            check(k==s.key and f==fp and s.log['export']==dict(cluster='demo',sources=remote['sources'],fingerprint=f,operation=k),'export')
        def record(k,d,phase):s.save(phase=phase,**{phase:d})
        ex=Exchange(ContractTransport(backend),backend.identity(),allow,record,lambda k,c:compute(s,gw,backend))
        opened=[]
        def audit(event,args):
            if event=='open' and args[0]=='data.parquet':
                opened.append('data.parquet')
        sys.addaudithook(audit)
        result=runtime.execute(payload,control,exchange=ex)
        s.save(parquet_opened=opened,worker_metrics=result.get('metrics',{}))
        s.save(result=result['state'],error=result.get('error_code'))
        print(result['state'],result.get('error_code'),flush=True)
        if getattr(control,'duck',None):control.duck.close()
        with connect() as c:
            actual=c.execute('SELECT id,title FROM dst ORDER BY id').fetchall()
            scans,tuples=c.execute("SELECT seq_scan,seq_tup_read FROM pg_stat_user_tables WHERE relname='src'").fetchone()
            s.save(pg_scans=scans,pg_input_rows=tuples)
        for role in ('pg','gw'):
            s.log[role]['peak']=int(docker('exec',s.own(role),'cat','/sys/fs/cgroup/memory.peak'))
        s.save(actual=actual)
        if s.log.get('fault'):
            check(s.log.get('stopped') and not actual and not s.log.get('commit_intent') and
                  result.get('error_code')==('execution_failed' if s.log.get('detected_loss') else 'cancelled'),'fault')
            s.save(no_target_effect=True)
            return
        check(actual==[(i,16 if i<7 else 9) for i in range(8)] and result['state']==('IN_DOUBT' if lost_commit else 'SUCCEEDED'),'target')
        if lost_commit:
            check(not drop.is_set() and result['error_code']=='commit_unknown','commit acknowledgment')
            s.save(commit_ack_lost=True)
        s.save(independent_target=True)
        from dataflow_manager.execution.domain import ExecutionError
        try:ex.jobs.claim_delivery(s.key,fp,s.log['DELIVERY_CLAIMED'])
        except ExecutionError:
            docker('exec',gw,'test','-f','/tmp/rejected')
            check(backend.status(s.key)['state']=='SUCCEEDED','status')
            s.save(claim_http=409)
        else:raise RuntimeError('second claim')
        with connect() as c:check(c.execute('SELECT id,title FROM dst ORDER BY id').fetchall()==actual,'duplicate')
        s.save(second_claim_rejected=True)
    if s.log.get('persistent'):
        check(s.own('gw')==gw,'gateway identity')
        docker('stop','-t','2',gw)
        check(docker('inspect','--format','{{.State.Pid}}',gw)=='0','pid')
        docker('rm',gw)
        s.save(previous_gateway=gw)
        config['restore']=True
        config['claim']=s.log['DELIVERY_CLAIMED']
        replacement=service(s,'gw',{**files,**gateway,'config':json.dumps(config).encode(),'agent.py':(here/'agent.py').read_bytes(),'dfm.jar':jar.read_bytes()})
        check(replacement!=gw,'replacement')
        docker('exec',replacement,'test','-f','/tmp/delivery-preserved')
        s.save(delivery_preserved=True)
        with relay(replacement,8443):
            state=backend.status(s.key)
            check(state['state']=='SUCCEEDED' and state['application_id']==s.log['stats']['application_id'],'identity')
            try:ex.jobs.claim_delivery(s.key,fp,s.log['DELIVERY_CLAIMED'])
            except ExecutionError:
                docker('exec',replacement,'test','-f','/tmp/rejected')
                s.save(restored=state,reclaim_after_replacement=409)
            else:raise RuntimeError('repeat claim')
        with relay(db,55432),connect() as c:
            check(c.execute('SELECT id,title FROM dst ORDER BY id').fetchall()==actual,'duplicate')
            s.save(target_after_replacement=True)
if __name__=='__main__':
    os.umask(0o077)
    s=Stand(uuid.uuid4().hex)
    check(sys.argv[1:] in ([],['postgres'],['parquet'],['commit'],['timeout'],['executor'],['jvm'],['recreate'],['active'],['cancel'],['driver']),'unknown profile')
    s.begin()
    try:
        s.setup()
        from quota import quota
        with quota(s) as area,tempfile.TemporaryDirectory(dir=area) as work:live(s,Path(work))
    finally:
        s.cleanup()
        s.save(cleanup=True)
