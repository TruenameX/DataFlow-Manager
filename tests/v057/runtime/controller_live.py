"""Commission one synthetic service DB and one controller-owned Spark operation."""
from live import *
import asyncio
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from alembic import command
from alembic.config import Config
from dataflow_manager.execution.controller import ExecutionController
from dataflow_manager.execution.distributed import EngineeringAdmission
from dataflow_manager.metadata.catalog import collect
from dataflow_manager.services.sources import SourceService
from dataflow_manager.pipelines.service import PipelineService
from dataflow_manager.metadata.service import MetadataService
from dataflow_manager.execution.domain import ExecutionError
from contextlib import ExitStack

async def run(s,work,stack):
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
    admin,password,owner=[secrets.token_hex(24) for _ in range(3)]
    pgca=cert(work,'pgca')
    cert(work,'pgserver',pgca)
    db=service(s,'pg',{'server.pem':(work/'pgserver.pem').read_bytes(),
        'server.key':(work/'pgserver.key').read_bytes(),'admin':admin.encode()})
    parquet=sys.argv[1:] in (['parquet'],['drift'],['empty'],['unicode'])
    mode=sys.argv[1] if len(sys.argv)>1 else ''
    interrupted=mode in ('ui-cancel','offline','timeout','crash')
    s.save(scenario=mode,transport_probe=mode=="result",interrupt_at_shuffle=interrupted)
    skew=sys.argv[1:]==['skew']
    if skew:s.save(spill_test=True)
    commit=sys.argv[1:]==['commit']
    drop=threading.Event() if commit else None
    stack.enter_context(relay(db,55432,drop))
    if commit or mode in ('compat','crash'):stack.enter_context(relay(db,55433))
    def connect(user='postgres',pwd=admin,name='postgres'):
        return psycopg.connect(host=host,port=55433 if (commit or mode=="compat") and user=="dfm" else 55432,user=user,dbname=name,password=pwd,sslmode='verify-full',
            sslrootcert=str(work/'pgca.pem'),sslcertmode='disable',require_auth='scram-sha-256',connect_timeout=6)
    with connect() as c:
        c.autocommit=True
        c.execute('CREATE TABLE src(id integer NOT NULL,title text)')
        c.execute('CREATE TABLE dst(id integer NOT NULL,title text)' if mode=='unicode' else 'CREATE TABLE dst(id bigint NOT NULL,title bigint)' if parquet else 'CREATE TABLE dst(id integer NOT NULL,title bigint)')
        if skew:
            c.execute("INSERT INTO src SELECT CASE WHEN i<48 THEN -2147483648 ELSE i END,'skew' FROM generate_series(0,55) i")
        else:c.execute("INSERT INTO src SELECT i%8,'synthetic' FROM generate_series(0,30) i")
        c.execute("CREATE ROLE demo LOGIN PASSWORD '"+password+"'")
        c.execute('GRANT SELECT ON src,dst TO demo')
        c.execute('GRANT INSERT ON dst TO demo')
        c.execute("CREATE ROLE dfm LOGIN PASSWORD '"+owner+"'")
        c.execute('CREATE DATABASE dfm_service OWNER dfm')
    engine=create_engine('postgresql+psycopg://',creator=lambda:connect('dfm',owner,'dfm_service'),
                         pool_size=3,max_overflow=0,hide_parameters=True)
    stack.callback(engine.dispose)
    with engine.begin() as conn:
        cfg=Config('alembic.ini')
        cfg.attributes['connection']=conn
        command.upgrade(cfg,'head')
        s.save(migration=conn.exec_driver_sql('select version_num from alembic_version').scalar())
    factory=sessionmaker(bind=engine,autobegin=False,close_resets_only=False)
    key=Fernet.generate_key().decode()
    source=SourceService(factory,CryptoService(key)).create(dict(name='Synthetic',host=host,port=55432,
        database='postgres',username='demo',password=password))
    with connect('demo',password) as c:
        c.execute('BEGIN READ ONLY')
        catalog=collect(c,['public'])
    snapshot=MetadataService(factory).run('publish',source.id,source.updated_at,catalog,write=True)
    pipes=PipelineService(factory)
    bindings={o['name']:pipes.run('binding',source.id,uuid.UUID(snapshot['id']),i) for i,o in enumerate(catalog['objects'])}
    spec=specification(backend.identity())
    graph=spec['definition']
    for node in graph['nodes']:
        if 'binding' in node['config']:
            node['config']['binding']=bindings['src' if node['type']=='Source' else 'dst']
    if parquet:
        import parquet_flow
        parquet_flow.build(graph,pipes,factory,key,work,mode)
    draft=pipes.run('create',dict(name='Spark final',definition=graph),write=True)
    pid=uuid.UUID(draft['id'])
    pipes.run('save_version',pid,draft['revision'],write=True)
    guard=dict(host=host,port=55432,database='dfm_service')
    area=work.parent
    ctl=ExecutionController(engine,factory,root=area/'execution',key=key,policy=entries,
        ca_file=str(work/'pgca.pem'),service_guard=guard)
    limits=dict(batch_rows=2,disk_mb=16,deadline_seconds=120 if mode in ('offline','timeout') else 180)
    frozen=await ctl.db('version',pid,1)
    remote=backend.validate(frozen,limits)
    fp=remote['fingerprint']
    s.save(fp=fp,route='file' if parquet else 'postgres',pipeline=str(pid),steps=[step['op'] for step in remote['plan']['steps']])
    def verify(k,f):
        s.deadline()
        if k!=s.key or f!=fp or s.log.get('detected_loss') or not os.path.ismount(area):return False
        for role in ('pg','gw','w1'):
            ident=s.own(role)
            if not ident or ident!=s.log[role]['id']:return False
            running=docker('inspect','--format','{{.State.Running}}',ident)
            if role!='w1' or not s.log.get('stopped'):
                if running!='true':return False
            elif running!='false':return False
        path=area/'persistent'
        return path.resolve()==path and [path.stat().st_dev,path.stat().st_ino]==s.log['volume']
    ctl.engineering=EngineeringAdmission(engine=backend.identity(),fingerprint=fp,service=guard,
        workspace=ctl.root,deadline=s.log['until'],verify=verify,operation=s.key,limits=limits)
    negative=sys.argv[1:]==['negative']
    browser=negative or mode in ('browser','ui-cancel')
    child=proc=server=None
    deny=sys.argv[1:] in (['cancel'],['revoke'])
    if commit or deny:
        original=ctl.callback
        def arm(identifier,spec):
            persist=original(identifier,spec)
            async def receive(event):
                if deny and event['type']=='commit_intent':
                    if sys.argv[1]=='cancel':
                        await ctl.cancel(identifier)
                    else:
                        await ctl.db('revoke',uuid.UUID(grant['id']),write=True)
                    s.save(before_permission=sys.argv[1])
                accepted=await persist(event)
                if event['type']=='commit_intent' and accepted:
                    drop.set()
                return accepted
            return receive
        ctl.callback=arm
    if mode in ('lease','lease-result'):
        original_callback=ctl.callback
        def lose(identifier,spec):
            send=original_callback(identifier,spec)
            async def handle(event):
                boundary='SUBMIT_INTENT' if mode=='lease' else 'DELIVERY_CLAIMED'
                if event.get('phase')==boundary:
                    await asyncio.to_thread(ctl.lease.release)
                    s.save(lost_at=boundary)
                return await send(event)
            return handle
        ctl.callback=lose
    if mode in ('timeout','offline'):
        base_callback=ctl.callback
        def timing(identifier,spec):
            send=base_callback(identifier,spec)
            async def handle(event):
                if event['type']=='spawned':s.save(execute_until=time.time()+limits['deadline_seconds'])
                return await send(event)
            return handle
        ctl.callback=timing
    await ctl.start()
    try:
        try:await ctl.prepare(pid,1,limits,cluster='demo')
        except ExecutionError as e:s.save(no_grant=e.code)
        else:raise AssertionError
        target=bindings['dst']
        grant=await ctl.db('grant',{k:target[k] for k in ('source_id','snapshot_id','object_index')},['append'],write=True)
        rid=uuid.UUID(s.key)
        s.save(run=rid.hex)
        async def wait(active):
            last=None
            while True:
                s.deadline()
                row=await ctl.db('read',rid)
                if row['state']!=last:
                    last=row['state']
                    print(last,row.get('error_code'),flush=True)
                    s.save(history=s.log.get('history',[])+[last],error=row.get('error_code'))
                if last not in active:return row
                await asyncio.sleep(.25)
        if mode=='compat':
            old_callback=ctl.callback
            def observed(identifier,spec):
                forward=old_callback(identifier,spec)
                async def receive(event):
                    s.save(step=event['type'],event_state=event.get('state'))
                    try:return await forward(event)
                    except Exception as e:
                        s.save(event_error=type(e).__name__,where=[(Path(t.filename).name,t.lineno)
                               for t in traceback.extract_tb(e.__traceback__)[-5:]])
                        raise
                return receive
            ctl.callback=observed
            os.environ.pop('DATAFLOW_SPARK_PROFILES')
            from dataflow_manager.execution.spark import profiles
            check(not profiles(),'no gateway')
            expected=[(i,16 if i<7 else 9) for i in range(8)]
            for index,strategy in enumerate(('auto','postgres'),1):
                rid=uuid.UUID((await ctl.prepare(pid,1,limits,strategy=strategy))['id'])
                check((await wait({'PREPARING'}))['state']=='READY','ready')
                spec=await ctl.db('specification',rid)
                check('distributed' not in spec and spec['physical_plan']['strategy']=='postgres','pushdown')
                await ctl.launch(rid,uuid.uuid4(),['t'],True)
                done=await wait({'QUEUED','VALIDATING','RUNNING','COMMITTING','CANCEL_REQUESTED'})
                with connect() as c:actual=c.execute('SELECT id,title FROM dst ORDER BY id').fetchall()
                s.save(local_actual=actual,local_metrics=done['metrics'])
                check(done['state']=='SUCCEEDED' and actual==sorted(expected*index),'local target')
                s.save(**{strategy:actual})
            check(not s.own('gw'),'gateway absent')
            s.save(legacy_compatible=True)
            return
        config=dict(break_result=mode=='result',interrupt=mode=='browser',key=rid.hex,fp=fp,engine=backend.identity(),pin=pin,partitions=4,
            engineering=dict(operation=rid.hex,fingerprint=fp,until=s.log['until']),persistent=True)
        s.save(persistent=True)
        files={n:(work/n).read_bytes() for n in ['server.pem','server.key','ca.pem']}
        gateway={n.name:n.read_bytes() for n in (root/'gateway').glob('*.py')}
        gw=service(s,'gw',{**files,**gateway,'config':json.dumps(config).encode(),'agent.py':(here/'agent.py').read_bytes(),'dfm.jar':jar.read_bytes()})
        link=stack.enter_context(ExitStack())
        link.enter_context(relay(gw,8443))
        backend.capabilities()
        if browser:
            import uvicorn
            from dataflow_manager.main import app
            app.state._dfm_execution=ctl
            app.state._dfm_crypto=CryptoService(key)
            app.state._dfm_db_resources=(engine,factory)
            app.state._dfm_check_policy=policy(entries)
            sock=stack.enter_context(socket.socket())
            sock.bind(('127.0.0.1',0))
            url='http://127.0.0.1:'+str(sock.getsockname()[1])
            server=uvicorn.Server(uvicorn.Config(app,lifespan='off',log_level='critical',access_log=False))
            serving=asyncio.create_task(server.serve(sockets=[sock]))
            while not server.started:
                s.deadline()
                await asyncio.sleep(.05)
            proc=await asyncio.create_subprocess_exec('node_modules/node/bin/node','../tests/v057/runtime/deny.mjs' if negative else '../tests/v057/runtime/cancel.mjs' if interrupted else 'scripts/stand-spark.mjs',url,str(pid),str(rid),
                cwd=root/'frontend',stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL,
                env={'PATH':os.environ['PATH'],'TMPDIR':str(work),'PLAYWRIGHT_BROWSERS_PATH':str(root/'frontend/.browsers')})
            if negative:
                await asyncio.wait_for(proc.wait(),90)
                row=await ctl.db('read',rid)
                with connect() as c:actual=c.execute('SELECT id,title FROM dst').fetchall()
                docker('exec',gw,'test','!','-e','/tmp/staged')
                s.save(controller_state=row['state'],actual=actual)
                check(proc.returncode==0 and row['state']=='CANCELLED' and not actual,'browser refusal')
                s.save(denial_verified=True,before_permission='browser')
                return
            while proc.returncode is None:
                s.deadline()
                if await ctl.db('active'):
                    try:
                        row=await ctl.db('read',rid)
                        if row['state'] not in ('READY','PREPARING'):break
                    except ExecutionError:pass
                await asyncio.sleep(.3)
            if proc.returncode is not None:raise RuntimeError('browser')
        else:
            await ctl.prepare(pid,1,limits,cluster='demo')
            ready=await wait({'PREPARING'})
            check(ready['state']=='READY','prepare')
            export={k:ready['readiness']['distributed'][k] for k in ('cluster','operation','fingerprint','sources')}
            for reason,decision in [('missing',None),('cluster',dict(export,cluster='wrong')),('plan',dict(export,fingerprint='0'*64))]:
                try:await ctl.launch(rid,uuid.uuid4(),['t'],True,decision)
                except ExecutionError as e:
                    check(e.code=='target_confirmation_required','export')
                    s.save(**{reason+'_denied':True})
                else:raise AssertionError
            with connect() as c:check(c.execute('SELECT count(*) FROM dst').fetchone()==(0,),'early effects')
            if sys.argv[1:]==['drift']:
                with (work/'lake/data.parquet').open('ab') as out:out.write(b'drift')
            if mode=='lease':
                original_profile=settings.read_text()
                settings.write_text(original_profile.replace('revision=1','revision=2'))
                try:await ctl.launch(rid,uuid.uuid4(),['t'],True,export)
                except ExecutionError as e:
                    check(e.code=='source_changed','profile')
                    s.save(profile_denied=True)
                else:raise AssertionError
                settings.write_text(original_profile)
                await ctl.db('update',rid,readiness={**ready['readiness'],'checked_at_unix':int(time.time())-301},write=True)
                try:await ctl.launch(rid,uuid.uuid4(),['t'],True,export)
                except ExecutionError as e:
                    check(e.code=='preparation_expired','expiry')
                    s.save(expiry_denied=True)
                else:raise AssertionError
                await ctl.db('update',rid,readiness=ready['readiness'],write=True)
            if mode=='schema':
                from dataflow_manager.db.models import DataSource
                from dataflow_manager.execution.repository import now
                with factory.begin() as session:
                    item=session.get(DataSource,source.id)
                    original_revision=item.updated_at
                    item.updated_at=now()
                try:await ctl.launch(rid,uuid.uuid4(),['t'],True,export)
                except ExecutionError as e:
                    check(e.code=='source_changed','revision')
                    s.save(revision_denied=True)
                else:raise AssertionError
                with factory.begin() as session:
                    session.get(DataSource,source.id).updated_at=original_revision
                with connect() as c:c.execute('ALTER TABLE src ADD COLUMN drift integer')
            launch_key=uuid.uuid4()
            if mode=='crash':
                await ctl.shutdown()
                engine.dispose()
                child=await asyncio.create_subprocess_exec(sys.executable,'-B',str(here/'crash_owner.py'),
                    stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
                child.stdin.write(json.dumps(dict(work=str(work),operation=s.key,password=owner,key=key,
                    entries=entries,limits=limits,launch=launch_key.hex,export=export)).encode()+b'\n')
                await child.stdin.drain()
                message=await asyncio.wait_for(child.stdout.readline(),20)
                if not re.fullmatch(rb'queued [0-9]+ [0-9a-f]{32}\n',message):
                    s.save(child_diagnostic=message.decode()[:250])
                    raise RuntimeError('child')
                s.save(controller_child=child.pid,lease_pid=int(message.split()[1]),child_owner=message.split()[2].decode())
            else:
                first,repeat=await asyncio.gather(*(ctl.launch(rid,launch_key,['t'],True,export) for _ in range(2)))
                check(first['id']==repeat['id']==str(rid),'confirm')
                s.save(concurrent_confirm=True)
                try:await ctl.launch(rid,launch_key,['t'],True,dict(export,cluster='other'))
                except ExecutionError as e:
                    check(e.code=='execution_conflict','replay')
                    s.save(replay_conflict=True)
                else:raise AssertionError
        def authorize_driver():
            from dataflow_manager.execution.lease import fence
            def permitted(repo):
                identity=uuid.UUID(s.log['child_owner']) if child else ctl.owner
                row=fence(repo,rid,identity,s.log['lease_pid'] if child else ctl.lease.pid)
                auth=row.readiness['distributed']
                check(row.state=='RUNNING' and auth['fingerprint']==fp and auth.get('submission')
                      and auth['export_authorized'],'driver denied')
                repo.check_grants(graph,lock=True)
                repo.sources(graph,lock=True)
            check(verify(rid.hex,fp),'resources')
            check(backend.recover(rid.hex,fp)['state']=='ACCEPTED','cancelled')
            ctl.store.run(permitted)
            s.deadline()
            s.save(driver_authorized=True)
        s.authorize_driver=authorize_driver
        task=asyncio.create_task(wait({'QUEUED','VALIDATING','RUNNING','COMMITTING','CANCEL_REQUESTED'}))
        while not task.done():
            s.deadline()
            if s.log.get('lost_at') and ctl.blocked:break
            if docker('exec',gw,'bash','-ec','test ! -e /tmp/staged || echo staged'):
                await asyncio.to_thread(compute,s,gw,backend)
                break
            await asyncio.sleep(.4)
        if mode in ('lease','lease-result'):
            while not ctl.blocked:
                s.deadline()
                await asyncio.sleep(.2)
            stale=ctl
            await stale.shutdown()
            ctl=ExecutionController(engine,factory,root=area/'execution',key=key,policy=entries,
                ca_file=str(work/'pgca.pem'),service_guard=guard)
            await ctl.start()
            try:await stale.cancel(rid)
            except ExecutionError as e:
                check(e.code=='recovery_required','stale owner')
                s.save(stale_denied=True)
            else:raise AssertionError
            row=await ctl.launch(rid,launch_key,['t'],True,export)
            check(row['state'] in ('RECOVERY_REQUIRED','FAILED') and row['id']==str(rid),'lease recovery')
            if mode=='lease':docker('exec',gw,'test','!','-e','/tmp/staged')
            with connect() as c:actual=c.execute('SELECT * FROM dst').fetchall()
            check(not actual and not row['readiness']['distributed'].get('claimed'),'lease effects')
            s.save(actual=actual,controller_state=row['state'],remote=row['readiness']['distributed'],no_publication=True)
            await task
            return
        if interrupted:
            check(s.log.get('active_app'),'active')
            if mode=='crash':
                child.kill()
                check(await child.wait()==-9,'crash')
                s.save(controller_exit=-9)
                # The killed process owns a separate relay. Observe lease
                # disappearance on the same isolated service DB before takeover.
                with connect('dfm',owner,'dfm_service') as observer:
                    observer.autocommit=True
                    while observer.execute("SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND pid=%s AND granted)",(s.log['lease_pid'],)).fetchone()[0]:
                        s.deadline()
                        await asyncio.sleep(.2)
                s.save(lease_released=True)
                ctl=ExecutionController(engine,factory,root=area/'execution',key=key,policy=entries,
                    ca_file=str(work/'pgca.pem'),service_guard=guard)
                await ctl.start()
                replay=await ctl.launch(rid,launch_key,['t'],True,export)
                check(replay['state']=='RECOVERY_REQUIRED' and replay['id']==str(rid),'replay')
                s.save(recovered_id=replay['readiness']['distributed']['application_id'])
            if mode=='ui-cancel':
                proc.stdin.write(b'cancel')
                await proc.stdin.drain()
                proc.stdin.close()
            if mode=='offline':
                while time.time()<s.log['execute_until']-1.5:
                    s.deadline()
                    await asyncio.sleep(.2)
                link.close()
                s.save(disconnected=time.time())
            done=await task
            s.save(before_stop=done['state'],reason=done['error_code'],observed_at=time.time())
            check(done['state']=='RECOVERY_REQUIRED' and not done['cleanup_confirmed'],'early termination')
            if mode=='offline':stack.enter_context(relay(gw,8443))
            if mode in ('timeout','offline'):check(done['error_code']=='timeout','timeout')
            if mode=='offline' and backend.status(s.key)['state']!='CANCEL_REQUESTED':backend.cancel(s.key)
            check(backend.status(s.key)['state']=='CANCEL_REQUESTED','stop request')
            await asyncio.to_thread(stop_compute,s,gw)
            after=backend.status(s.key)
            check(after['state']=='CANCELLED' and after['cleanup']=='CONFIRMED' and after['application_id']==s.log['active_app'],'stop')
            s.save(after_stop=after)
        done=await task
        with connect() as c:actual=c.execute('SELECT id,title FROM dst ORDER BY id').fetchall()
        s.save(actual=actual,controller_state=done['state'],remote=done['readiness'].get('distributed'))
        if mode=='schema':
            check(done['state']=='FAILED' and not actual and not s.log.get('launch_intent')
                  and not s.log['remote'].get('intent'),'schema drift')
            s.save(schema_denied=True)
            return
        if mode=='bad-result':
            check(s.log['damaged_result'] and done['state']=='FAILED' and not actual and not s.log['remote'].get('verified'),'damaged')
            s.save(no_publication=True)
            return
        if interrupted or mode=='result':
            check(not actual and not s.log['remote'].get('claimed'),'publication')
            if mode=='result':
                docker('exec',gw,'test','-e','/tmp/broken')
                check(done['state'] in ('FAILED','RECOVERY_REQUIRED') and s.log['remote']['application_id']==s.log['stats']['application_id'],'identity')
            if mode=='ui-cancel':
                await asyncio.wait_for(proc.wait(),15)
                check(proc.returncode==0,'ui')
            s.save(no_publication=True)
            return
        if browser:
            docker('exec',gw,'test','-f','/tmp/interrupted')
            check(done['readiness']['distributed']['application_id']==s.log['stats']['application_id'],'identity')
            s.save(observation_recovered=True)
        if sys.argv[1:]==['drift']:
            check(done['state']=='FAILED' and not actual and not s.log.get('launch_intent'),'drift')
            s.save(drift_verified=True)
            return
        if deny:
            check(s.log.get('before_permission') and not actual and done['state'] in ('FAILED','CANCELLED'),'early effects')
            s.save(denial_verified=True)
            return
        if commit:
            check(done['state']=='IN_DOUBT' and done['error_code']=='commit_unknown' and not drop.is_set(),'commit')
            check(actual==[(i,16 if i<7 else 9) for i in range(8)],'oracle')
            while ctl.current is not None:
                s.deadline()
                await asyncio.sleep(.2)
            await ctl.shutdown()
            ctl=ExecutionController(engine,factory,root=area/'execution',key=key,policy=entries,
                ca_file=str(work/'pgca.pem'),service_guard=guard)
            await ctl.start()
            previous=await ctl.db('read',rid)
            s.save(after_restart=previous['state'])
            check(previous['state']=='IN_DOUBT','restart')
            check(any(r['id']==str(rid) and r['state']=='IN_DOUBT' for r in await ctl.db('active')),'active doubt')
            try:await ctl.prepare(pid,1,limits)
            except ExecutionError as e:
                check(e.code=='recovery_required','admission')
                s.save(admission_blocked=True)
            else:raise AssertionError('unsafe admission')
            settled=await ctl.resolve(rid,str(rid),[dict(node_id='t',state='COMMITTED',rows_committed=8)],True)
            s.save(reconciled=settled['state'])
            replay=await ctl.launch(rid,launch_key,['t'],True,export)
            check(replay['id']==str(rid) and replay['state']==settled['state'],'replay')
            with connect() as c:check(c.execute('SELECT id,title FROM dst ORDER BY id').fetchall()==actual,'repeat')
            s.save(no_replay=True)
            return
        expected=[(8,0),(16,8)] if parquet else [(i,16 if i<7 else 9) for i in range(8)]
        if mode=='unicode':expected=list(enumerate(['Ё雪🌍','é','é',None]*8))
        if mode=='empty':expected=[]
        if skew:expected=[(-2147483648,48**2)]+[(i,1) for i in range(48,56)]
        check(done['state']=='SUCCEEDED' and actual==expected,'target')
        s.save(controller_target=True)
        if parquet or skew:
            check(done['cleanup_confirmed'],'cleanup')
            prepared=await ctl.prepare(pid,1,limits,strategy='local')
            rid=uuid.UUID(prepared['id'])
            check((await wait({'PREPARING'}))['state']=='READY','local')
            await ctl.launch(rid,uuid.uuid4(),['t'],True)
            result=await wait({'QUEUED','VALIDATING','RUNNING','COMMITTING','CANCEL_REQUESTED'})
            with connect() as c:both=c.execute('SELECT id,title FROM dst ORDER BY id').fetchall()
            check(result['state']=='SUCCEEDED' and both==sorted(expected+expected),'parity')
            s.save(duckdb=result['state'],after_local=both)
    finally:
        if child and child.returncode is None:
            child.kill()
            await child.wait()
        if proc:
            try:out,_=await asyncio.wait_for(proc.communicate(),50)
            except asyncio.TimeoutError:
                proc.kill()
                await asyncio.wait_for(proc.wait(),15)
                raise
            finally:
                server.should_exit=True
                await serving
            steps=out.decode().splitlines()
            s.save(browser=steps)
            print(steps,flush=True)
        await ctl.shutdown()
    if browser:check(proc.returncode==0 and 'browser-complete' in steps,'browser')

if __name__=='__main__':
    os.umask(0o077)
    s=Stand(uuid.uuid4().hex)
    s.begin()
    try:
        s.setup()
        from quota import quota
        with quota(s) as area,tempfile.TemporaryDirectory(dir=area) as work,ExitStack() as stack:
            asyncio.run(run(s,Path(work),stack))
    except Exception as e:
        print(getattr(e,"stderr",b"")[:140] if isinstance(e,subprocess.CalledProcessError) else "",type(e).__name__,getattr(e,'code',None),[(Path(t.filename).name,t.lineno) for t in traceback.extract_tb(e.__traceback__)[-7:]])
        raise SystemExit(1)
    finally:
        s.cleanup()
        s.save(cleanup=True)
