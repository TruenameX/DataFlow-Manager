"""Private child controller. The stand retains the service relays and the Gateway."""
from controller_live import *

async def execute(raw):
    work=Path(raw['work'])
    area=work.parent
    s=Stand(raw['operation'])
    s.log=json.loads(s.path.read_bytes())
    s.end=time.monotonic()+max(0,s.log['until']-time.time())
    def connect():
        return psycopg.connect(host=host,port=55433,user='dfm',dbname='dfm_service',
            password=raw['password'],sslmode='verify-full',sslrootcert=str(work/'pgca.pem'),
            sslcertmode='disable',require_auth='scram-sha-256',connect_timeout=6)
    engine=create_engine('postgresql+psycopg://',creator=connect,pool_size=3,max_overflow=0,hide_parameters=True)
    factory=sessionmaker(bind=engine,autobegin=False,close_resets_only=False)
    guard=dict(host=host,port=55432,database='dfm_service')
    ctl=ExecutionController(engine,factory,root=area/'execution',key=raw['key'],policy=raw['entries'],
        ca_file=str(work/'pgca.pem'),service_guard=guard)
    def verify(k,f):
        s.deadline()
        path=area/'persistent'
        return (k==s.key and f==s.log['fp'] and os.path.ismount(area)
                and [path.stat().st_dev,path.stat().st_ino]==s.log['volume']
                and all(s.own(r)==s.log[r]['id'] and
                        docker('inspect','--format','{{.State.Running}}',s.log[r]['id'])=='true'
                        for r in ('w1','gw','pg')))
    ctl.engineering=EngineeringAdmission(engine=SparkBackend('demo',policy(raw['entries'])).identity(),
        fingerprint=s.log['fp'],service=guard,workspace=ctl.root,deadline=s.log['until'],
        verify=verify,operation=s.key,limits=raw['limits'])
    await ctl.start()
    try:
        await ctl.launch(uuid.UUID(s.key),uuid.UUID(raw['launch']),['t'],True,raw['export'])
        print('queued',ctl.lease.pid,ctl.owner.hex,flush=True)
        while True:
            s.deadline()
            await asyncio.sleep(.2)
    finally:
        await ctl.shutdown()
        engine.dispose()

if __name__=='__main__':
    os.umask(0o077)
    try:asyncio.run(execute(json.loads(sys.stdin.buffer.readline())))
    except Exception as e:
        print(type(e).__name__,getattr(e,'code',None),[(Path(t.filename).name,t.lineno)
              for t in traceback.extract_tb(e.__traceback__)[-6:]],flush=True)
        raise SystemExit(1)
