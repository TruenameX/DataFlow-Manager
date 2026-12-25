"""Fixed single-operation engineering gateway inside the unnetworked sandbox."""
import json,os,time
from pathlib import Path
from service import Registry,service
from storage import Jobs,Spool
from compiler import instructions
from lifecycle import IsolatedSupervisor
base=Path('/tmp')
job=Path('/run/dfm-job')
config=json.loads((base/'config').read_bytes())
key=config['key']
fp=config['fp']
if config.get('persistent'):
    import hashlib,sys
    db=base/'registry'
    header=sys.stdin.buffer.read(4)
    if len(header)!=4:raise ValueError
    size=int.from_bytes(header,'big')
    if bool(size)!=bool(config.get('restore')) or size>16*1024**2:raise ValueError
    db.mkdir(mode=0o700)
    if size:
        data=sys.stdin.buffer.read(size)
        if len(data)!=size:raise ValueError
        with (db/'jobs.sqlite').open('xb') as out:out.write(data)
        (db/'jobs.sqlite').chmod(0o600)
    fresh=not config.get('restore') and not (base/'crashed').exists()

    owner=hashlib.sha256((key+fp+config['engine']['artifact']).encode()).hexdigest()
    registry=Registry(db,owner=owner,initialize=fresh)
    if not fresh and registry.read(key)['digest']!=fp:raise ValueError
else:
    db=base/'db'
    db.mkdir(mode=0o700,exist_ok=True)
    registry=Registry(db)
if config.get('persistent'):
    from durability import Checkpoint
    sink=Checkpoint(registry.db,sys.stdin.buffer,sys.stdout.buffer)

def checkpoint():
    if not config.get('persistent'):return
    try:sink.sync()
    except BaseException:os._exit(74)

class Bound(Jobs):
    def register(self,k,plan,expected):
        if k!=key or expected!=fp:raise ValueError
        return super().register(k,plan,expected)
scratch=base/'blocks'
scratch.mkdir(mode=0o700,exist_ok=True)
if config.get('restore'):
    proof=registry.db.execute('SELECT digest FROM deliveries WHERE op=?',(key,)).fetchone()
    if config.get('active_app'):
        row=registry.read(key)
        intent=registry.db.execute('SELECT digest FROM launches WHERE op=?',(key,)).fetchone()
        if (proof is not None or not intent or intent[0]!=fp or row['state']!='RUNNING'
            or row['application_id']!=config['active_app']):raise ValueError
        if registry.status(key)['state']!='UNKNOWN':raise ValueError
    else:
        if proof is None or proof[0]!=config['claim']:raise ValueError
        (base/'delivery-preserved').touch()
jobs=Bound(Spool(registry,16*1024**2,scratch=scratch),instructions,config['engine'])
with service(('127.0.0.1',8443),config['engine'],registry,base/'server.pem',base/'server.key',base/'ca.pem',config['pin'],base/'dfm.jar') as server:
    if config.get('key'):
        class DropOnce(server.RequestHandlerClass):
            def do_POST(self):
                if config.get('break_result') and self.path.endswith('/block'):
                    (base/'broken').touch()
                    self.close_connection=True
                    return
                return super().do_POST()
            def reply(self,status,data):
                checkpoint()
                if (config.get('interrupt') and self.command=='GET' and data.get('state')=='RUNNING'
                        and not (base/'interrupted').exists()):
                    (base/'interrupted').touch()
                    self.close_connection=True
                    return
                if self.path.endswith('/claim') and status==409:
                    (base/'rejected').touch()
                if config.get('drop_ack') and self.path.endswith('/submit') and status==200 and not (base/'dropped').exists():
                    (base/'dropped').touch()
                    self.close_connection=True
                    return
                return super().reply(status,data)
        server.RequestHandlerClass=DropOnce
    server.engineering=config.get('engineering')
    server.contract_transport=jobs
    server.timeout=.15
    checkpoint()
    (base/'listening').touch()
    supervisor=IsolatedSupervisor(jobs,key,fp,config['partitions'])
    if (base/'crashed').exists():(base/'reopened').touch()
    while True:
        if (base/'restart').exists():
            (base/'crashed').touch()
            os._exit(73)
        server.handle_request()
        try:registry.read(key)
        except KeyError:continue
        failed=(base/'failed-stopped').exists()
        state=supervisor.poll(stopped=failed or (base/'fenced').exists(),failed=failed)
        checkpoint()
        if state=='CANCEL_REQUESTED':(base/'stop-request').touch()
        if state=='STAGED':(base/'staged').touch()
        if state in ('SUCCEEDED','CANCELLED','FAILED'):(base/'finished').touch()
        never_started=(state=='CANCELLED' and supervisor.driver is None and not registry.db.execute(
            'SELECT 1 FROM launches WHERE op=?',(key,)).fetchone())
        if config.get('engineering') and state in ('SUCCEEDED','CANCELLED','FAILED') and (never_started or (base/'fenced').exists()) and (
                state!='SUCCEEDED' or registry.read(key)['delivery_cancelled'] or registry.db.execute(
                'SELECT 1 FROM deliveries WHERE op=?',(key,)).fetchone()) and not registry.db.execute(
                'SELECT 1 FROM fenced WHERE op=?',(key,)).fetchone():
            from lifecycle import retire
            import shutil
            class Guard:
                def stopped(self,k,app):
                    return k==key and app==registry.read(key)['application_id'] and (never_started or (base/'fenced').is_file())
                def released(self,k,digest):
                    if k!=key or digest!=fp or not job.is_mount():return False
                    for entry in job.iterdir():
                        if entry.is_symlink():return False
                        if entry.is_dir():shutil.rmtree(entry)
                        else:entry.unlink()
                    return not any(job.iterdir())
            retire(jobs,key,Guard())
            checkpoint()
